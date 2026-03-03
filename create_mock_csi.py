"""
create_mock_csi.py
==================
Generates mock_csi_stream.bin — a binary stream of 1280×720 RGB frames.

Each frame is a white image with the frame number written in large black text,
so you can visually verify that any parser / pipeline is reading the right frame.

Packet format (one packet per frame, little-endian):
  ┌─────────┬──────┬───────────────────┐
  │ data_id │ pad  │    word_count     │   ← header  (6 bytes)
  │  (u8)   │ (u8) │      (u32)        │
  └─────────┴──────┴───────────────────┘
  ┌─────────────────────────────────────────────────────────────────┐
  │            payload  (word_count bytes)                          │
  │   HEIGHT × WIDTH × 3 bytes  (raw RGB, row-major, uint8)        │
  └─────────────────────────────────────────────────────────────────┘
  ┌──────────────────┐
  │   crc16  (u16)   │   ← footer (2 bytes)  zlib.crc32 & 0xFFFF
  └──────────────────┘

data_id = (VIRTUAL_CHANNEL << 6) | data_type
  where data_type = 0x24  (MIPI CSI-2 RGB888)

File size: 600 frames × (6 + 1280×720×3 + 2) = ~1.66 GB
"""

import struct
import zlib
import numpy as np
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
    _PIL = True
except ImportError:
    _PIL = False
    print("[warn] Pillow not installed — using numpy fallback for text rendering.")
    print("       Install with:  pip install Pillow")

# ── Configuration ─────────────────────────────────────────────────────────────
WIDTH    = 1280
HEIGHT   = 720
CHANNELS = 3          # RGB

FPS      = 10
DURATION = 60         # seconds
TOTAL_FRAMES = FPS * DURATION   # 600

OUTPUT_FILE = "mock_csi_stream.bin"

# MIPI CSI-2 RGB888 data type
DT_RGB888       = 0x24
VIRTUAL_CHANNEL = 0
DATA_ID         = (VIRTUAL_CHANNEL << 6) | DT_RGB888

HEADER_SIZE = 6   # data_id(1) + pad(1) + word_count(4)
FOOTER_SIZE = 2   # crc16(2)
FRAME_BYTES = HEIGHT * WIDTH * CHANNELS   # 2,764,800 bytes per frame


# ── Frame rendering ────────────────────────────────────────────────────────────

def _find_font(size: int):
    """Return a PIL font at the requested size, trying common system paths."""
    candidates = [
        "arial.ttf",
        "Arial.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except (IOError, OSError):
            pass
    # Fall back to the built-in bitmap font (small but always available)
    return ImageFont.load_default()


def make_frame_pil(frame_idx: int) -> np.ndarray:
    """Render a white 1280×720 RGB image with the frame number centred in black."""
    img  = Image.new("RGB", (WIDTH, HEIGHT), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    text = str(frame_idx)
    font = _find_font(300)

    # textbbox returns (left, top, right, bottom) relative to the anchor
    bbox   = draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]

    x = (WIDTH  - text_w) // 2 - bbox[0]
    y = (HEIGHT - text_h) // 2 - bbox[1]

    draw.text((x, y), text, fill=(0, 0, 0), font=font)
    return np.array(img)   # (HEIGHT, WIDTH, 3) uint8


def make_frame_numpy(frame_idx: int) -> np.ndarray:
    """
    Numpy-only fallback: white frame with a thick black horizontal bar
    whose position encodes the frame number (no real text, just a visual marker).
    """
    frame = np.full((HEIGHT, WIDTH, CHANNELS), 255, dtype=np.uint8)

    # Draw a wide black bar whose Y position = fraction of total frames
    y = int((frame_idx / max(TOTAL_FRAMES - 1, 1)) * (HEIGHT - 40))
    frame[y : y + 40, :, :] = 0

    # Draw a narrow white 'tick' whose X position = frame_idx * spacing
    tick_x = (frame_idx * 2) % WIDTH
    frame[y : y + 40, tick_x : tick_x + 8, :] = 255

    return frame


def make_frame(frame_idx: int) -> np.ndarray:
    if _PIL:
        return make_frame_pil(frame_idx)
    return make_frame_numpy(frame_idx)


# ── Packet builder ─────────────────────────────────────────────────────────────

def build_packet(payload: bytes) -> bytes:
    """
    Wrap raw RGB payload in a CSI-2-style long packet.

    Header: data_id(u8) + pad(u8) + word_count(u32)  →  6 bytes
    Footer: crc16(u16)                                 →  2 bytes
    """
    word_count = len(payload)
    header     = struct.pack("<BBI", DATA_ID, 0x00, word_count)
    crc16      = zlib.crc32(payload) & 0xFFFF
    footer     = struct.pack("<H", crc16)
    return header + payload + footer


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    file_size_mb = (HEADER_SIZE + FRAME_BYTES + FOOTER_SIZE) * TOTAL_FRAMES / 1024 / 1024

    print("Generating mock CSI stream …")
    print(f"  Resolution   : {WIDTH} × {HEIGHT} × {CHANNELS}  (RGB)")
    print(f"  FPS          : {FPS}")
    print(f"  Duration     : {DURATION} s  ({TOTAL_FRAMES} frames)")
    print(f"  Output       : {OUTPUT_FILE}")
    print(f"  Estimated size: {file_size_mb:.0f} MB  (~{file_size_mb/1024:.2f} GB)")
    print()

    path = Path(OUTPUT_FILE)

    with path.open("wb") as f:
        for frame_idx in range(TOTAL_FRAMES):
            frame   = make_frame(frame_idx)      # (720, 1280, 3) uint8
            payload = frame.tobytes()            # row-major RGB bytes
            packet  = build_packet(payload)
            f.write(packet)

            if (frame_idx + 1) % 50 == 0 or frame_idx == 0:
                pct = (frame_idx + 1) / TOTAL_FRAMES * 100
                print(f"  frame {frame_idx+1:3d}/{TOTAL_FRAMES}  ({pct:.0f}%)")

    actual_mb = path.stat().st_size / 1024 / 1024
    print(f"\nDone.  {path}  ({actual_mb:.0f} MB)")


if __name__ == "__main__":
    main()
