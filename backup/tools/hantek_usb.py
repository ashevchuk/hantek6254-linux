"""Vendor control transfers to the Hantek 6254BD via the Linux usbfs ioctl.

Request codes and EEPROM addresses come from Hantek's Android SDK (ht6000api).
"""

import ctypes
import fcntl
import os
import sys
from pathlib import Path

VENDOR_ID = 0x04B5
PRODUCT_ID = 0x6CDE

VENDOR_IN = 0xC0  # direction IN | type vendor | recipient device
VENDOR_OUT = 0x40  # direction OUT | type vendor | recipient device
REQ_EEPROM = 0xA2
REQ_ID_READ = 0xE3
TIMEOUT_MS = 10000

CALIBRATION_ADDR = 0x1600
CALIBRATION_LEN = 1154  # 577 little-endian uint16 values


class CtrlTransfer(ctypes.Structure):
    """struct usbdevfs_ctrltransfer from linux/usbdevice_fs.h."""

    _fields_ = [
        ("bRequestType", ctypes.c_uint8),
        ("bRequest", ctypes.c_uint8),
        ("wValue", ctypes.c_uint16),
        ("wIndex", ctypes.c_uint16),
        ("wLength", ctypes.c_uint16),
        ("timeout", ctypes.c_uint32),
        ("data", ctypes.c_void_p),
    ]


def _iowr(type_char: str, nr: int, size: int) -> int:
    return (3 << 30) | (size << 16) | (ord(type_char) << 8) | nr


USBDEVFS_CONTROL = _iowr("U", 0, ctypes.sizeof(CtrlTransfer))


def find_device_node() -> Path:
    matches = []
    for dev in Path("/sys/bus/usb/devices").iterdir():
        try:
            vid = int((dev / "idVendor").read_text(), 16)
            pid = int((dev / "idProduct").read_text(), 16)
        except FileNotFoundError:
            continue  # interface entries have no idVendor
        if (vid, pid) == (VENDOR_ID, PRODUCT_ID):
            bus = int((dev / "busnum").read_text())
            num = int((dev / "devnum").read_text())
            matches.append(Path(f"/dev/bus/usb/{bus:03d}/{num:03d}"))
    if len(matches) != 1:
        sys.exit(f"expected exactly one {VENDOR_ID:04x}:{PRODUCT_ID:04x} device, found {len(matches)}")
    return matches[0]


def open_device() -> int:
    # usbfs requires write access to the node even for IN transfers.
    return os.open(find_device_node(), os.O_RDWR)


def _transfer(fd: int, request_type: int, request: int, value: int, buf) -> int:
    length = len(buf)
    xfer = CtrlTransfer(request_type, request, value, 0, length, TIMEOUT_MS,
                        ctypes.cast(buf, ctypes.c_void_p))
    done = fcntl.ioctl(fd, USBDEVFS_CONTROL, xfer, True)
    if done != length:
        raise OSError(f"request 0x{request:02x} @0x{value:04x}: transferred {done} bytes, expected {length}")
    return done


def control_read(fd: int, request: int, value: int, length: int) -> bytes:
    buf = ctypes.create_string_buffer(length)
    _transfer(fd, VENDOR_IN, request, value, buf)
    return buf.raw


def control_write(fd: int, request: int, value: int, data: bytes) -> None:
    buf = ctypes.create_string_buffer(data, len(data))
    _transfer(fd, VENDOR_OUT, request, value, buf)
