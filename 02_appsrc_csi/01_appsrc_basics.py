"""
02_appsrc_csi/01_appsrc_basics.py
===================================
How to PUSH data from Python INTO a GStreamer pipeline using appsrc.

Concepts covered:
  - appsrc element             : "application source" — you feed it buffers
  - Gst.Buffer.new_wrapped()   : wrap a Python bytes/bytearray as a GstBuffer
  - caps on appsrc             : tell downstream what the data is
  - emit "push-buffer"         : send one buffer into the pipeline
  - "need-data" signal         : pipeline asks for more data (pull mode)
  - "enough-data" signal       : pipeline tells you to slow down

Pipeline graph:
  [Python bytes]
       |
    appsrc   -->  fakesink
  (push mode)
"""

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib
import numpy as np
import threading, time

Gst.init(None)

# ── Config ────────────────────────────────────────────────────────────────────
FRAME_W    = 320
FRAME_H    = 240
FPS        = 30
N_FRAMES   = 60             # send this many frames then EOS

# ── Pipeline ──────────────────────────────────────────────────────────────────
pipeline = Gst.parse_launch(
    "appsrc  name=src  is-live=true  block=true  format=time "
    "! video/x-raw,format=BGR,width=320,height=240,framerate=30/1 "
    "! videoconvert "
    "! fakesink name=fsink sync=true"
)

src = pipeline.get_by_name("src")

# Set caps explicitly (matches what we declared in the pipeline string)
caps = Gst.Caps.from_string(
    f"video/x-raw,format=BGR,width={FRAME_W},height={FRAME_H},"
    f"framerate={FPS}/1"
)
src.set_property("caps", caps)
src.set_property("format", Gst.Format.TIME)

# ── Push thread ───────────────────────────────────────────────────────────────
frame_duration_ns = int(1e9 / FPS)   # nanoseconds per frame

def push_frames():
    for i in range(N_FRAMES):
        # --- generate a synthetic frame (replace with your data) ---
        frame = np.zeros((FRAME_H, FRAME_W, 3), dtype=np.uint8)
        # draw a moving horizontal bar
        y = int((i / N_FRAMES) * FRAME_H)
        frame[max(0, y-5):y+5, :, 1] = 200   # green bar

        raw = frame.tobytes()

        # --- wrap bytes in a Gst.Buffer ---
        buf = Gst.Buffer.new_wrapped(raw)

        # set PTS (presentation timestamp) and duration
        buf.pts      = i * frame_duration_ns
        buf.duration = frame_duration_ns

        ret = src.emit("push-buffer", buf)
        if ret != Gst.FlowReturn.OK:
            print(f"[push] push-buffer returned {ret} at frame {i}")
            break

        print(f"[push] frame {i:03d}  pts={buf.pts // 1_000_000} ms")
        time.sleep(1 / FPS)    # pace ourselves (optional when block=true)

    # Signal end of stream
    src.emit("end-of-stream")
    print("[push] EOS sent")


push_thread = threading.Thread(target=push_frames, daemon=True)

# ── Bus + loop ────────────────────────────────────────────────────────────────
loop = GLib.MainLoop()

def on_message(bus, msg, loop):
    if msg.type == Gst.MessageType.EOS:
        print("[bus] EOS received — done.")
        loop.quit()
    elif msg.type == Gst.MessageType.ERROR:
        err, dbg = msg.parse_error()
        print(f"[bus] ERROR: {err}  ({dbg})")
        loop.quit()

bus = pipeline.get_bus()
bus.add_signal_watch()
bus.connect("message", on_message, loop)

pipeline.set_state(Gst.State.PLAYING)
push_thread.start()

try:
    loop.run()
finally:
    pipeline.set_state(Gst.State.NULL)
