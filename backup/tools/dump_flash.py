#!/usr/bin/env python3
"""Read the 512 KB SPI flash (FPGA bitstream) of the Hantek 6254BD over USB.

Sends only vendor request 0xF1 IN, as dsoReadFlash in Hantek's Windows
driver does: 8192 reads of 64 bytes. The FX2 firmware keeps the flash
address in RAM; it is 0 after power-up and advances with every read, so
run this right after powering the scope on, and power-cycle it afterwards
(the FX2 keeps driving the SPI lines).
"""

import argparse
import hashlib
import os
import sys
from pathlib import Path

from hantek_usb import control_read, open_device

REQ_FLASH_READ = 0xF1
FLASH_READ_VALUE = 0x1E00  # as dsoReadFlash passes it; the firmware ignores it
CHUNK = 64
FLASH_SIZE = 512 * 1024
BITSTREAM_SYNC = bytes.fromhex("aa995566")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        sys.exit(f"refusing to overwrite {args.output}")

    fd = open_device()
    image = bytearray()
    try:
        for offset in range(0, FLASH_SIZE, CHUNK):
            image += control_read(fd, REQ_FLASH_READ, FLASH_READ_VALUE, CHUNK)
            if offset % (64 * 1024) == 0:
                print(f"{offset // 1024:4d} KB", flush=True)
    finally:
        os.close(fd)

    args.output.write_bytes(image)
    sync = image.find(BITSTREAM_SYNC)
    print(f"saved {len(image)} bytes to {args.output}, sha256 {hashlib.sha256(image).hexdigest()}")
    print(f"bitstream sync word at 0x{sync:x}" if sync >= 0 else "WARNING: no bitstream sync word found")


if __name__ == "__main__":
    main()
