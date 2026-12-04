#!/usr/bin/env python3
"""Hantek 6254BD capture utility."""

import argparse
import datetime
import sys
import time
from pathlib import Path

import calibration
import protocol
from device import Hantek6254
from usbfs import UsbfsTransport

STATUS_POLL_S = 0.003  # the SDK polls every 3 ms in normal capture mode
ROLL_POLL_S = 0.1  # the SDK reads roll data every 100 ms
# After relays and offset DACs change, the input drifts for a few ms; a capture
# armed by configure() records that drift, so it is discarded by re-arming.
FRONTEND_SETTLE_S = 0.2
OFFSET_SETTLE_S = 0.1  # after an offset DAC change, before the capture that measures it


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
        peak_detect=args.peak_detect,
        bandwidth_limit=per_channel(args.bandwidth_limit, lambda v: v == "on", "bandwidth-limit"),
        divider=protocol.divider_for_rate(args.sample_rate) if args.sample_rate else 0,
        pulse_width_ns=round(args.pulse_width * 1e9) if args.pulse_width else 0,
        pulse_condition=protocol.PULSE_CONDITIONS.index(args.pulse_condition),
        pulse_positive=args.pulse_polarity == "positive",
    )
    if args.sample_rate and not 0 < args.sample_rate <= protocol.SAMPLE_CLOCK:
        sys.exit("--sample-rate must be above 0 and at most 125e6")
    if not 0 <= s.pulse_width_ns <= protocol.PULSE_MAX_NS:
        sys.exit(f"--pulse-width must be up to {protocol.PULSE_MAX_NS / 1e9:.1f} s")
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


def write_header(f, title: str, device: Hantek6254, s: protocol.Settings, probe: list, rate: float,
                 timebase: str, extra: tuple = ()) -> None:
    f.write(f"# Hantek 6254BD {title}\n")
    f.write(f"# time: {datetime.datetime.now().astimezone().isoformat(timespec='seconds')}\n")
    f.write(f"# device: fpga 0x{device.fpga:04x}, pcb {device.info.pcb_version}, serial {device.info.serial}\n")
    f.write(f"# offset calibration: {'eeprom' if device.offsets_calibrated else 'UNCALIBRATED (sdk defaults)'}\n")
    f.write("# gain calibration: " + ("full EEPROM table (as vendor Windows software)" if device.full_gain_calibration
                                      else "Android SDK partial decode") + "\n")
    f.write(f"# sample rate: {rate:g} Sa/s per channel\n")
    f.write(f"# timebase: {timebase}\n")
    for line in extra:
        f.write(f"# {line}\n")
    for ch in range(protocol.CHANNELS):
        if s.enabled[ch]:
            f.write(f"# CH{ch + 1}: {protocol.VDIVS[s.vdiv[ch]]}/div at the input, probe x{probe[ch]:g}, "
                    f"{protocol.COUPLINGS[s.coupling[ch]]}, zero code {s.level[ch]}\n")


def write_csv(path: Path, device: Hantek6254, s: protocol.Settings, probe: list, capture, args) -> None:
    trigger_index = s.depth * s.trigger_position // 100
    channels = sorted(capture.channels)
    with path.open("w") as f:
        timebase = f"set by --sample-rate (divider {s.divider})" if s.divider else f"{args.timebase}/div"
        write_header(f, "capture", device, s, probe, capture.sample_rate, timebase, (
            f"sweep: {args.sweep}, triggered: {'yes' if capture.triggered else 'NO'}, "
            f"peak detect: {'on, samples alternate maximum and minimum' if s.peak_detect else 'off'}",
            (f"trigger: CH{args.trigger_source} {args.pulse_polarity} pulse width {args.pulse_condition} "
             f"{args.pulse_width:g} s at {args.trigger_level:g} V " if s.pulse_width_ns else
             f"trigger: CH{args.trigger_source} {args.slope} at {args.trigger_level:g} V ") +
            f"(code {s.trigger_level}), position {s.trigger_position}% (t=0 at sample {trigger_index})"))
        f.write("time_s," + ",".join(f"ch{ch + 1}_v" for ch in channels) + "\n")
        scale = {ch: protocol.volts_per_code(s.vdiv[ch], probe[ch]) for ch in channels}
        for i in range(s.depth):
            t = (i - trigger_index) / capture.sample_rate
            values = ",".join(f"{(capture.channels[ch][i] - s.level[ch]) * scale[ch]:.6g}" for ch in channels)
            f.write(f"{t:.9g},{values}\n")


