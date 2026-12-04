#!/usr/bin/env python3
"""Turn a usbmon capture of the scope into a transfer log.

Reads a pcap/pcapng recorded with dumpcap on a usbmon interface, keeps the
transfers of one USB device address and prints one line per completed
transfer: control requests with their value and data, bulk OUT payloads and
the start of bulk IN data. Needs tshark (Wireshark).
"""

import argparse
import subprocess
import sys

FIELDS = ["frame.time_relative", "usb.endpoint_address", "usb.transfer_type", "usb.urb_type",
          "usb.bmRequestType", "usb.setup.bRequest", "usb.setup.wValue", "usb.setup.wLength",
          "usb.urb_len", "usb.urb_status", "usb.capdata", "usb.data_fragment"]
TRANSFER_CONTROL, TRANSFER_BULK = 2, 3


def read_urbs(capture: str, address: int) -> list:
    cmd = ["tshark", "-r", capture, "-Y", f"usb.device_address=={address}", "-T", "fields",
           "-E", "separator=|"] + [x for f in FIELDS for x in ("-e", f)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.exit(f"tshark failed: {proc.stderr.strip()}")
    return [dict(zip(FIELDS, line.split("|"))) for line in proc.stdout.splitlines()]


def transfers(urbs: list):
    pending = {}
    for u in urbs:
        key = (u["usb.endpoint_address"], u["usb.transfer_type"])
        if u["usb.urb_type"] == "'S'":
            pending[key] = u
        elif key in pending:
            yield pending.pop(key), u


def describe(submit: dict, done: dict) -> str:
    ttype = int(submit["usb.transfer_type"], 16)
    out_data = submit["usb.capdata"] or submit["usb.data_fragment"]
    in_data = done["usb.capdata"] or done["usb.data_fragment"]
    status = done["usb.urb_status"]
    note = "" if status in ("0", "") else f" status={status}"
    if ttype == TRANSFER_CONTROL and submit["usb.bmRequestType"]:
        req = int(submit["usb.setup.bRequest"])
        if int(submit["usb.bmRequestType"], 16) & 0x80:
            return f"CTRL IN  req=0x{req:02x} val={submit['usb.setup.wValue']} len={submit['usb.setup.wLength']} -> {in_data}{note}"
        return f"CTRL OUT req=0x{req:02x} val={submit['usb.setup.wValue']} data={out_data}{note}"
    if ttype == TRANSFER_BULK:
        if int(submit["usb.endpoint_address"], 16) & 0x80:
            return f"BULK IN  got={done['usb.urb_len']} {in_data[:64]}{note}"
        return f"BULK OUT {out_data}{note}"
    return ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("capture")
    parser.add_argument("--address", type=int, required=True, help="USB device address of the scope (lsusb 'Device')")
    args = parser.parse_args()
    for submit, done in transfers(read_urbs(args.capture, args.address)):
        line = describe(submit, done)
        if line:
            print(f"{float(submit['frame.time_relative']):10.4f} {line}")


if __name__ == "__main__":
    main()
