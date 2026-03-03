# CSI Data Stream Experiments
## GStreamer + DeepStream + Python

A learning workspace for processing MIPI CSI-2 / custom sensor streams
with GStreamer and NVIDIA DeepStream, controlled from Python.

---

## Directory map

```
CSI-data-stream-experiments/
│
├── create_mock_csi.py          ← generates mock_csi_stream.bin (RAW10 packets)
├── mock_csi_stream.bin         ← 600 frames, 1280×720 RGB uint8, 10 fps  (~1.66 GB)
│
├── utils/
│   └── csi_parser.py           ← parse the binary packet format, raw10_unpack
│
├── 01_gst_basics/              ── LEARN FIRST
│   ├── 01_hello_pipeline.py    ← parse_launch, bus messages, state machine
│   ├── 02_appsink_callback.py  ← per-frame Python callback via appsink
│   └── 03_pad_probe.py         ← intercept buffers anywhere in the pipeline
│
├── 02_appsrc_csi/              ── PUSH CUSTOM DATA IN
│   ├── 01_appsrc_basics.py     ← appsrc fundamentals (synthetic frames)
│   └── 02_csi_to_gstreamer.py  ← CSI binary file → appsrc → appsink round-trip
│
├── 03_deepstream/              ── GPU INFERENCE (needs DeepStream SDK)
│   ├── 01_ds_pipeline.py       ← minimal DeepStream pipeline + NvDsBatchMeta probe
│   └── 02_ds_appsrc.py         ← CSI → feature image → DeepStream inference
│
└── 04_plugins/                 ── DEBUG / EXPLORATION TOOLS
    ├── inspect_plugins.py      ← query plugin registry (replaces gst-inspect-1.0)
    └── caps_explorer.py        ← print negotiated caps at every pad at runtime
```

---

## Core GStreamer concepts at a glance

| Concept | What it is | Key API |
|---|---|---|
| **Pipeline** | Container for elements | `Gst.parse_launch()` / `Gst.Pipeline.new()` |
| **Element** | Single processing step | `Gst.ElementFactory.make()` |
| **Pad** | Input / output port of an element | `el.get_static_pad("sink")` |
| **Caps** | Format contract between two pads | `Gst.Caps.from_string("video/x-raw,…")` |
| **Buffer** | One chunk of data (one frame) | `Gst.Buffer`, `buf.map()` |
| **Bus** | Async message channel | `pipeline.get_bus()` |
| **appsrc** | You → pipeline | `src.emit("push-buffer", buf)` |
| **appsink** | Pipeline → you | `sink.connect("new-sample", cb)` |
| **Pad probe** | Sniff/modify any pad in-flight | `pad.add_probe(type, callback)` |

---

## Recommended learning path

1. **`01_gst_basics/01_hello_pipeline.py`**
   Understand `Gst.State`, bus messages, and the GLib main loop.

2. **`01_gst_basics/02_appsink_callback.py`**
   The most important pattern: get every frame as a numpy array.

3. **`01_gst_basics/03_pad_probe.py`**
   Intercept buffers *without* breaking the pipeline — this is the DeepStream way.

4. **`02_appsrc_csi/01_appsrc_basics.py`**
   Push your own data into GStreamer.

5. **`02_appsrc_csi/02_csi_to_gstreamer.py`**
   Full round-trip with the real mock CSI binary stream.

6. **`03_deepstream/01_ds_pipeline.py`**
   DeepStream pipeline with NvDsBatchMeta metadata extraction.

7. **`03_deepstream/02_ds_appsrc.py`**
   CSI → 2-D feature image → DeepStream inference.

---

## Setup

### GStreamer Python bindings (all platforms)
```bash
# Ubuntu / Debian
sudo apt install python3-gst-1.0 gstreamer1.0-tools \
                 gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
                 gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly

# Windows (via MSYS2 / vcpkg / pre-built installer)
# https://gstreamer.freedesktop.org/download/
# Add %GSTREAMER_ROOT%\bin and %GSTREAMER_ROOT%\lib\gstreamer-1.0 to PATH
```

### NVIDIA DeepStream (Jetson or dGPU Ubuntu)
```bash
# Install DeepStream SDK from:
# https://developer.nvidia.com/deepstream-sdk
# Then install Python bindings:
cd /opt/nvidia/deepstream/deepstream/lib
pip install pyds-*.whl
```

### Python dependencies
```bash
pip install numpy
```

---

## Useful shell commands

```bash
# List all installed GStreamer plugins
gst-inspect-1.0

# Inspect a specific element
gst-inspect-1.0 appsink
gst-inspect-1.0 nvstreammux

# Run a quick test pipeline
gst-launch-1.0 videotestsrc num-buffers=30 ! autovideosink

# Check DeepStream version
deepstream-app --version

# Run caps explorer
python 04_plugins/caps_explorer.py "videotestsrc ! videoconvert ! fakesink"
```

---

## Key DeepStream elements

| Element | Purpose |
|---|---|
| `nvstreammux` | Batch N input streams into one tensor batch |
| `nvinfer` | Run TensorRT inference (primary / secondary) |
| `nvtracker` | Object tracking across frames |
| `nvdsosd` | Draw bounding boxes / labels on GPU |
| `nvvideoconvert` | GPU-accelerated format conversion |
| `nvarguscamerasrc` | Jetson MIPI CSI-2 camera source |
| `nveglglessink` | EGL display sink (Jetson / X11) |

---

## Mock CSI packet format (for reference)

One packet per frame, little-endian:

```
 ┌─────────┬──────┬───────────────────┐
 │ data_id │ pad  │    word_count     │   ← header (6 bytes, LE)
 │  (u8)   │ (u8) │      (u32)        │     data_id = (vc << 6) | 0x24
 └─────────┴──────┴───────────────────┘     word_count = 1280 × 720 × 3 = 2,764,800
 ┌─────────────────────────────────────────────────────────────────┐
 │            payload  (word_count bytes)                          │
 │   720 × 1280 × 3 bytes  (raw RGB uint8, row-major)             │
 │   white background, frame number in large black text            │
 └─────────────────────────────────────────────────────────────────┘
 ┌──────────────────┐
 │   CRC-16 (u16)   │   ← footer (2 bytes, LE)  zlib.crc32(payload) & 0xFFFF
 └──────────────────┘
```

File size: 600 frames × (6 + 2,764,800 + 2) ≈ **1.66 GB**