def cmd_roll(args) -> None:
    args.sweep, args.position, args.trigger_source, args.trigger_level, args.slope = "auto", 50, 1, 0.0, "rising"
    args.depth, args.peak_detect, args.bandwidth_limit = protocol.DEFAULT_DEPTH, False, "off"
    args.sample_rate = 0.0
    args.pulse_width, args.pulse_condition, args.pulse_polarity = 0.0, "gt", "positive"
    s, probe = build_settings(args)
    s.roll = True
    path = Path(args.output)
    if path.exists():
        sys.exit(f"refusing to overwrite {path}")
    channels = [ch for ch in range(protocol.CHANNELS) if s.enabled[ch]]
    scale = {ch: protocol.volts_per_code(s.vdiv[ch], probe[ch]) for ch in channels}
    rate = protocol.sample_rate(s.timebase, protocol.sampling_mode(s.mask, s.timebase))
    with UsbfsTransport() as transport, path.open("w") as f:
        device = Hantek6254(transport, full_gain_calibration=not args.sdk_gain_calibration)
        device.open()
        device.configure(s)
        write_header(f, "roll recording", device, s, probe, rate, f"{args.timebase}/div")
        f.write("time_s," + ",".join(f"ch{ch + 1}_v" for ch in channels) + "\n")
        state = protocol.RollState()
        written = 0
        deadline = time.monotonic() + args.duration
        while time.monotonic() < deadline:
            block = device.roll_read(s, state)
            if block:
                count = len(block[channels[0]])
                for i in range(count):
                    values = ",".join(f"{(block[ch][i] - s.level[ch]) * scale[ch]:.6g}" for ch in channels)
                    f.write(f"{(written + i) / rate:.9g},{values}\n")
                written += count
                f.flush()
            time.sleep(ROLL_POLL_S)
    print(f"{path}: {written} samples at {rate:g} Sa/s")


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


