"""
01_hello_pipeline.py
====================
The absolute minimum GStreamer pipeline in Python.

Concepts covered:
  - Gst.init()            : initialise the GStreamer runtime
  - Gst.parse_launch()    : build a pipeline from a string description
  - pipeline.set_state()  : start / stop the pipeline
  - GLib.MainLoop         : keep the process alive while the pipeline runs
  - Bus messages          : EOS (end-of-stream) and ERROR handling

Pipeline graph:
  videotestsrc  -->  videoconvert  -->  autovideosink
  (generates test   (pixel-fmt        (OS window / null
   video frames)     conversion)       sink if no display)
"""

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib

# ── 1. Initialise GStreamer (must be first) ──────────────────────────────────
Gst.init(None)

# ── 2. Build the pipeline from a string ─────────────────────────────────────
#   Each token is an element name or a property assignment (key=value).
#   '!' links the src pad of the left element to the sink pad of the right one.
PIPELINE_STR = (
    "videotestsrc num-buffers=60 pattern=smpte "  # 60 frames, SMPTE colour bars
    "! videoconvert "
    "! autovideosink sync=false"                   # sync=false → don't block on clock
)

pipeline = Gst.parse_launch(PIPELINE_STR)

# ── 3. Watch the bus for messages ────────────────────────────────────────────
loop = GLib.MainLoop()

def on_message(bus, message, loop):
    t = message.type
    if t == Gst.MessageType.EOS:
        print("[bus] End-of-Stream — stopping.")
        loop.quit()
    elif t == Gst.MessageType.ERROR:
        err, debug = message.parse_error()
        print(f"[bus] ERROR: {err.message}  ({debug})")
        loop.quit()
    elif t == Gst.MessageType.STATE_CHANGED:
        # Only print state changes for the top-level pipeline element
        if message.src == pipeline:
            old, new, pending = message.parse_state_changed()
            print(f"[bus] pipeline state: {old.value_nick} → {new.value_nick}")

bus = pipeline.get_bus()
bus.add_signal_watch()
bus.connect("message", on_message, loop)

# ── 4. Start ─────────────────────────────────────────────────────────────────
print("[main] Setting pipeline to PLAYING …")
pipeline.set_state(Gst.State.PLAYING)

try:
    loop.run()
finally:
    pipeline.set_state(Gst.State.NULL)
    print("[main] Pipeline stopped.")
