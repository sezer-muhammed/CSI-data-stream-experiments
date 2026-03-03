"""
03_pad_probe.py
===============
Pad probes: intercept buffers *inside* the pipeline without using appsink.

Concepts covered:
  - pad.add_probe()           : attach a callback to any pad in the pipeline
  - Gst.PadProbeType          : BUFFER, EVENT, QUERY, IDLE …
  - Gst.PadProbeReturn        : OK (pass through), DROP (discard), HANDLED
  - Gst.Buffer writable copy  : how to modify a buffer in-place
  - pad.get_current_caps()    : inspect format at probe site

Pad probes are the DeepStream way to read/write metadata (NvDsMeta)
without breaking the pipeline data flow.

Pipeline graph:
  videotestsrc  -->  videoconvert  -->  [PROBE HERE]  -->  fakesink
"""

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib
import numpy as np

Gst.init(None)

pipeline = Gst.parse_launch(
    "videotestsrc num-buffers=20 pattern=circular "
    "! videoconvert "
    "! video/x-raw,format=BGRA,width=320,height=240 "
    "! fakesink name=fsink sync=false"           # fakesink discards frames
)

# ── Locate the sink pad of fakesink ─────────────────────────────────────────
fsink    = pipeline.get_by_name("fsink")
sink_pad = fsink.get_static_pad("sink")          # the pad ENTERING fakesink

frame_no = [0]

# ── Probe callback ────────────────────────────────────────────────────────────
def buffer_probe(pad, info, user_data):
    """
    Called on the streaming thread for every Gst.Buffer that passes this pad.

    Parameters
    ----------
    pad      : Gst.Pad         – the pad we attached to
    info     : Gst.PadProbeInfo – wraps the buffer / event / query
    user_data: any              – whatever we passed to add_probe()

    Returns
    -------
    Gst.PadProbeReturn.OK  → let the buffer continue downstream
    Gst.PadProbeReturn.DROP → silently drop the buffer
    """
    buf = info.get_buffer()
    if buf is None:
        return Gst.PadProbeReturn.OK

    frame_no[0] += 1

    # Read caps at this point in the pipeline
    caps    = pad.get_current_caps()
    struct  = caps.get_structure(0) if caps else None
    w = struct.get_value("width")  if struct else "?"
    h = struct.get_value("height") if struct else "?"

    pts_ms = buf.pts // 1_000_000 if buf.pts != Gst.CLOCK_TIME_NONE else -1

    # --- optional: read pixels (read-only, zero-copy) ---
    ok, mapinfo = buf.map(Gst.MapFlags.READ)
    if ok:
        arr      = np.frombuffer(mapinfo.data, np.uint8)
        nonzero  = np.count_nonzero(arr)
        buf.unmap(mapinfo)
    else:
        nonzero = -1

    print(f"  probe frame #{frame_no[0]:02d}  pts={pts_ms:5d} ms  "
          f"{w}x{h}  non-zero bytes={nonzero}")

    return Gst.PadProbeReturn.OK          # pass the buffer through unchanged


# Attach the probe — fires for every BUFFER crossing this pad
probe_id = sink_pad.add_probe(Gst.PadProbeType.BUFFER, buffer_probe, None)
print(f"[main] Probe attached (id={probe_id})\n")

# ── Bus + loop ────────────────────────────────────────────────────────────────
loop = GLib.MainLoop()

def on_message(bus, msg, loop):
    if msg.type == Gst.MessageType.EOS:
        print(f"\n[bus] EOS — total frames seen by probe: {frame_no[0]}")
        loop.quit()
    elif msg.type == Gst.MessageType.ERROR:
        err, dbg = msg.parse_error()
        print(f"[bus] ERROR: {err.message}  ({dbg})")
        loop.quit()

bus = pipeline.get_bus()
bus.add_signal_watch()
bus.connect("message", on_message, loop)

pipeline.set_state(Gst.State.PLAYING)
try:
    loop.run()
finally:
    # Remove probe before shutting down (good practice)
    sink_pad.remove_probe(probe_id)
    pipeline.set_state(Gst.State.NULL)
