# CSI Data Stream Experiments
## GStreamer + DeepStream + Python — Complete Learning Guide

This workspace teaches you GStreamer and NVIDIA DeepStream from the ground up,
using a mock MIPI CSI-2 video stream as the data source.
Goal: understand pipelines, per-frame callbacks, and GPU inference so you can
build a real object-detection pipeline that saves results.

---

## Table of Contents

1. [Project layout](#1-project-layout)
2. [Ubuntu setup — install everything](#2-ubuntu-setup--install-everything)
3. [Step 0 — generate the mock data file](#3-step-0--generate-the-mock-data-file)
4. [GStreamer deep-dive: concepts you must understand](#4-gstreamer-deep-dive-concepts-you-must-understand)
5. [Step 1 — hello pipeline](#5-step-1--hello-pipeline)
6. [Step 2 — appsink: per-frame callback](#6-step-2--appsink-per-frame-callback)
7. [Step 3 — pad probe: intercept mid-pipeline](#7-step-3--pad-probe-intercept-mid-pipeline)
8. [Step 4 — appsrc: push your own data in](#8-step-4--appsrc-push-your-own-data-in)
9. [Step 5 — full CSI round-trip](#9-step-5--full-csi-round-trip)
10. [Step 6 — plugin inspection tools](#10-step-6--plugin-inspection-tools)
11. [Step 7 — DeepStream pipeline (needs GPU)](#11-step-7--deepstream-pipeline-needs-gpu)
12. [Step 8 — DeepStream with your CSI frames](#12-step-8--deepstream-with-your-csi-frames)
13. [Roadmap: object detection + save results](#13-roadmap-object-detection--save-results)
14. [Common errors and fixes](#14-common-errors-and-fixes)
15. [Quick reference card](#15-quick-reference-card)
16. [Mock packet format](#16-mock-packet-format)

---

## 1. Project layout

```
CSI-data-stream-experiments/
│
├── create_mock_csi.py          ← STEP 0: generates mock_csi_stream.bin
├── mock_csi_stream.bin         ← 600 frames, 1280×720 RGB uint8, 10 fps  (~1.66 GB)
│
├── utils/
│   └── csi_parser.py           ← library: read/parse the binary file
│
├── 01_gst_basics/              ── START HERE (no GPU needed)
│   ├── 01_hello_pipeline.py    ← STEP 1: minimal pipeline, state machine, bus
│   ├── 02_appsink_callback.py  ← STEP 2: per-frame Python callback
│   └── 03_pad_probe.py         ← STEP 3: sniff any pad without breaking the pipeline
│
├── 02_appsrc_csi/              ── PUSH YOUR OWN DATA IN
│   ├── 01_appsrc_basics.py     ← STEP 4: push synthetic frames from Python
│   └── 02_csi_to_gstreamer.py  ← STEP 5: push real CSI file frames
│
├── 03_deepstream/              ── GPU INFERENCE (needs DeepStream SDK + NVIDIA GPU)
│   ├── 01_ds_pipeline.py       ← STEP 7: DeepStream + NvDsBatchMeta probe
│   └── 02_ds_appsrc.py         ← STEP 8: CSI frames → DeepStream inference
│
└── 04_plugins/                 ── DEBUG TOOLS (use any time)
    ├── inspect_plugins.py      ← STEP 6a: query the plugin registry from Python
    └── caps_explorer.py        ← STEP 6b: print negotiated caps at runtime
```

---

## 2. Ubuntu setup — install everything

Run these once on a fresh Ubuntu 20.04 / 22.04 machine (or WSL2).

```bash
# ── System packages ───────────────────────────────────────────────────────────
sudo apt update
sudo apt install -y \
    python3 python3-pip python3-dev \
    python3-gst-1.0 \
    gstreamer1.0-tools \
    gstreamer1.0-plugins-base \
    gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-bad \
    gstreamer1.0-plugins-ugly \
    gstreamer1.0-libav \
    libgstreamer1.0-dev \
    libgstreamer-plugins-base1.0-dev

# ── Python packages ───────────────────────────────────────────────────────────
pip3 install numpy Pillow

# ── Verify GStreamer is working ───────────────────────────────────────────────
gst-launch-1.0 --version
# Expected output: gst-launch-1.0 version 1.x.x

# ── Quick sanity test (shows colour bars in a window for 2 seconds) ───────────
gst-launch-1.0 videotestsrc num-buffers=60 ! autovideosink
# If you have no display (headless server), replace autovideosink with fakesink
```

### If you have an NVIDIA GPU — install DeepStream

```bash
# 1. Check your CUDA version first
nvcc --version      # or: nvidia-smi

# 2. Download DeepStream SDK from:
#    https://developer.nvidia.com/deepstream-sdk
#    Choose the .deb package matching your CUDA version.

# 3. Install (example for DeepStream 6.3 on Ubuntu 22.04):
sudo apt install ./deepstream-6.3_6.3.0-1_amd64.deb

# 4. Install the Python bindings:
cd /opt/nvidia/deepstream/deepstream/lib
pip3 install pyds-1.1.8.post1-py3-none-linux_x86_64.whl
# (filename varies by version — use tab-completion to find the right .whl)

# 5. Verify:
deepstream-app --version
python3 -c "import pyds; print('pyds OK')"
```

---

## 3. Step 0 — generate the mock data file

**File:** `create_mock_csi.py`

```bash
cd CSI-data-stream-experiments
python3 create_mock_csi.py
```

**What it does:**
- Creates `mock_csi_stream.bin` (~1.66 GB)
- 600 frames × 1280×720 pixels × 3 channels (RGB uint8)
- Each frame is a **white image with the frame number written in large black text**
  so you can visually verify any pipeline is reading the correct frame in order
- Uses PIL (Pillow) for text rendering — falls back to a bar-marker if PIL is missing
- One binary packet per frame:
  `[6-byte header] [2,764,800-byte RGB payload] [2-byte CRC16]`

**Expected output:**
```
Generating mock CSI stream …
  Resolution   : 1280 × 720 × 3  (RGB)
  FPS          : 10
  Duration     : 60 s  (600 frames)
  Output       : mock_csi_stream.bin
  Estimated size: 1659 MB  (~1.62 GB)

  frame   1/600  (0%)
  frame  50/600  (8%)
  frame 100/600  (17%)
  ...
  frame 600/600  (100%)

Done.  mock_csi_stream.bin  (1659 MB)
```

**Verify the parser reads it back correctly:**
```bash
python3 utils/csi_parser.py mock_csi_stream.bin
```
Expected:
```
Parsing mock_csi_stream.bin …
  frame 000  shape=(720, 1280, 3)  dtype=uint8  mean=252.1  parse_fps=4.2
  frame 050  shape=(720, 1280, 3)  dtype=uint8  mean=251.8  parse_fps=4.8
  ...
Total frames parsed: 600  in 124.50 s
```
The high mean (~252) confirms frames are mostly white (255) with small black text areas (0).

---

## 4. GStreamer deep-dive: concepts you must understand

Before running the code, read this section.
GStreamer has a unique mental model — understanding it saves hours of debugging.

### 4.1 The pipeline data flow

```
  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐
  │  videotestsrc│───▶│videoconvert │───▶│  capsfilter │───▶│ autovideosink│
  └─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘
       source              transform          filter              sink
    (generates data)   (processes data)   (enforces format)  (consumes data)

  Data flows left to right as Gst.Buffer objects (one per frame).
  Each arrow is a pad-link.  Data travels on background threads.
```

### 4.2 Elements

An **element** is a single processing node.  There are three kinds:

| Kind | Examples | Direction |
|---|---|---|
| **Source** | `videotestsrc`, `filesrc`, `appsrc` | only src pad |
| **Filter/Transform** | `videoconvert`, `nvvideoconvert`, `nvinfer` | sink + src pad |
| **Sink** | `autovideosink`, `fakesink`, `appsink` | only sink pad |

### 4.3 Pads

A **pad** is an input or output port on an element.
- **src pad** — data comes OUT of the element through this
- **sink pad** — data goes INTO the element through this
- A link connects a src pad to a sink pad

There are two kinds of pads:
- **Static pads** — always exist (most elements): `el.get_static_pad("src")`
- **Request pads** — created on demand (e.g. `nvstreammux`): `el.get_request_pad("sink_0")`
- **Sometimes pads** — appear at runtime (e.g. `uridecodebin`): you handle them in `"pad-added"` callback

### 4.4 Caps (capabilities)

**Caps** is the format contract between two connected pads.
Think of it as the "agreed data type" — like a dtype in numpy but richer.

```
video/x-raw,
  format=BGR,       ← pixel layout (BGR, RGB, RGBA, NV12, I420, …)
  width=1280,
  height=720,
  framerate=10/1    ← 10 fps
```

GStreamer **negotiates** caps automatically at READY→PAUSED state transition:
it intersects what the src pad can produce with what the sink pad can accept.
If they don't overlap → `NOT-NEGOTIATED` error at runtime.

You can force caps with a `capsfilter` element:
```
videotestsrc ! video/x-raw,format=BGR,width=640,height=480 ! fakesink
```

### 4.5 The state machine

Every element (and the whole pipeline) moves through 4 states:

```
  NULL  ──▶  READY  ──▶  PAUSED  ──▶  PLAYING
   ▲                        │
   └────────────────────────┘
           set_state(NULL) to stop
```

| State | What happens |
|---|---|
| `NULL` | Element created but not initialised |
| `READY` | Resources allocated, pads exist, caps not yet negotiated |
| `PAUSED` | Caps negotiated, pipeline ready to process data, clock not yet running |
| `PLAYING` | Data flowing, clock running |

In Python: `pipeline.set_state(Gst.State.PLAYING)`
State changes are **asynchronous** — use `pipeline.get_state(timeout)` to wait.

### 4.6 The Bus

The **bus** is GStreamer's message queue from pipeline → application.
You cannot access GStreamer objects from a non-GStreamer thread safely,
so GStreamer sends structured messages to the bus which you read in the main thread.

Key message types:
```python
Gst.MessageType.EOS        # end of stream — pipeline finished
Gst.MessageType.ERROR      # fatal error — pipeline stopped
Gst.MessageType.WARNING    # non-fatal warning
Gst.MessageType.STATE_CHANGED  # an element changed state
Gst.MessageType.BUFFERING  # source is buffering (network streams)
```

### 4.7 Buffers

A **Gst.Buffer** is one unit of data (typically one video frame).
Key fields:
```python
buf.pts       # presentation timestamp in nanoseconds
buf.dts       # decode timestamp in nanoseconds
buf.duration  # how long this buffer represents (1/fps in ns)
buf.offset    # frame counter (if set)
```

To read the raw bytes (zero-copy):
```python
ok, mapinfo = buf.map(Gst.MapFlags.READ)
data = mapinfo.data          # memoryview / bytes
array = np.frombuffer(data, dtype=np.uint8)
buf.unmap(mapinfo)           # ALWAYS unmap, or you leak memory
```

### 4.8 The GLib main loop

GStreamer's bus and signal callbacks run in a **GLib main loop**.
Without it, signals are never delivered and the process exits immediately.

```python
loop = GLib.MainLoop()
loop.run()    # blocks until loop.quit() is called
```

When you call `loop.quit()` from inside a callback, `loop.run()` returns.

---

## 5. Step 1 — hello pipeline

**File:** `01_gst_basics/01_hello_pipeline.py`

```bash
cd CSI-data-stream-experiments
python3 01_gst_basics/01_hello_pipeline.py
```

**What it does:**
- Builds this pipeline from a single string:
  ```
  videotestsrc num-buffers=60 pattern=smpte
    ! videoconvert
    ! autovideosink sync=false
  ```
- `videotestsrc` — software source that generates synthetic test frames
  (`pattern=smpte` = classic SMPTE colour bars; `num-buffers=60` = stop after 60 frames)
- `videoconvert` — converts pixel format if needed (e.g. I420 → RGB)
- `autovideosink` — detects your OS display system and opens a window

**Expected output (with display):**
```
[main] Setting pipeline to PLAYING …
[bus] pipeline state: null → ready
[bus] pipeline state: ready → paused
[bus] pipeline state: paused → playing
[bus] End-of-Stream — stopping.
[main] Pipeline stopped.
```
A window with SMPTE colour bars appears briefly.

**Expected output (headless / no display):**
```
[bus] ERROR: Could not initialise Xvfb or wayland display  (...)
```
Fix for headless: change `autovideosink` → `fakesink` in the pipeline string.

**What to learn from this:**
- `parse_launch()` is the fastest way to write a pipeline
- `!` links elements (src pad of left → sink pad of right)
- `key=value` sets element properties inline
- The bus loop pattern is the same in every GStreamer program

**Also try from the shell** (same pipeline, no Python):
```bash
gst-launch-1.0 videotestsrc num-buffers=60 pattern=smpte ! videoconvert ! autovideosink
```

---

## 6. Step 2 — appsink: per-frame callback

**File:** `01_gst_basics/02_appsink_callback.py`

```bash
python3 01_gst_basics/02_appsink_callback.py
```

**What it does:**
- Pipeline: `videotestsrc → videoconvert → appsink`
- Caps on appsink force the format to `video/x-raw,format=BGR,width=320,height=240`
  so we know exactly what bytes we receive
- Every frame fires the `on_new_sample` callback
- Inside the callback, frames are wrapped as numpy arrays (zero-copy)

**Expected output:**
```
[main] Running pipeline — expect 320x240 BGR frames …

  frame #001  pts=     0 ms  shape=(240, 320, 3)  mean_pixel=127.2  fmt=BGR
  frame #006  pts=   200 ms  shape=(240, 320, 3)  mean_pixel=130.1  fmt=BGR
  frame #011  pts=   400 ms  shape=(240, 320, 3)  mean_pixel=128.8  fmt=BGR
  ...
  frame #030  pts=   960 ms  shape=(240, 320, 3)  mean_pixel=129.5  fmt=BGR

[bus] EOS — processed 30 frames total.
```

**Why appsink is important:**
- This is how you get pixel data into Python / numpy / OpenCV / PyTorch
- `emit-signals=true` — enables the `new-sample` GSignal (callback-based)
- Alternative: `appsink.emit("pull-sample")` in a loop (polling)
- `max-buffers=1, drop=true` — if your Python processing is slower than the source,
  old frames are dropped instead of queuing up and blowing memory

**The callback contract:**
```python
def on_new_sample(appsink):
    sample = appsink.emit("pull-sample")   # MUST call this to consume the buffer
    # ... process ...
    return Gst.FlowReturn.OK               # MUST return this or pipeline stalls
```

**What to learn from this:**
- appsink is the bridge between GStreamer and Python/numpy
- `sample.get_buffer()` → `buf.map()` → numpy — this pattern is used everywhere
- Always `buf.unmap(mapinfo)` — memory leak otherwise

---

## 7. Step 3 — pad probe: intercept mid-pipeline

**File:** `01_gst_basics/03_pad_probe.py`

```bash
python3 01_gst_basics/03_pad_probe.py
```

**What it does:**
- Pipeline: `videotestsrc → videoconvert → fakesink`
- Attaches a **pad probe** to the sink pad of `fakesink`
- The probe callback fires for every buffer that crosses that pad
- Reads the buffer bytes and prints stats — the pipeline keeps running normally

**Expected output:**
```
[main] Probe attached (id=1)

  probe frame #01  pts=    0 ms  320x240  non-zero bytes=12288
  probe frame #02  pts=   33 ms  320x240  non-zero bytes=12288
  probe frame #03  pts=   66 ms  320x240  non-zero bytes=12288
  ...
  probe frame #20  pts=  627 ms  320x240  non-zero bytes=12288

[bus] EOS — total frames seen by probe: 20
```

**Pad probe vs appsink — when to use which:**

| | Pad probe | appsink |
|---|---|---|
| **Position** | Any pad in the pipeline | End of pipeline only |
| **Data flow** | Uninterrupted (probe is in-band) | You pull data out |
| **Return value** | `OK` (pass), `DROP` (discard), `HANDLED` | `FlowReturn.OK` |
| **DeepStream use** | YES — reading NvDsMeta on nvinfer src pad | Occasionally |
| **Modify buffer?** | YES — make writable copy first | YES |

**This is the DeepStream pattern.**
DeepStream attaches metadata (bounding boxes, class IDs) to buffers via `NvDsBatchMeta`.
You read that metadata with a pad probe on the nvinfer src pad — the pipeline keeps running,
frames keep flowing to the display/encoder, and your Python code reads detections.

**The probe contract:**
```python
def my_probe(pad, info, user_data):
    buf = info.get_buffer()
    # ... read or modify ...
    return Gst.PadProbeReturn.OK     # pass the buffer through unchanged
    # return Gst.PadProbeReturn.DROP  # silently discard the buffer
```

---

## 8. Step 4 — appsrc: push your own data in

**File:** `02_appsrc_csi/01_appsrc_basics.py`

```bash
python3 02_appsrc_csi/01_appsrc_basics.py
```

**What it does:**
- Pipeline: `appsrc → videoconvert → fakesink`
- A background thread generates 60 synthetic frames (numpy arrays) and
  pushes them into the pipeline one at a time
- Each frame is wrapped as a `Gst.Buffer` with the correct PTS timestamp

**Expected output:**
```
[push] frame 000  pts=0 ms
[push] frame 001  pts=33 ms
[push] frame 002  pts=66 ms
...
[push] frame 059  pts=1967 ms
[push] EOS sent
[bus] EOS received — done.
```

**How appsrc works:**

```
  Your Python thread              GStreamer streaming thread
  ──────────────────              ──────────────────────────
  numpy array / bytes
       │
  Gst.Buffer.new_wrapped(bytes)   ← zero-copy wrapper
       │
  buf.pts = frame_idx * FRAME_NS  ← set timestamp
  buf.duration = FRAME_NS
       │
  appsrc.emit("push-buffer", buf) ────────────────────────▶  videoconvert ──▶ ...
                                                                (pipeline continues)
  appsrc.emit("end-of-stream")    ────────────────────────▶  EOS propagates downstream
```

**Key appsrc properties:**
```python
src.set_property("caps",    Gst.Caps.from_string("video/x-raw,format=BGR,..."))
src.set_property("format",  Gst.Format.TIME)   # timestamps in nanoseconds
src.set_property("is-live", True)               # source is a live camera/sensor
src.set_property("block",   True)               # push-buffer blocks if pipeline is full
```

**`block=true` is important.**
If `block=false` and you push faster than the pipeline can process,
`push-buffer` returns `WRONG_STATE` or `FLUSHING` and frames are lost.
With `block=true`, `push-buffer` blocks until the pipeline is ready — built-in backpressure.

---

## 9. Step 5 — full CSI round-trip

**File:** `02_appsrc_csi/02_csi_to_gstreamer.py`
**Requires:** `mock_csi_stream.bin` (generated in Step 0)

```bash
python3 02_appsrc_csi/02_csi_to_gstreamer.py
```

**What it does:**
- Reads `mock_csi_stream.bin` frame-by-frame with `CSIPacketReader`
- Each frame (720×1280 RGB uint8 numpy array) is pushed into GStreamer via `appsrc`
- `videoconvert` converts RGB → BGR (OpenCV convention)
- `appsink` delivers BGR frames to Python
- The callback prints the centre pixel of each frame

**Expected output:**
```
[main] Streaming mock_csi_stream.bin  (1280×720×3 RGB @ 10 fps) …

  [sink] frame=001  pts=    0ms  centre_px=[255 255 255]  fps=0.0
  [sink] frame=002  pts=  100ms  centre_px=[255 255 255]  fps=9.8
  [sink] frame=003  pts=  200ms  centre_px=[255 255 255]  fps=9.9
  ...
```

The centre pixel is `[255, 255, 255]` (white) because the frame number text
is not centred exactly on the pixel — the background is white.
To verify you're reading the correct frames, add this to the callback:
```python
# Quick visual check: save frame 0, 100, 200 as PNG
from PIL import Image
if stats["frames"] in (1, 101, 201):
    Image.fromarray(frame[:,:,::-1]).save(f"frame_{stats['frames']}.png")
```
Open `frame_1.png` in an image viewer — you should see the number "0" (frame index 0).

**The full pipeline data flow:**
```
mock_csi_stream.bin
  └─ CSIPacketReader.frames()     ← Python: parse binary, yield numpy array
       └─ Gst.Buffer.new_wrapped  ← Python: wrap bytes, set PTS
            └─ appsrc.push-buffer ← Python → GStreamer handoff
                 └─ appsrc element
                      └─ videoconvert    ← RGB → BGR pixel format conversion
                           └─ appsink.new-sample  ← GStreamer → Python handoff
                                └─ on_new_sample callback  ← YOUR CODE HERE
```

---

## 10. Step 6 — plugin inspection tools

These scripts help you understand what GStreamer has installed and what formats
each element supports.  Use them whenever you're confused about caps or element names.

### 6a — inspect the plugin registry

```bash
# List all installed plugins
python3 04_plugins/inspect_plugins.py plugins

# Filter by name (e.g. find all NVIDIA plugins)
python3 04_plugins/inspect_plugins.py plugins nvidia

# List all elements in a specific plugin
python3 04_plugins/inspect_plugins.py plugin coreelements
python3 04_plugins/inspect_plugins.py plugin nvdsgst

# Inspect a specific element (properties + pad templates)
python3 04_plugins/inspect_plugins.py element appsrc
python3 04_plugins/inspect_plugins.py element appsink
python3 04_plugins/inspect_plugins.py element videoconvert
python3 04_plugins/inspect_plugins.py element nvstreammux

# Find elements that can handle a specific caps
python3 04_plugins/inspect_plugins.py caps "video/x-raw,format=BGR"
python3 04_plugins/inspect_plugins.py caps "video/x-h264"
```

**Expected output for `element appsink`:**
```
============================================================
Element: appsink
  Long name : App Sink
  Class     : Generic/Sink
  Rank      : none

  Pad templates:
    [sink]  presence=ALWAYS
      ANY

  Properties (24):
    buffer-list                         [rw]  default=False
    caps                                [rw]  default=None
    drop                                [rw]  default=False
    emit-signals                        [rw]  default=False
    ...
```

**The shell equivalent** (does the same thing without Python):
```bash
gst-inspect-1.0 appsink
gst-inspect-1.0 --plugin coreelements
gst-inspect-1.0 | grep nvidia
```

### 6b — caps explorer

```bash
# Print the negotiated caps at every pad in a pipeline
python3 04_plugins/caps_explorer.py \
  "videotestsrc num-buffers=5 ! videoconvert ! video/x-raw,format=BGR ! fakesink"
```

**Expected output:**
```
Negotiated caps at each pad (printed on first buffer):

  [videotestsrc0] src  caps: video/x-raw, format=(string)BGRx, width=(int)320, ...
  [videoconvert0] sink caps: video/x-raw, format=(string)BGRx, width=(int)320, ...
  [videoconvert0] src  caps: video/x-raw, format=(string)BGR,  width=(int)320, ...
  [capsfilter0]   sink caps: video/x-raw, format=(string)BGR,  width=(int)320, ...
  [fakesink0]     sink caps: video/x-raw, format=(string)BGR,  width=(int)320, ...
```

This shows you the **actual** format at each connection point at runtime.
Use it when you get a "not-negotiated" error to find exactly where the format mismatch is.

---

## 11. Step 7 — DeepStream pipeline (needs GPU)

**File:** `03_deepstream/01_ds_pipeline.py`
**Requires:** NVIDIA GPU + DeepStream SDK + `pyds` Python bindings

```bash
# Set env vars pointing to your DeepStream sample files
export GST_SOURCE="file:///opt/nvidia/deepstream/deepstream/samples/streams/sample_720p.mp4"
export PGIE_CONFIG="/opt/nvidia/deepstream/deepstream/samples/configs/deepstream-app/config_infer_primary.txt"

python3 03_deepstream/01_ds_pipeline.py
```

**What it does:**
```
uridecodebin (MP4 file)
     │
  nvstreammux  ← batches frames from N sources into one GPU tensor batch
     │
  nvinfer      ← runs TensorRT object detection (ResNet / YOLO / etc.)
     │   └── [pad probe here] ← reads bounding boxes from NvDsBatchMeta
  nvdsosd      ← draws bounding boxes on the frame (GPU)
     │
  nvvideoconvert
     │
  nveglglessink  (display window)
```

**Expected output (with detections):**
```
[main] Starting DeepStream pipeline …
       source : file:///opt/nvidia/deepstream/...
       config : /opt/nvidia/deepstream/...

  [probe] frame=0  src=0  class=2(Car)    conf=0.92  bbox=(142,380,120x55)
  [probe] frame=0  src=0  class=0(Person) conf=0.87  bbox=(380,290,45x110)
  [probe] frame=1  src=0  class=2(Car)    conf=0.94  bbox=(145,382,118x53)
  ...
```

### DeepStream key concepts

**NvDsBatchMeta** — the metadata bus:
```
GstBuffer
  └─ NvDsBatchMeta           ← one per batch (attached to the GstBuffer)
       └─ NvDsFrameMeta[]    ← one per source frame in the batch
            ├─ frame_num
            ├─ source_id
            └─ NvDsObjectMeta[]   ← one per detected object
                 ├─ class_id
                 ├─ obj_label     (e.g. "Car", "Person")
                 ├─ confidence    (0.0 – 1.0)
                 └─ rect_params   (left, top, width, height in pixels)
```

**To read it in a pad probe:**
```python
import pyds

def my_probe(pad, info, _):
    gst_buffer = info.get_buffer()
    batch_meta  = pyds.gst_buffer_get_nvds_batch_meta(hash(gst_buffer))

    l_frame = batch_meta.frame_meta_list
    while l_frame:
        frame_meta = pyds.NvDsFrameMeta.cast(l_frame.data)
        l_obj = frame_meta.obj_meta_list
        while l_obj:
            obj = pyds.NvDsObjectMeta.cast(l_obj.data)
            print(obj.class_id, obj.confidence, obj.rect_params.left)
            try: l_obj = l_obj.next
            except StopIteration: break
        try: l_frame = l_frame.next
        except StopIteration: break

    return Gst.PadProbeReturn.OK
```

**nvstreammux properties you must set:**
```python
mux.set_property("batch-size",  N)       # number of input sources
mux.set_property("width",       1280)    # output resolution
mux.set_property("height",      720)
mux.set_property("batched-push-timeout", 4_000_000)  # microseconds
```

---

## 12. Step 8 — DeepStream with your CSI frames

**File:** `03_deepstream/02_ds_appsrc.py`
**Requires:** `mock_csi_stream.bin` + NVIDIA GPU + DeepStream

```bash
export PGIE_CONFIG="/opt/nvidia/deepstream/deepstream/samples/configs/deepstream-app/config_infer_primary.txt"
python3 03_deepstream/02_ds_appsrc.py
```

**What it does:**
- Reads CSI frames from `mock_csi_stream.bin`
- Converts RGB → RGBA (nvstreammux requires 4-channel input)
- Pushes via `appsrc` → `nvstreammux` → `nvinfer` → pad probe
- Prints DeepStream metadata (or raw frame number if pyds not available)

**Expected output (with DeepStream):**
```
[main] Streaming CSI RGB frames (1280×720) → DeepStream …

  [probe] DS frame=0  n_objs=0
  [probe] DS frame=1  n_objs=0
  ...
```

No objects detected because our frames are synthetic (numbers on white background).
To test with real detections, replace `mock_csi_stream.bin` with a real camera feed
or adapt the pipeline to use `nvarguscamerasrc` (Jetson MIPI CSI-2 camera).

---

## 13. Roadmap: object detection + save results

This is where you're heading.  Here is the plan:

### Stage 1 — detection on a file (no custom source)
```bash
# Use DeepStream's own sample app
deepstream-app -c /opt/nvidia/deepstream/deepstream/samples/configs/deepstream-app/source1_usb_dec_infer_resnet_int8.txt
```

### Stage 2 — detection on your CSI stream with results to CSV
Pipeline to build next:
```
appsrc (your CSI frames)
  └─ nvstreammux
       └─ nvinfer           ← primary detection (e.g. YOLOv8 TRT engine)
            └─ [pad probe]  ← collect NvDsObjectMeta into a Python list
                 └─ nvdsosd ← draw boxes
                      └─ nvvideoconvert
                           └─ nvv4l2h264enc   ← encode to H.264
                                └─ mp4mux
                                     └─ filesink  ← save annotated video
```
While the pad probe collects detections, write them to CSV:
```python
import csv
writer = csv.writer(open("detections.csv", "w"))
writer.writerow(["frame", "class_id", "label", "confidence", "x", "y", "w", "h"])

def probe(pad, info, _):
    # ... iterate NvDsObjectMeta ...
    writer.writerow([frame_num, obj.class_id, obj.obj_label,
                     obj.confidence, rect.left, rect.top, rect.width, rect.height])
    return Gst.PadProbeReturn.OK
```

### Stage 3 — custom YOLOv8 model
```bash
# Export YOLOv8 to ONNX then to TensorRT
pip install ultralytics
yolo export model=yolov8n.pt format=onnx
trtexec --onnx=yolov8n.onnx --saveEngine=yolov8n.engine --fp16
# Point PGIE_CONFIG to a config file referencing yolov8n.engine
```

### Stage 4 — live CSI camera
Replace `appsrc` + file reader with `nvarguscamerasrc` (Jetson) or `v4l2src` (USB):
```
nvarguscamerasrc sensor-id=0 ! nvstreammux ! nvinfer ! ...
```

---

## 14. Common errors and fixes

### `Could not create element 'autovideosink'`
```bash
sudo apt install gstreamer1.0-plugins-good
# or headless: change autovideosink → fakesink
```

### `not-negotiated` error
Caps mismatch between two elements. Run `caps_explorer.py` to find the mismatch:
```bash
python3 04_plugins/caps_explorer.py "your pipeline string here"
```

### `No module named 'gi'`
```bash
sudo apt install python3-gst-1.0
# or: pip3 install PyGObject
```

### `ImportError: No module named 'pyds'`
DeepStream Python bindings not installed:
```bash
cd /opt/nvidia/deepstream/deepstream/lib
pip3 install pyds-*.whl
```

### appsrc `push-buffer` returns `FLUSHING` or `WRONG_STATE`
The pipeline is shutting down (EOS received from another source, or error).
Always check the return value and stop pushing on non-OK returns.

### `GStreamer-WARNING: erroneous pipeline: no element 'nvinfer'`
DeepStream SDK not installed, or `GST_PLUGIN_PATH` not set:
```bash
export GST_PLUGIN_PATH=/opt/nvidia/deepstream/deepstream/lib/gst-plugins
```

### `CRC mismatch` from `csi_parser.py`
The binary file is corrupt or truncated.  Re-run `create_mock_csi.py`.

### `Pillow not installed` warning from `create_mock_csi.py`
```bash
pip3 install Pillow
```

---

## 15. Quick reference card

### Shell commands

```bash
# GStreamer version
gst-launch-1.0 --version

# Run a pipeline from the shell
gst-launch-1.0 videotestsrc ! autovideosink
gst-launch-1.0 videotestsrc num-buffers=30 pattern=ball ! videoconvert ! fakesink

# Inspect an element
gst-inspect-1.0 appsink
gst-inspect-1.0 nvstreammux

# List all elements in a plugin
gst-inspect-1.0 --plugin coreelements

# List plugins matching a pattern
gst-inspect-1.0 | grep -i nvidia

# Play a video file (all GStreamer)
gst-launch-1.0 playbin uri=file:///path/to/video.mp4

# Save camera to file
gst-launch-1.0 v4l2src ! videoconvert ! x264enc ! mp4mux ! filesink location=out.mp4

# DeepStream version
deepstream-app --version
```

### Python command sequence

```bash
# 0. Generate the mock data
python3 create_mock_csi.py

# 0b. Verify parser
python3 utils/csi_parser.py mock_csi_stream.bin

# 1. Hello pipeline
python3 01_gst_basics/01_hello_pipeline.py

# 2. Per-frame appsink callback
python3 01_gst_basics/02_appsink_callback.py

# 3. Pad probe
python3 01_gst_basics/03_pad_probe.py

# 4. appsrc basics
python3 02_appsrc_csi/01_appsrc_basics.py

# 5. CSI file → GStreamer round-trip
python3 02_appsrc_csi/02_csi_to_gstreamer.py

# 6a. List all installed plugins
python3 04_plugins/inspect_plugins.py plugins

# 6b. Inspect a specific element
python3 04_plugins/inspect_plugins.py element appsink
python3 04_plugins/inspect_plugins.py element videoconvert

# 6c. See negotiated caps in a pipeline
python3 04_plugins/caps_explorer.py "videotestsrc num-buffers=5 ! videoconvert ! fakesink"

# 7. DeepStream pipeline (GPU required)
export GST_SOURCE="file:///opt/nvidia/deepstream/deepstream/samples/streams/sample_720p.mp4"
export PGIE_CONFIG="/opt/nvidia/deepstream/deepstream/samples/configs/deepstream-app/config_infer_primary.txt"
python3 03_deepstream/01_ds_pipeline.py

# 8. CSI frames through DeepStream (GPU required)
python3 03_deepstream/02_ds_appsrc.py
```

### Key GStreamer elements cheat sheet

| Element | Plugin package | What it does |
|---|---|---|
| `videotestsrc` | gst-plugins-base | Generate test video (colour bars, ball, etc.) |
| `filesrc` | gst-plugins-base | Read bytes from a file |
| `appsrc` | gst-plugins-base | You push buffers in from Python |
| `appsink` | gst-plugins-base | You pull buffers out to Python |
| `videoconvert` | gst-plugins-base | Convert pixel format (RGB↔BGR↔NV12…) |
| `videoscale` | gst-plugins-base | Resize video frames |
| `capsfilter` | gst-plugins-base | Enforce a caps (format/resolution/fps) |
| `fakesink` | gst-plugins-base | Discard all data (useful for testing) |
| `identity` | gst-plugins-base | Pass-through (useful for probes) |
| `queue` | gst-plugins-base | Decouple threads (add a thread boundary) |
| `tee` | gst-plugins-base | Split one stream into N branches |
| `autovideosink` | gst-plugins-good | Auto-detect display and show video |
| `v4l2src` | gst-plugins-good | Read from V4L2 camera (USB camera) |
| `x264enc` | gst-plugins-ugly | H.264 software encoder |
| `mp4mux` | gst-plugins-good | Mux into MP4 container |
| `filesink` | gst-plugins-base | Write bytes to a file |
| `nvstreammux` | DeepStream | Batch N sources for GPU inference |
| `nvinfer` | DeepStream | TensorRT inference |
| `nvtracker` | DeepStream | Object tracking |
| `nvdsosd` | DeepStream | Draw bounding boxes on GPU |
| `nvvideoconvert` | DeepStream | GPU-accelerated format conversion |
| `nvarguscamerasrc` | DeepStream/Jetson | Jetson MIPI CSI-2 camera |
| `nvv4l2h264enc` | DeepStream | GPU H.264 encoder |

---

## 16. Mock packet format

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

`data_id = 0x24` = MIPI CSI-2 data type for RGB888
File size: 600 frames × (6 + 2,764,800 + 2) ≈ **1.66 GB**
