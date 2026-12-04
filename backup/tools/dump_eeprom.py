#!/usr/bin/env python3
"""Read-only backup of the Hantek 6254BD EEPROM blocks over USB.

Issues only vendor control IN requests; nothing is sent to the device.
"""

import argparse
import hashlib
import os
from pathlib import Path

from hantek_usb import (CALIBRATION_ADDR, CALIBRATION_LEN, REQ_EEPROM,
                        REQ_ID_READ, control_read, open_device)

# (file name, request, wValue address, length). The SDK reads the 0x1B00
# block with a caller-defined length; 1024 bytes covers it with margin.
BLOCKS = [
    ("info_1580.bin", REQ_EEPROM, 0x1580, 71),
    ("id_15f0.bin", REQ_ID_READ, 0x15F0, 4),
    ("calibration_1600.bin", REQ_EEPROM, CALIBRATION_ADDR, CALIBRATION_LEN),
    ("unknown_1b00.bin", REQ_EEPROM, 0x1B00, 1024),
]


def describe(data: bytes) -> str:
    if data == b"\xff" * len(data):
        return "WARNING: all 0xFF"
    if data == b"\x00" * len(data):
        return "WARNING: all 0x00"
    return f"{len(set(data))} distinct byte values"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out_dir", type=Path)
    args = parser.parse_args()

    fd = open_device()
    args.out_dir.mkdir(parents=True, exist_ok=False)
    manifest = []
    try:
        for name, request, value, length in BLOCKS:
            data = control_read(fd, request, value, length)
            (args.out_dir / name).write_bytes(data)
            manifest.append(f"{hashlib.sha256(data).hexdigest()}  {name}")
            print(f"{name}: {length} bytes, {describe(data)}")
    finally:
        os.close(fd)
    (args.out_dir / "SHA256SUMS").write_text("\n".join(manifest) + "\n")
    print(f"saved to {args.out_dir}")


if __name__ == "__main__":
    main()
