#!/usr/bin/env python3
"""Extract the FX2 firmware from a 24LC64 image and list the vendor requests it handles.

The FX2 boots from the EEPROM in Cypress "C2" format: an 8-byte header
(0xC2, VID, PID, DID, config), then records of <length:2 BE> <address:2 BE>
<data>, ended by a record whose length has bit 15 set. The records are
placed into the 8051 code space, which is written out as a flat image.

The request list comes from the firmware's dispatch on bRequest, a chain
of `ADD A,#-delta` / `DEC A` followed by `JZ`/`JNZ`; it is found by
searching for the first comparison with 0xA2, which every 6254BD firmware
handles (EEPROM read).
"""

import argparse
import struct
import sys
from pathlib import Path

C2_MAGIC = 0xC2
CODE_SPACE = 0x4000
FIRST_REQUEST = 0xA2

OP_ADD_IMM, OP_DEC_A, OP_JZ, OP_JNZ, OP_LJMP = 0x24, 0x14, 0x60, 0x70, 0x02


def extract(image: bytes) -> tuple:
    magic, vid, pid, did, cfg = struct.unpack_from("<BHHHB", image, 0)
    if magic != C2_MAGIC:
        sys.exit(f"not a C2 boot image (first byte 0x{magic:02x})")
    code = bytearray(CODE_SPACE)
    end = 0
    pos = 8
    while True:
        length, address = struct.unpack_from(">HH", image, pos)
        pos += 4
        if length & 0x8000:
            break
        code[address:address + length] = image[pos:pos + length]
        end = max(end, address + length)
        pos += length
    return (vid, pid, did, cfg), bytes(code[:end])


def vendor_requests(code: bytes) -> list:
    """(request, handler address) pairs of the bRequest dispatch chain."""
    start = next((i for i in range(len(code) - 1)
                  if code[i] == OP_ADD_IMM and code[i + 1] == (-FIRST_REQUEST) & 0xFF), None)
    if start is None:
        return []
    handlers, value, pos = [], 0, start
    while pos < len(code):
        op = code[pos]
        if op == OP_ADD_IMM:
            value = (value - code[pos + 1]) & 0xFF
            pos += 2
        elif op == OP_DEC_A:
            value = (value + 1) & 0xFF
            pos += 1
        elif op in (OP_JZ, OP_JNZ):
            rel = code[pos + 1] - 256 if code[pos + 1] > 127 else code[pos + 1]
            target = pos + 2 + rel
            pos += 2
            if op == OP_JNZ and code[pos] == OP_LJMP:
                handlers.append((value, code[pos + 1] << 8 | code[pos + 2]))
                pos += 3
            elif op == OP_JZ:
                handlers.append((value, target))
        elif op == OP_LJMP:
            pos += 3
        else:
            break
    return handlers


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("eeprom_image", type=Path)
    parser.add_argument("-o", "--output", type=Path, help="write the flat 8051 code image here")
    args = parser.parse_args()

    (vid, pid, did, cfg), code = extract(args.eeprom_image.read_bytes())
    print(f"C2 image: VID:PID {vid:04x}:{pid:04x}, DID {did:04x}, config 0x{cfg:02x}, code 0x0000-0x{len(code) - 1:04x}")
    for request, handler in vendor_requests(code):
        print(f"  vendor request 0x{request:02X} -> handler 0x{handler:04x}")
    if args.output:
        if args.output.exists():
            sys.exit(f"refusing to overwrite {args.output}")
        args.output.write_bytes(code)
        print(f"wrote {len(code)} bytes to {args.output}")


if __name__ == "__main__":
    main()