def cmd_calibrate(args) -> None:
    channels = [int(c) - 1 for c in args.channels.split(",")]
    if any(ch not in range(protocol.CHANNELS) for ch in channels):
        sys.exit(f"--channels: expected 1..{protocol.CHANNELS}, got {args.channels}")
    output = Path(args.output)
    if output.exists():
        sys.exit(f"refusing to overwrite {output}")
    base = calibration.decode_image(Path(args.base).read_bytes()) if args.base else None
    results = {}
    with UsbfsTransport() as transport:
        device = Hantek6254(transport)
        device.open()
        if base is None:
            base = device.stored_offsets
        # The gain correction pivots on the zero level, so it would shift the codes
        # the search measures; the offset table describes the uncorrected front end.
        device.cal_gains = [protocol.CAL_GAIN_UNITY] * len(device.cal_gains)
        for ch in channels:
            for vdiv in calibration.VDIV_ROWS:
                for timebase in calibration.TIMEBASE_STEPS:
                    s = protocol.Settings(enabled=[c == ch for c in range(protocol.CHANNELS)],
                                          vdiv=[vdiv] * protocol.CHANNELS, timebase=timebase)
                    device.configure(s)
                    time.sleep(FRONTEND_SETTLE_S)

                    def measure(dac: int) -> int:
                        device.set_offset_dac(ch, dac)
                        time.sleep(OFFSET_SETTLE_S)
                        device.rearm(s)
                        codes = device.read_capture(s, wait_ready(device, args.timeout)).channels[ch]
                        return sum(codes) / len(codes)

                    point = calibration.calibrate_point(measure)
                    results[(ch, vdiv, timebase)] = point
                    i = calibration.table_index(ch, vdiv, timebase)
                    old = (base[i] - calibration.STORE_BIAS, base[i + 1] - calibration.STORE_BIAS)
                    print(f"CH{ch + 1} {protocol.VDIVS[vdiv]:>5}/div {protocol.TIMEBASES[timebase]:>5}/div: "
                          f"code 0 -> {point[0]:5d} (was {old[0]:5d}, {point[0] - old[0]:+d}), "
                          f"code 255 -> {point[1]:5d} (was {old[1]:5d}, {point[1] - old[1]:+d})", flush=True)
    output.write_bytes(calibration.encode_image(calibration.store(base, results)))
    print(f"{output}: offset table with {len(results) * 2} new values; the EEPROM is unchanged")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    sub.add_parser("info", help="print device versions").set_defaults(func=cmd_info)

    roll = sub.add_parser("roll", help="record continuously in roll mode to CSV")
    roll.set_defaults(func=cmd_roll)
    roll.add_argument("-o", "--output", required=True, help="CSV file")
    roll.add_argument("--duration", type=float, required=True, help="seconds to record")
    roll.add_argument("--channels", default="1", help="enabled channels, e.g. 1 or 1,2")
    roll.add_argument("--vdiv", default="1V", help="V/div at the scope input, one or per channel")
    roll.add_argument("--probe", default="1", help="probe attenuation, one or per channel")
    roll.add_argument("--coupling", default="DC", help="DC, AC or GND; one or per channel")
    roll.add_argument("--zero", default="128", help="screen code (0..255) of 0 V; one or per channel")
    roll.add_argument("--timebase", default="500ms", choices=protocol.TIMEBASES[protocol.FIRST_ROLL_TIMEBASE:],
                      metavar="TB", help="time/div, 500ms .. 1000s")
    roll.add_argument("--sdk-gain-calibration", action="store_true",
                      help="decode the EEPROM gain table like the Android SDK")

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
    cap.add_argument("--pulse-width", type=float, default=0.0,
                     help="seconds; triggers on pulse width instead of an edge (8 ns resolution)")
    cap.add_argument("--pulse-condition", default="gt", choices=protocol.PULSE_CONDITIONS,
                     help="eq (within 5%%), ne, gt or lt the width")
    cap.add_argument("--pulse-polarity", default="positive", choices=["positive", "negative"])
    cap.add_argument("--sample-rate", type=float, default=0.0,
                     help="samples per second per channel, up to 125e6, instead of --timebase; "
                          "the nearest rate of 125 MHz / divider is used")
    cap.add_argument("--bandwidth-limit", default="off",
                     help="on or off, one or per channel: the front end's bandwidth limit")
    cap.add_argument("--peak-detect", action="store_true",
                     help="let the FPGA keep the extremes between samples (vendor Windows option)")
    cap.add_argument("--count", type=int, default=1, help="number of captures in normal/auto sweep")
    cap.add_argument("--timeout", type=float, default=10.0, help="seconds to wait for each capture")
    cap.add_argument("--sdk-gain-calibration", action="store_true",
                     help="decode the EEPROM gain table like the Android SDK, which drops most of it")
    cal = sub.add_parser("calibrate", help="zero-offset self-calibration into a table file (inputs at 0 V)")
    cal.set_defaults(func=cmd_calibrate)
    cal.add_argument("-o", "--output", required=True, help="table image to write (1154 bytes, EEPROM 0x1600)")
    cal.add_argument("--channels", default="1,2,3,4", help="channels to calibrate, e.g. 1,2")
    cal.add_argument("--base", help="table image to start from, e.g. the output of an earlier run; "
                                    "default: the table in the EEPROM")
    cal.add_argument("--timeout", type=float, default=5.0, help="seconds to wait for each capture")
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
