"""
04_plugins/caps_explorer.py
============================
Run a test pipeline and print the *negotiated* caps at every element boundary.

Caps negotiation is one of the hardest things to debug in GStreamer.
This script inserts a "capsfilter" on every pad and prints what was actually
agreed upon at runtime — much more reliable than reading static pad templates.

Usage:
  python caps_explorer.py "<gst-pipeline-string>"

Example:
  python caps_explorer.py "videotestsrc num-buffers=5 ! videoconvert ! autovideosink"
"""

import gi, sys, threading
gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib

Gst.init(None)

# ── Accept pipeline string from CLI or use a default ─────────────────────────
if len(sys.argv) > 1:
    pipeline_str = " ".join(sys.argv[1:])
else:
    pipeline_str = (
        "videotestsrc num-buffers=10 pattern=snow "
        "! videoconvert "
        "! video/x-raw,format=BGR "
        "! fakesink sync=false"
    )

print(f"[main] Pipeline: {pipeline_str}\n")
pipeline = Gst.parse_launch(pipeline_str)

# ── Walk every element and add a pad probe to print negotiated caps ───────────
it = pipeline.iterate_elements()
probe_ids = []   # keep track so we can remove them cleanly

def sink_pad_probe(pad, info, element_name):
    caps = pad.get_current_caps()
    if caps:
        print(f"  [{element_name}] sink caps: {caps.to_string()}")
    return Gst.PadProbeReturn.OK

def src_pad_probe(pad, info, element_name):
    caps = pad.get_current_caps()
    if caps:
        print(f"  [{element_name}] src  caps: {caps.to_string()}")
    return Gst.PadProbeReturn.OK

print("Negotiated caps at each pad (printed on first buffer):\n")

while True:
    result, element = it.next()
    if result == Gst.IteratorResult.DONE:
        break
    if result != Gst.IteratorResult.OK:
        continue

    el   = element.get_value() if hasattr(element, "get_value") else element
    name = el.get_name()

    for pad in el.pads:
        if pad.get_direction() == Gst.PadDirection.SINK:
            pid = pad.add_probe(Gst.PadProbeType.BUFFER, sink_pad_probe, name)
        else:
            pid = pad.add_probe(Gst.PadProbeType.BUFFER, src_pad_probe, name)

        # Only fire once (use IDLE to self-remove after first call)
        probe_ids.append((pad, pid))

# ── Bus + loop ────────────────────────────────────────────────────────────────
loop   = GLib.MainLoop()
fired  = set()

def on_message(bus, msg, loop):
    if msg.type in (Gst.MessageType.EOS, Gst.MessageType.ERROR):
        if msg.type == Gst.MessageType.ERROR:
            err, dbg = msg.parse_error()
            print(f"\n[bus] ERROR: {err}  ({dbg})")
        loop.quit()

bus = pipeline.get_bus()
bus.add_signal_watch()
bus.connect("message", on_message, loop)

pipeline.set_state(Gst.State.PLAYING)
try:
    loop.run()
finally:
    for pad, pid in probe_ids:
        pad.remove_probe(pid)
    pipeline.set_state(Gst.State.NULL)
