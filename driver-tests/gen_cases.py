#!/usr/bin/env python3
"""Convert the SDK vectors into a plain text case file for the C driver test.

Lines:
  O <577 x uint16>      offset table as the driver uses it (sanitized)
  G <289 x uint16>      gain table, decoded like the Android SDK (the vectors' mode)
  V <name> <mask> <vdiv x4> <coupling x4> <level x4> <timebase> <auto> <slope>
    <source> <trigger level> <position> <depth> <fpga> <pcb>
  C <hex>               expected configure command, in order
  P <pointer> <addr>    capture pointer reply value and expected read start address
  S <pointer> <addr> <last> <total>  roll read: pointer, read address (-1: no
                        read), SDK read position after it, samples read so far
  (the V line ends with the roll flag, the divider and the bandwidth-limit mask)
Besides the SDK vectors, a few cases with a sample clock divider and the
bandwidth limit take their expected commands from the Python tool, which
was verified on hardware for these features (the SDK has neither).
  R <raw> <code>        raw ADC byte and expected screen code (once, all 256)
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "hantek6254"))
sys.path.insert(0, str(ROOT / "hantek6254" / "tests"))

import protocol  # noqa: E402
from device import Hantek6254  # noqa: E402
from replay import ReplayTransport, load_vector, transfers  # noqa: E402
from test_configure import settings_from_args, vector_names  # noqa: E402


def roll_lines(vector):
    from test_roll import roll_reads
    lines = []
    for traffic, sdk in roll_reads(vector):
        reply = next(bytes.fromhex(r["data"]) for r in traffic
                     if r["op"] == "bulk_in" and r["after_cmd"] == 0x0D)
        address = next((bytes.fromhex(r["data"]) for r in traffic
                        if r["op"] == "bulk_out" and r["after_cmd"] == 0x0E), None)
        addr = address[2] | address[3] << 8 if address else -1
        lines.append(f"S {protocol.parse_pointer(reply)} {addr} {sdk['last']} {sdk['count']}")
    return lines


class RecordingTransport:
    """Accepts every transfer and keeps the bulk OUT payloads."""

    def __init__(self):
        self.bulk = []

    def control_out(self, request, value, data):
        pass

    def control_in(self, request, value, length):
        return bytes([1]) + bytes(length - 1)

    def bulk_out(self, data):
        self.bulk.append(data)

    def bulk_in(self, max_length):
        return bytes(max_length)


def python_cases(opened):
    lines = []
    combos = [(mask, divider, bw) for mask in (0b0001, 0b1000, 0b0011, 0b1111)
              for divider in (1, 2, 3, 42, 125, 62500) for bw in (0, 0b0101)]
    for mask, divider, bw in combos:
        s = protocol.Settings(enabled=[bool(mask >> c & 1) for c in range(4)], divider=divider,
                              bandwidth_limit=[bool(bw >> c & 1) for c in range(4)])
        transport = RecordingTransport()
        device = Hantek6254(transport, pause=lambda ms: None, full_gain_calibration=False)
        device.fpga, device.pcb = opened.fpga, opened.pcb
        device.cal_offsets, device.cal_gains = opened.cal_offsets, opened.cal_gains
        device.configure(s)
        lines.append(" ".join(str(x) for x in [
            "V", f"py_mask{mask}_d{divider}_bw{bw}", s.mask, *s.vdiv, *s.coupling, *s.level, s.timebase,
            int(s.auto_sweep), s.slope, s.trigger_source, s.trigger_level, s.trigger_position, s.depth,
            opened.fpga, opened.pcb, 0, divider, bw]))
        lines += ["C " + c.hex() for c in transport.bulk]
    return lines


def main():
    out = []
    first = True
    for name in vector_names():
        vector = load_vector(name)
        roll = vector["args"].get("roll") == "1"
        device = Hantek6254(ReplayTransport(transfers(vector, "open")), pause=lambda ms: None,
                            full_gain_calibration=False)
        device.open()
        if first:
            out.append("O " + " ".join(str(v) for v in device.cal_offsets))
            out.append("G " + " ".join(str(v) for v in device.cal_gains))
            out += [f"R {raw} {protocol.code_from_raw(raw)}" for raw in range(256)]
            first = False
        s = settings_from_args(vector["args"])
        out.append(" ".join(str(x) for x in [
            "V", name, s.mask, *s.vdiv, *s.coupling, *s.level, s.timebase, int(s.auto_sweep), s.slope,
            s.trigger_source, s.trigger_level, s.trigger_position, s.depth, device.fpga, device.pcb,
            int(roll), 0, 0]))
        for r in transfers(vector, "configure"):
            if r["op"] == "bulk_out":
                out.append("C " + r["data"])
        if roll:
            out += roll_lines(vector)
            continue
        capture = transfers(vector, "capture")
        pointer_reply = next((bytes.fromhex(r["data"]) for r in capture
                              if r["op"] == "bulk_in" and r["after_cmd"] == 0x0D), None)
        read_address = next((bytes.fromhex(r["data"]) for r in capture
                             if r["op"] == "bulk_out" and r["after_cmd"] == 0x0E), None)
        if pointer_reply is not None and read_address is not None:
            pointer = protocol.parse_pointer(pointer_reply)
            out.append(f"P {pointer} {read_address[2] | read_address[3] << 8}")
    out += python_cases(device)
    sys.stdout.write("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
