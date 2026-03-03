"""
03_deepstream/01_ds_pipeline.py
================================
Minimal DeepStream pipeline in Python that processes a video source and
attaches a pad-probe to read NvDsBatchMeta (the DeepStream metadata bus).

Requires:
  - NVIDIA DeepStream SDK >= 6.x  (Jetson or dGPU)
  - pyds Python bindings   (comes with DeepStream)
  - GStreamer plugins: nvstreammux, nvinfer, nvdsosd, nvegltransform, nveglglessink

Pipeline graph:
  filesrc/uridecodebin  ─┐
                         ├─→  nvstreammux  →  nvinfer  →  nvdsosd  →  display
  (up to N sources)     ─┘        ^               ^
                                  |               |
                           batch streams    run inference
                                               (pad probe reads detections here)

HOW TO ADAPT FOR CSI INPUT
───────────────────────────
Replace `uridecodebin` with the appropriate CSI source plugin:
  - Jetson MIPI CSI : nvarguscamerasrc
  - USB camera      : v4l2src
  - Our appsrc      : see 03_deepstream/02_ds_appsrc.py
"""

import sys, os
import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib

# pyds is the DeepStream Python bindings
# If you don't have DeepStream installed yet, this will fail gracefully.
try:
    import pyds
    PYDS_AVAILABLE = True
except ImportError:
    PYDS_AVAILABLE = False
    print("[warn] pyds not found — metadata extraction will be skipped.")
    print("       Install DeepStream SDK to enable it.")

Gst.init(None)

# ── Config ────────────────────────────────────────────────────────────────────
SOURCE_URI  = os.environ.get("GST_SOURCE", "file:///opt/nvidia/deepstream/deepstream/samples/streams/sample_720p.mp4")
PGIE_CONFIG = os.environ.get("PGIE_CONFIG",  "/opt/nvidia/deepstream/deepstream/samples/configs/deepstream-app/config_infer_primary.txt")
MUXER_W, MUXER_H = 1280, 720

# ── Build pipeline ────────────────────────────────────────────────────────────
pipeline = Gst.Pipeline.new("ds-demo")

def make(factory, name):
    """Helper: create an element, add to pipeline, raise on failure."""
    el = Gst.ElementFactory.make(factory, name)
    if not el:
        raise RuntimeError(f"Could not create element '{factory}' ('{name}'). "
                           f"Is the GStreamer plugin installed?")
    pipeline.add(el)
    return el

# Source
source  = make("uridecodebin",   "source")

# Multiplexer — batches N input streams into one tensor batch
mux     = make("nvstreammux",    "mux")
mux.set_property("batch-size",         1)
mux.set_property("width",              MUXER_W)
mux.set_property("height",             MUXER_H)
mux.set_property("batched-push-timeout", 4_000_000)  # µs

# Inference — runs TensorRT engine described by config file
infer   = make("nvinfer",        "pgie")
infer.set_property("config-file-path", PGIE_CONFIG)

# OSD — draws bounding boxes / labels on the frame
osd     = make("nvdsosd",        "osd")

# Sink — display (Jetson: nvegltransform+nveglglessink; dGPU: use nveglglessink)
convert = make("nvvideoconvert", "conv")
sink    = make("nveglglessink",  "sink")
sink.set_property("sync", False)

# ── Link elements ─────────────────────────────────────────────────────────────
# uridecodebin pads appear dynamically → connect in callback
def on_pad_added(element, pad, mux):
    sinkpad = mux.get_request_pad("sink_0")
    if not sinkpad.is_linked():
        pad.link(sinkpad)

source.connect("pad-added", on_pad_added, mux)

# Static links
mux.link(infer)
infer.link(osd)
osd.link(convert)
convert.link(sink)

# ── Pad probe on nvinfer src pad ──────────────────────────────────────────────
#   This is where DeepStream attaches NvDsBatchMeta to each buffer.

def pgie_src_pad_buffer_probe(pad, info, _):
    """
    Read bounding-box detections from every frame in the current batch.
    Runs on the GStreamer streaming thread — keep it fast!
    """
    if not PYDS_AVAILABLE:
        return Gst.PadProbeReturn.OK

    gst_buffer = info.get_buffer()
    if not gst_buffer:
        return Gst.PadProbeReturn.OK

    # Acquire batch metadata attached to this GstBuffer
    batch_meta = pyds.gst_buffer_get_nvds_batch_meta(hash(gst_buffer))

    # Iterate frames in the batch
    l_frame = batch_meta.frame_meta_list
    while l_frame:
        frame_meta = pyds.NvDsFrameMeta.cast(l_frame.data)
        frame_num  = frame_meta.frame_num
        source_id  = frame_meta.source_id

        # Iterate objects detected in this frame
        l_obj = frame_meta.obj_meta_list
        obj_count = 0
        while l_obj:
            obj_meta = pyds.NvDsObjectMeta.cast(l_obj.data)

            class_id   = obj_meta.class_id
            label      = obj_meta.obj_label
            confidence = obj_meta.confidence
            rect       = obj_meta.rect_params   # NvOSD_RectParams

            print(f"  [probe] frame={frame_num}  src={source_id}  "
                  f"class={class_id}({label})  conf={confidence:.2f}  "
                  f"bbox=({rect.left:.0f},{rect.top:.0f},"
                  f"{rect.width:.0f}x{rect.height:.0f})")

            obj_count += 1
            try:
                l_obj = l_obj.next
            except StopIteration:
                break

        if obj_count == 0:
            print(f"  [probe] frame={frame_num}  no detections")

        try:
            l_frame = l_frame.next
        except StopIteration:
            break

    return Gst.PadProbeReturn.OK


infer_src_pad = infer.get_static_pad("src")
infer_src_pad.add_probe(Gst.PadProbeType.BUFFER, pgie_src_pad_buffer_probe, 0)

# ── Bus + loop ────────────────────────────────────────────────────────────────
loop = GLib.MainLoop()

def on_message(bus, msg, loop):
    if msg.type == Gst.MessageType.EOS:
        print("[bus] EOS")
        loop.quit()
    elif msg.type == Gst.MessageType.ERROR:
        err, dbg = msg.parse_error()
        print(f"[bus] ERROR: {err}  ({dbg})")
        loop.quit()

bus = pipeline.get_bus()
bus.add_signal_watch()
bus.connect("message", on_message, loop)

print(f"[main] Starting DeepStream pipeline …")
print(f"       source : {SOURCE_URI}")
print(f"       config : {PGIE_CONFIG}\n")

pipeline.set_state(Gst.State.PLAYING)

try:
    loop.run()
finally:
    pipeline.set_state(Gst.State.NULL)
