"""
02_appsrc_csi/02_csi_to_gstreamer.py
======================================
Feed real mock CSI frames (from mock_csi_stream.bin) into a GStreamer pipeline
via appsrc, then receive them back in Python via appsink.

Full round-trip:
  File  →  CSIPacketReader  →  appsrc  →  [pipeline]  →  appsink  →  Python callback

Frames are now standard 1280×720 RGB uint8 images, so we can use the normal
video/x-raw caps and standard GStreamer video elements (videoconvert, etc.).

Pipeline graph:
  CSIPacketReader (RGB bytes from file)
       |
    appsrc  [video/x-raw, format=RGB, 1280×720, 10fps]
       |
    videoconvert          ← converts RGB → BGR for OpenCV compatibility (optional)
       |
    appsink [video/x-raw, format=BGR]
       |
    Python callback  →  frame is a (720, 1280, 3) uint8 numpy array
"""

import sys, os, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib
import numpy as np

from utils.csi_parser import CSIPacketReader, HEIGHT, WIDTH, CHANNELS

# ── Config ────────────────────────────────────────────────────────────────────
BIN_PATH = os.path.join(os.path.dirname(__file__), "..", "mock_csi_stream.bin")
FPS      = 10
FRAME_NS = int(1e9 / FPS)

Gst.init(None)

# ── Pipeline ──────────────────────────────────────────────────────────────────
# appsrc pushes RGB frames → videoconvert converts to BGR → appsink delivers BGR.
# If you don't need BGR (e.g. you're using PIL not OpenCV), remove videoconvert
# and change the appsink caps to format=RGB.
pipeline = Gst.parse_launch(
    f"appsrc  name=src  is-live=true  block=true  format=time "
    f"  caps=\"video/x-raw,format=RGB,width={WIDTH},height={HEIGHT},framerate={FPS}/1\" "
    f"! videoconvert "
    f"! video/x-raw,format=BGR "
    f"! appsink  name=sink  emit-signals=true  max-buffers=2  drop=false"
)

src  = pipeline.get_by_name("src")
sink = pipeline.get_by_name("sink")

src.set_property("format", Gst.Format.TIME)

# ── appsink callback (per-frame) ──────────────────────────────────────────────
stats = {"frames": 0, "t0": None}

def on_new_sample(appsink):
    sample = appsink.emit("pull-sample")
    if not sample:
        return Gst.FlowReturn.ERROR

    buf = sample.get_buffer()
    ok, mapinfo = buf.map(Gst.MapFlags.READ)
    if not ok:
        return Gst.FlowReturn.ERROR

    try:
        # Reconstruct the BGR frame as a numpy array (zero-copy view)
        frame = np.frombuffer(mapinfo.data, dtype=np.uint8).reshape(HEIGHT, WIDTH, CHANNELS)

        if stats["t0"] is None:
            stats["t0"] = time.perf_counter()

        stats["frames"] += 1
        pts_ms = buf.pts // 1_000_000
        elapsed = time.perf_counter() - stats["t0"]
        fps_actual = stats["frames"] / elapsed if elapsed > 0 else 0

        # ── YOUR PROCESSING GOES HERE ─────────────────────────────────────────
        # frame is (720, 1280, 3) uint8 in BGR order.
        # Example: check the centre pixel to verify the right frame came through.
        centre_pixel = frame[HEIGHT // 2, WIDTH // 2]   # (B, G, R)
        # ─────────────────────────────────────────────────────────────────────

        print(f"  [sink] frame={stats['frames']:03d}  pts={pts_ms:5d}ms  "
              f"centre_px={centre_pixel}  fps={fps_actual:.1f}")

    finally:
        buf.unmap(mapinfo)

    return Gst.FlowReturn.OK


sink.connect("new-sample", on_new_sample)

# ── Producer thread: CSI file → appsrc ───────────────────────────────────────
def produce():
    frame_idx = 0
    with CSIPacketReader(BIN_PATH) as reader:
        for _header, frame in reader.frames():
            # frame is already (HEIGHT, WIDTH, 3) uint8 RGB — push bytes directly
            raw_bytes = frame.tobytes()

            buf          = Gst.Buffer.new_wrapped(raw_bytes)
            buf.pts      = frame_idx * FRAME_NS
            buf.duration = FRAME_NS

            ret = src.emit("push-buffer", buf)
            if ret != Gst.FlowReturn.OK:
                print(f"[src] push-buffer failed at frame {frame_idx}: {ret}")
                break

            frame_idx += 1
            time.sleep(1 / FPS)    # pace to real-time

    src.emit("end-of-stream")
    print(f"[src] EOS — pushed {frame_idx} frames")


producer = threading.Thread(target=produce, daemon=True)

# ── Bus + main loop ────────────────────────────────────────────────────────────
loop = GLib.MainLoop()

def on_message(bus, msg, loop):
    if msg.type == Gst.MessageType.EOS:
        elapsed = time.perf_counter() - (stats["t0"] or time.perf_counter())
        print(f"\n[bus] EOS — {stats['frames']} frames in {elapsed:.1f}s")
        loop.quit()
    elif msg.type == Gst.MessageType.ERROR:
        err, dbg = msg.parse_error()
        print(f"[bus] ERROR: {err}  ({dbg})")
        loop.quit()

bus = pipeline.get_bus()
bus.add_signal_watch()
bus.connect("message", on_message, loop)

pipeline.set_state(Gst.State.PLAYING)
producer.start()

print(f"[main] Streaming {BIN_PATH}  ({WIDTH}×{HEIGHT}×{CHANNELS} RGB @ {FPS} fps) …\n")

try:
    loop.run()
finally:
    pipeline.set_state(Gst.State.NULL)
