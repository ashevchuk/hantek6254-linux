#!/usr/bin/env python3
"""Hantek 6254BD capture utility."""

import argparse
import datetime
import sys
import time
from pathlib import Path

import protocol
from device import Hantek6254
from usbfs import UsbfsTransport

STATUS_POLL_S = 0.003  # the SDK polls every 3 ms in normal capture mode
# After relays and offset DACs change, the input drifts for a few ms; a capture
# armed by configure() records that drift, so it is discarded by re-arming.
FRONTEND_SETTLE_S = 0.2


def cmd_info(_args) -> None:
    with UsbfsTransport() as transport:
        info = Hantek6254(transport).read_info()
    print(f"FPGA version: 0x{info.fpga_version:04x}")
    print(f"PCB version:  {info.pcb_version}")
    print(f"Serial:       {info.serial}")
    print(f"Driver date:  {info.driver_date}")


def per_channel(text: str, convert, name: str) -> list:
    values = [convert(v) for v in text.split(",")]
    if len(values) == 1:
        return values * protocol.CHANNELS
    if len(values) != protocol.CHANNELS:
        raise argparse.ArgumentTypeError(f"--{name}: give one value or {protocol.CHANNELS}")
    return values


def build_settings(args) -> tuple:
    enabled = [False] * protocol.CHANNELS
    for ch in args.channels.split(","):
        enabled[int(ch) - 1] = True
    vdiv = per_channel(args.vdiv, protocol.VDIVS.index, "vdiv")
    probe = per_channel(args.probe, float, "probe")
    source = args.trigger_source - 1
    zero = per_channel(args.zero, int, "zero")
    trigger_code = round(zero[source] + args.trigger_level / protocol.volts_per_code(vdiv[source], probe[source]))
    if not 0 <= trigger_code <= protocol.CODE_MAX:
        sys.exit(f"trigger level {args.trigger_level} V is outside the screen of channel {args.trigger_source}")
    s = protocol.Settings(
        enabled=enabled,
        vdiv=vdiv,
        coupling=per_channel(args.coupling, protocol.COUPLINGS.index, "coupling"),
        level=zero,
        timebase=protocol.TIMEBASES.index(args.timebase),
        auto_sweep=args.sweep == "auto",
        slope=protocol.SLOPES.index(args.slope),
        trigger_source=source,
        trigger_level=trigger_code,
        trigger_position=args.position,
        depth=args.depth,
    )
    try:
        protocol.check_depth(s)
    except ValueError as e:
        sys.exit(str(e))
    return s, probe


def wait_ready(device: Hantek6254, timeout: float) -> int:
    deadline = time.monotonic() + timeout
    while True:
        status = device.read_status()
        if status & protocol.STATUS_READY:
            return status
        if time.monotonic() > deadline:
            raise TimeoutError(f"no capture within {timeout} s (status 0x{status:04x})")
        time.sleep(STATUS_POLL_S)


def write_csv(path: Path, device: Hantek6254, s: protocol.Settings, probe: list, capture, args) -> None:
    trigger_index = s.depth * s.trigger_position // 100
    channels = sorted(capture.channels)
    with path.open("w") as f:
        f.write("# Hantek 6254BD capture\n")
        f.write(f"# time: {datetime.datetime.now().astimezone().isoformat(timespec='seconds')}\n")
        f.write(f"# device: fpga 0x{device.fpga:04x}, pcb {device.info.pcb_version}, serial {device.info.serial}\n")
        f.write(f"# offset calibration: {'eeprom' if device.offsets_calibrated else 'UNCALIBRATED (sdk defaults)'}\n")
        f.write("# gain calibration: " + ("full EEPROM table (as vendor Windows software)" if device.full_gain_calibration
                                          else "Android SDK partial decode") + "\n")
        f.write(f"# sample rate: {capture.sample_rate:g} Sa/s per channel\n")
        f.write(f"# timebase: {args.timebase}/div\n")
        f.write(f"# sweep: {args.sweep}, triggered: {'yes' if capture.triggered else 'NO'}\n")
        f.write(f"# trigger: CH{args.trigger_source} {args.slope} at {args.trigger_level:g} V "
                f"(code {s.trigger_level}), position {s.trigger_position}% (t=0 at sample {trigger_index})\n")
        for ch in channels:
            f.write(f"# CH{ch + 1}: {protocol.VDIVS[s.vdiv[ch]]}/div at the input, probe x{probe[ch]:g}, "
                    f"{protocol.COUPLINGS[s.coupling[ch]]}, zero code {s.level[ch]}\n")
        f.write("time_s," + ",".join(f"ch{ch + 1}_v" for ch in channels) + "\n")
        scale = {ch: protocol.volts_per_code(s.vdiv[ch], probe[ch]) for ch in channels}
        for i in range(s.depth):
            t = (i - trigger_index) / capture.sample_rate
            values = ",".join(f"{(capture.channels[ch][i] - s.level[ch]) * scale[ch]:.6g}" for ch in channels)
            f.write(f"{t:.9g},{values}\n")


