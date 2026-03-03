"""
03_deepstream/02_ds_appsrc.py
==============================
Feed CSI data from Python (appsrc) into a DeepStream pipeline.

Frames are now standard 1280×720 RGB uint8 images, so no projection step
is needed — we only convert RGB → RGBA (nvstreammux requires 4-channel input).

Pipeline graph:
  Python (RGB frame bytes from mock_csi_stream.bin)
       |
    appsrc [video/x-raw, format=RGBA, 1280×720]
       |
    nvstreammux
       |
    nvinfer  ←── your TRT engine / config
       |
   [pad probe]   ← read NvDsBatchMeta / NvDsObjectMeta here
       |
    fakesink
"""

import sys, os, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib
import numpy as np

try:
    import pyds
    PYDS_AVAILABLE = True
except ImportError:
    PYDS_AVAILABLE = False
    print("[warn] pyds not found — running without DeepStream metadata extraction")

from utils.csi_parser import CSIPacketReader, HEIGHT, WIDTH, CHANNELS

Gst.init(None)

# ── Config ────────────────────────────────────────────────────────────────────
BIN_PATH    = os.path.join(os.path.dirname(__file__), "..", "mock_csi_stream.bin")
FPS         = 10
FRAME_NS    = int(1e9 / FPS)

PGIE_CONFIG = os.environ.get(
    "PGIE_CONFIG",
    "/opt/nvidia/deepstream/deepstream/samples/configs/deepstream-app/config_infer_primary.txt"
)

# ── RGB → RGBA conversion ─────────────────────────────────────────────────────

def rgb_to_rgba(frame: np.ndarray) -> bytes:
    """
    Add an opaque alpha channel to a (H, W, 3) uint8 RGB frame.
    nvstreammux expects RGBA (4 channels).
    """
    alpha = np.full((HEIGHT, WIDTH, 1), 255, dtype=np.uint8)
    rgba  = np.concatenate([frame, alpha], axis=-1)   # (H, W, 4)
    return rgba.tobytes()


# ── Build pipeline ────────────────────────────────────────────────────────────
pipeline = Gst.Pipeline.new("ds-csi")

def make(factory, name):
    el = Gst.ElementFactory.make(factory, name)
    if not el:
        raise RuntimeError(f"Cannot create element '{factory}'. Plugin missing?")
    pipeline.add(el)
    return el

src = make("appsrc",      "src")
mux = make("nvstreammux", "mux")
mux.set_property("batch-size",           1)
mux.set_property("width",               WIDTH)
mux.set_property("height",              HEIGHT)
mux.set_property("batched-push-timeout", 4_000_000)

try:
    infer = make("nvinfer", "pgie")
    infer.set_property("config-file-path", PGIE_CONFIG)
except RuntimeError:
    print("[warn] nvinfer not available — using identity passthrough instead")
    infer = make("identity", "pgie")

fsink = make("fakesink", "sink")
fsink.set_property("sync", False)

# ── Caps ──────────────────────────────────────────────────────────────────────
src.set_property("caps", Gst.Caps.from_string(
    f"video/x-raw,format=RGBA,width={WIDTH},height={HEIGHT},framerate={FPS}/1"
))
src.set_property("format",   Gst.Format.TIME)
src.set_property("is-live",  True)
src.set_property("block",    True)

# ── Link: appsrc → mux (request pad) ──────────────────────────────────────────
src.get_static_pad("src").link(mux.get_request_pad("sink_0"))
mux.link(infer)
infer.link(fsink)

# ── Pad probe ─────────────────────────────────────────────────────────────────
frame_counter = [0]

def on_buffer(pad, info, _):
    frame_counter[0] += 1
    gst_buf = info.get_buffer()

    if PYDS_AVAILABLE and gst_buf:
        batch_meta = pyds.gst_buffer_get_nvds_batch_meta(hash(gst_buf))
        l_frame = batch_meta.frame_meta_list
        while l_frame:
            fm = pyds.NvDsFrameMeta.cast(l_frame.data)
            print(f"  [probe] DS frame={fm.frame_num}  n_objs={fm.num_obj_meta}")
            try:
                l_frame = l_frame.next
            except StopIteration:
                break
    else:
        print(f"  [probe] frame #{frame_counter[0]:03d}")

    return Gst.PadProbeReturn.OK


infer.get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, on_buffer, None)

# ── Producer thread ───────────────────────────────────────────────────────────
def produce():
    frame_idx = 0
    with CSIPacketReader(BIN_PATH) as reader:
        for _hdr, frame in reader.frames():
            # frame is (HEIGHT, WIDTH, 3) uint8 RGB
            rgba_bytes = rgb_to_rgba(frame)

            buf          = Gst.Buffer.new_wrapped(rgba_bytes)
            buf.pts      = frame_idx * FRAME_NS
            buf.duration = FRAME_NS

            ret = src.emit("push-buffer", buf)
            if ret != Gst.FlowReturn.OK:
                print(f"[src] push failed at frame {frame_idx}: {ret}")
                break

            frame_idx += 1
            time.sleep(1 / FPS)

    src.emit("end-of-stream")
    print(f"[src] EOS — pushed {frame_idx} frames")


producer = threading.Thread(target=produce, daemon=True)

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

pipeline.set_state(Gst.State.PLAYING)
producer.start()
print(f"[main] Streaming CSI RGB frames ({WIDTH}×{HEIGHT}) → DeepStream …\n")

try:
    loop.run()
finally:
    pipeline.set_state(Gst.State.NULL)
