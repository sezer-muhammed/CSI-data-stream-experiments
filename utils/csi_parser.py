"""
utils/csi_parser.py
===================
Parses the binary packet format produced by create_mock_csi.py.

Packet layout (little-endian):
  [0]         data_id    : u8   (= (virtual_channel << 6) | 0x24  for RGB888)
  [1]         pad        : u8   (0x00)
  [2:6]       word_count : u32  (payload length in bytes)
  [6 : 6+wc]  payload    : bytes  (HEIGHT × WIDTH × 3  raw RGB uint8, row-major)
  [6+wc : 6+wc+2]  crc16 : u16  (zlib.crc32(payload) & 0xFFFF)
"""

import struct
import zlib
import numpy as np
from pathlib import Path
from typing import Iterator, Tuple

# Frame dimensions — must match create_mock_csi.py
WIDTH    = 1280
HEIGHT   = 720
CHANNELS = 3          # RGB

HEADER_SIZE = 6       # data_id(1) + pad(1) + word_count(4)
FOOTER_SIZE = 2       # crc16(2)
FRAME_BYTES = HEIGHT * WIDTH * CHANNELS   # 2,764,800


class CSIPacketReader:
    """
    Iterates over frames in a mock CSI binary stream file.

    Usage
    -----
    with CSIPacketReader("mock_csi_stream.bin") as r:
        for frame_idx, (header, frame) in enumerate(r.frames()):
            # frame is a (720, 1280, 3) uint8 numpy array — standard RGB image
            print(frame_idx, frame.shape)
    """

    def __init__(self, path: str, verify_crc: bool = True):
        self.path       = Path(path)
        self.verify_crc = verify_crc
        self._fh        = None

    def __enter__(self):
        self._fh = self.path.open("rb")
        return self

    def __exit__(self, *_):
        if self._fh:
            self._fh.close()

    def packets(self) -> Iterator[Tuple[dict, bytes]]:
        """Yield (header_dict, raw_payload_bytes) for every packet in the file."""
        fh = self._fh
        while True:
            hdr_bytes = fh.read(HEADER_SIZE)
            if len(hdr_bytes) < HEADER_SIZE:
                break   # EOF

            data_id, _pad, word_count = struct.unpack("<BBI", hdr_bytes)
            payload   = fh.read(word_count)
            crc_bytes = fh.read(FOOTER_SIZE)

            if len(payload) < word_count or len(crc_bytes) < FOOTER_SIZE:
                break   # truncated file

            crc_stored = struct.unpack("<H", crc_bytes)[0]

            if self.verify_crc:
                crc_calc = zlib.crc32(payload) & 0xFFFF
                if crc_calc != crc_stored:
                    raise ValueError(
                        f"CRC mismatch at offset ~{fh.tell()}: "
                        f"stored={crc_stored:#06x}  calculated={crc_calc:#06x}"
                    )

            header = {
                "data_id"    : data_id,
                "data_type"  : data_id & 0x3F,        # lower 6 bits
                "virtual_ch" : (data_id >> 6) & 0x03, # upper 2 bits
                "word_count" : word_count,
                "crc16"      : crc_stored,
            }
            yield header, payload

    def frames(self) -> Iterator[Tuple[dict, np.ndarray]]:
        """
        Yield (header_dict, frame) where frame has shape (HEIGHT, WIDTH, CHANNELS)
        and dtype uint8 — a standard RGB image you can pass directly to OpenCV,
        PIL, or GStreamer.
        """
        for header, payload in self.packets():
            # Interpret the raw bytes as a packed uint8 RGB image
            frame = np.frombuffer(payload, dtype=np.uint8).reshape(HEIGHT, WIDTH, CHANNELS)
            yield header, frame


# ── Quick self-test ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys, time

    path = sys.argv[1] if len(sys.argv) > 1 else "mock_csi_stream.bin"
    print(f"Parsing {path} …")

    t0 = time.perf_counter()
    count = 0
    with CSIPacketReader(path) as r:
        for i, (hdr, frame) in enumerate(r.frames()):
            count = i + 1
            if i % 50 == 0:
                elapsed = time.perf_counter() - t0
                fps = count / elapsed if elapsed > 0 else 0
                print(f"  frame {i:03d}  shape={frame.shape}  "
                      f"dtype={frame.dtype}  mean={frame.mean():.1f}  "
                      f"parse_fps={fps:.1f}")

    print(f"\nTotal frames parsed: {count}  "
          f"in {time.perf_counter() - t0:.2f} s")