def output_paths(base: Path, count: int) -> list:
    if count == 1:
        return [base]
    return [base.with_name(f"{base.stem}_{i:04d}{base.suffix}") for i in range(count)]


def cmd_capture(args) -> None:
    s, probe = build_settings(args)
    count = 1 if args.sweep == "single" else args.count
    paths = output_paths(Path(args.output), count)
    existing = [p for p in paths if p.exists()]
    if existing:
        sys.exit(f"refusing to overwrite {existing[0]}")
    with UsbfsTransport() as transport:
        device = Hantek6254(transport, full_gain_calibration=not args.sdk_gain_calibration)
        device.open()
        device.configure(s)
        time.sleep(FRONTEND_SETTLE_S)
        for path in paths:
            device.rearm(s)  # also: the device holds a finished capture until started again
            status = wait_ready(device, args.timeout)
            capture = device.read_capture(s, status)
            write_csv(path, device, s, probe, capture, args)
            print(f"{path}: {s.depth} samples at {capture.sample_rate:g} Sa/s, "
                  f"triggered: {'yes' if capture.triggered else 'no'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    sub.add_parser("info", help="print device versions").set_defaults(func=cmd_info)

    cap = sub.add_parser("capture", help="capture to CSV")
    cap.set_defaults(func=cmd_capture)
    cap.add_argument("-o", "--output", required=True, help="CSV file; with --count N, numbered files")
    cap.add_argument("--channels", default="1", help="enabled channels, e.g. 1 or 1,2")
    cap.add_argument("--vdiv", default="1V", help=f"V/div at the scope input, one or per channel: {', '.join(protocol.VDIVS)}")
    cap.add_argument("--probe", default="1", help="probe attenuation, one or per channel (e.g. 10)")
    cap.add_argument("--coupling", default="DC", help="DC, AC or GND; one or per channel")
    cap.add_argument("--zero", default="128", help="screen code (0..255) of 0 V; one or per channel")
    cap.add_argument("--timebase", default="1ms", choices=protocol.TIMEBASES[:25], metavar="TB",
                     help="time/div, 2ns .. 200ms")
    cap.add_argument("--sweep", default="auto", choices=["auto", "normal", "single"])
    cap.add_argument("--trigger-source", type=int, default=1, choices=range(1, 5))
    cap.add_argument("--trigger-level", type=float, default=0.0, help="volts at the probe tip")
    cap.add_argument("--slope", default="rising", choices=protocol.SLOPES)
    cap.add_argument("--position", type=int, default=50, help="percent of the record before the trigger")
    cap.add_argument("--depth", type=int, default=protocol.DEFAULT_DEPTH,
                     help="samples per channel, multiple of 512: up to 65024 with 1 channel, "
                          "32256 with 2, 15872 with 3 or 4")
    cap.add_argument("--count", type=int, default=1, help="number of captures in normal/auto sweep")
    cap.add_argument("--timeout", type=float, default=10.0, help="seconds to wait for each capture")
    cap.add_argument("--sdk-gain-calibration", action="store_true",
                     help="decode the EEPROM gain table like the Android SDK, which drops most of it")
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
