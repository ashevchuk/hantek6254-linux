#!/usr/bin/env python3
"""Restore the Hantek 6254BD calibration block (EEPROM 0x1600) from a backup.

Writes the image byte for byte with the same vendor request Hantek's SDK uses
when it saves self-calibration results. The SDK adds 5 to each value before
saving; that adjustment belongs to its self-calibration and is deliberately
not applied here, because the backup already holds the stored bytes.

With --image, writes a table made by `hantek6254.py calibrate` instead of a
backup; that image already holds the stored values too.

Without --write the script only compares the device with the image.
"""

import argparse
import hashlib
import os
import sys
from pathlib import Path

from hantek_usb import (CALIBRATION_ADDR, CALIBRATION_LEN, REQ_EEPROM,
                        control_read, control_write, open_device)

IMAGE_NAME = "calibration_1600.bin"
VALID_MARKER = 0xFBCF  # last value of a calibrated offset table


def load_verified_image(backup_dir: Path) -> bytes:
    image = (backup_dir / IMAGE_NAME).read_bytes()
    if len(image) != CALIBRATION_LEN:
        sys.exit(f"{IMAGE_NAME}: {len(image)} bytes, expected {CALIBRATION_LEN}")
    sums = {}
    for line in (backup_dir / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        sums[name] = digest
    if sums.get(IMAGE_NAME) != hashlib.sha256(image).hexdigest():
        sys.exit(f"{IMAGE_NAME}: checksum does not match SHA256SUMS, refusing to use it")
    return image


def load_calibrated_image(path: Path) -> bytes:
    image = path.read_bytes()
    if len(image) != CALIBRATION_LEN:
        sys.exit(f"{path}: {len(image)} bytes, expected {CALIBRATION_LEN}")
    if int.from_bytes(image[-2:], "little") != VALID_MARKER:
        sys.exit(f"{path}: last value is not the calibration marker 0x{VALID_MARKER:04X}, refusing to use it")
    return image


def differing_values(a: bytes, b: bytes) -> int:
    return sum(a[i:i + 2] != b[i:i + 2] for i in range(0, len(a), 2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("backup_dir", type=Path, nargs="?")
    source.add_argument("--image", type=Path, help="offset table from `hantek6254.py calibrate`")
    parser.add_argument("--write", action="store_true",
                        help="actually write the image to the device EEPROM")
    args = parser.parse_args()

    if args.image:
        image = load_calibrated_image(args.image)
        pre_restore = args.image.with_name(args.image.name + ".before-write.bin")
    else:
        image = load_verified_image(args.backup_dir)
        pre_restore = args.backup_dir / "calibration_1600.before-restore.bin"
    fd = open_device()
    try:
        current = control_read(fd, REQ_EEPROM, CALIBRATION_ADDR, CALIBRATION_LEN)
        diff = differing_values(current, image)
        print(f"device vs image: {diff} of {CALIBRATION_LEN // 2} values differ")
        if diff == 0:
            print("nothing to do")
            return
        if not args.write:
            print("dry run; pass --write to restore")
            return

        if pre_restore.exists():
            sys.exit(f"{pre_restore} already exists; move it away first")
        pre_restore.write_bytes(current)
        print(f"current device contents saved to {pre_restore}")

        control_write(fd, REQ_EEPROM, CALIBRATION_ADDR, image)
        readback = control_read(fd, REQ_EEPROM, CALIBRATION_ADDR, CALIBRATION_LEN)
    finally:
        os.close(fd)

    if readback != image:
        sys.exit(f"VERIFY FAILED: {differing_values(readback, image)} values differ after write")
    print("written and verified")


if __name__ == "__main__":
    main()
