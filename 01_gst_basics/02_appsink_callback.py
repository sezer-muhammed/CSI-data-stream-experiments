"""
02_appsink_callback.py
======================
How to receive *every frame* in Python via appsink.

Concepts covered:
  - appsink element          : pulls buffers from the pipeline into Python
  - emit-signals=true        : enables the "new-sample" GSignal
  - Gst.Sample / Gst.Buffer  : the container carrying one frame of data
  - buffer.map()             : zero-copy access to raw bytes
  - caps negotiation         : what format the buffer is in

Pipeline graph:
  videotestsrc  -->  videoconvert  -->  appsink
                                        ^
                                        Python callback fires here
                                        for EVERY frame
"""

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib
import numpy as np

Gst.init(None)

WIDTH, HEIGHT = 320, 240
FRAME_COUNT   = [0]          # mutable counter (list trick for closure)

# ── Pipeline ─────────────────────────────────────────────────────────────────
# We force a specific format on the appsink caps so we know exactly what bytes
# we'll receive.  video/x-raw,format=BGR is handy if you plan to use OpenCV.
pipeline = Gst.parse_launch(
    f"videotestsrc num-buffers=30 pattern=ball "
    f"! videoconvert "
    f"! video/x-raw,format=BGR,width={WIDTH},height={HEIGHT} "
    f"! appsink name=sink emit-signals=true max-buffers=1 drop=true"
)

sink = pipeline.get_by_name("sink")

# ── Callback: called on the GStreamer thread for every buffer ─────────────────
def on_new_sample(appsink):
    """
    This is the hot path – keep it fast.
    Return Gst.FlowReturn.OK to tell GStreamer we consumed the sample.
    """
    sample = appsink.emit("pull-sample")       # grab the Gst.Sample
    if sample is None:
        return Gst.FlowReturn.ERROR

    buf  = sample.get_buffer()                 # Gst.Buffer  (one video frame)
    caps = sample.get_caps()                   # format description
    info = caps.get_structure(0)

    w = info.get_value("width")
    h = info.get_value("height")
    fmt = info.get_value("format")             # e.g. "BGR"

    # --- zero-copy map of the raw bytes ---
    ok, mapinfo = buf.map(Gst.MapFlags.READ)
    if not ok:
        return Gst.FlowReturn.ERROR

    try:
        # Wrap the raw bytes as a numpy array — no copy!
        frame = np.frombuffer(mapinfo.data, dtype=np.uint8).reshape(h, w, 3)

        FRAME_COUNT[0] += 1
        pts_ms = buf.pts // 1_000_000          # nanoseconds → milliseconds

        # Print a summary once per 5 frames
        if FRAME_COUNT[0] % 5 == 1:
            mean_val = frame.mean()
            print(f"  frame #{FRAME_COUNT[0]:03d}  pts={pts_ms:6d} ms  "
                  f"shape={frame.shape}  mean_pixel={mean_val:.1f}  fmt={fmt}")

        # ── YOUR PROCESSING GOES HERE ─────────────────────────────────────────
        # e.g.  result = my_model.infer(frame)
        # ─────────────────────────────────────────────────────────────────────

    finally:
        buf.unmap(mapinfo)                     # always unmap!

    return Gst.FlowReturn.OK


sink.connect("new-sample", on_new_sample)

# ── Bus + main loop ──────────────────────────────────────────────────────────
loop = GLib.MainLoop()

def on_message(bus, msg, loop):
    if msg.type == Gst.MessageType.EOS:
        print(f"\n[bus] EOS — processed {FRAME_COUNT[0]} frames total.")
        loop.quit()
    elif msg.type == Gst.MessageType.ERROR:
        err, dbg = msg.parse_error()
        print(f"[bus] ERROR: {err.message}  ({dbg})")
        loop.quit()

bus = pipeline.get_bus()
bus.add_signal_watch()
bus.connect("message", on_message, loop)

print(f"[main] Running pipeline — expect {WIDTH}x{HEIGHT} BGR frames …\n")
pipeline.set_state(Gst.State.PLAYING)

try:
    loop.run()
finally:
    pipeline.set_state(Gst.State.NULL)
