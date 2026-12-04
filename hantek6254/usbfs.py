"""USB transfers to the Hantek 6254BD through the Linux usbfs ioctl interface."""

import ctypes
import fcntl
import os
from pathlib import Path

VENDOR_ID = 0x04B5
PRODUCT_ID = 0x6CDE
INTERFACE = 0
EP_BULK_OUT = 0x02
EP_BULK_IN = 0x86

VENDOR_IN = 0xC0  # direction IN | type vendor | recipient device
VENDOR_OUT = 0x40  # direction OUT | type vendor | recipient device


class _CtrlTransfer(ctypes.Structure):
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


class _BulkTransfer(ctypes.Structure):
    """struct usbdevfs_bulktransfer from linux/usbdevice_fs.h."""

    _fields_ = [
        ("ep", ctypes.c_uint),
        ("len", ctypes.c_uint),
        ("timeout", ctypes.c_uint),
        ("data", ctypes.c_void_p),
    ]


def _ioc(direction: int, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ord("U") << 8) | nr


_IOC_READ_WRITE = 3
_IOC_READ = 2
USBDEVFS_CONTROL = _ioc(_IOC_READ_WRITE, 0, ctypes.sizeof(_CtrlTransfer))
USBDEVFS_BULK = _ioc(_IOC_READ_WRITE, 2, ctypes.sizeof(_BulkTransfer))
USBDEVFS_CLAIMINTERFACE = _ioc(_IOC_READ, 15, ctypes.sizeof(ctypes.c_uint))
USBDEVFS_RELEASEINTERFACE = _ioc(_IOC_READ, 16, ctypes.sizeof(ctypes.c_uint))


class DeviceNotFound(RuntimeError):
    pass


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
        raise DeviceNotFound(f"expected exactly one {VENDOR_ID:04x}:{PRODUCT_ID:04x} device, found {len(matches)}")
    return matches[0]


class UsbfsTransport:
    """Owns the device node and the claimed interface; use as a context manager."""

    def __init__(self, timeout_ms: int = 5000):
        self.timeout_ms = timeout_ms
        self._fd = None

    def __enter__(self):
        # usbfs requires write access to the node even for IN transfers.
        self._fd = os.open(find_device_node(), os.O_RDWR)
        try:
            fcntl.ioctl(self._fd, USBDEVFS_CLAIMINTERFACE, ctypes.c_uint(INTERFACE))
        except OSError:
            os.close(self._fd)
            raise
        return self

    def __exit__(self, *exc):
        try:
            fcntl.ioctl(self._fd, USBDEVFS_RELEASEINTERFACE, ctypes.c_uint(INTERFACE))
        finally:
            os.close(self._fd)

    def _control(self, request_type: int, request: int, value: int, buf) -> int:
        xfer = _CtrlTransfer(request_type, request, value, 0, len(buf), self.timeout_ms,
                             ctypes.cast(buf, ctypes.c_void_p))
        return fcntl.ioctl(self._fd, USBDEVFS_CONTROL, xfer, True)

    def control_in(self, request: int, value: int, length: int) -> bytes:
        """Returns what the device sent, which may be shorter than length."""
        buf = ctypes.create_string_buffer(length)
        done = self._control(VENDOR_IN, request, value, buf)
        return buf.raw[:done]

    def control_out(self, request: int, value: int, data: bytes) -> None:
        buf = ctypes.create_string_buffer(data, len(data))
        done = self._control(VENDOR_OUT, request, value, buf)
        if done != len(data):
            raise OSError(f"control OUT 0x{request:02x}: sent {done} bytes, expected {len(data)}")

    def _bulk(self, endpoint: int, buf) -> int:
        xfer = _BulkTransfer(endpoint, len(buf), self.timeout_ms, ctypes.cast(buf, ctypes.c_void_p))
        return fcntl.ioctl(self._fd, USBDEVFS_BULK, xfer, True)

    def bulk_out(self, data: bytes) -> None:
        buf = ctypes.create_string_buffer(data, len(data))
        done = self._bulk(EP_BULK_OUT, buf)
        if done != len(data):
            raise OSError(f"bulk OUT: sent {done} bytes, expected {len(data)}")

    def bulk_in(self, max_length: int) -> bytes:
        """Returns what the device sent, which may be shorter than max_length."""
        buf = ctypes.create_string_buffer(max_length)
        done = self._bulk(EP_BULK_IN, buf)
        return buf.raw[:done]
