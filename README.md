# hantek6254-linux

Linux support for the Hantek 6254BD USB oscilloscope (USB `04b5:6cde`,
"DSO Device"): a command-line capture utility that writes waveforms to CSV,
plus a backup and restore kit for the device's EEPROM.

Hantek ships software for Windows and Android only; sigrok lists the
6254BD as "planned". The protocol here is ported from Hantek's own Android
SDK and is checked byte for byte against that SDK's USB traffic, then
verified on hardware.

Status: captures work on all four channels in every ADC mode (1 channel up
to 1 GSa/s, 2 channels up to 500 MSa/s, 3-4 channels up to 250 MSa/s) with
edge triggering, pre-trigger position and auto/normal/single sweep. Tested
on one unit (FPGA version 0xD001, PCB V1.06). The signal generator of the
"D" model is not supported.

## Requirements

- Linux, Python 3 (tested with 3.14). Standard library only; no `pyusb`/`libusb`.
- Write access to the device node `/dev/bus/usb/BBB/DDD`. Either run with
  `sudo` or install the udev rule:
  ```
  sudo cp 99-hantek6254.rules /etc/udev/rules.d/
  sudo udevadm control --reload && sudo udevadm trigger
  ```
  The rule grants access to members of the `plugdev` group; edit it if your
  distribution uses another group.

## Usage

```
cd hantek6254
python3 hantek6254.py info
python3 hantek6254.py capture -o run.csv \
    --channels 1,2 --vdiv 50mV --probe 10 --zero 64 \
    --timebase 200us --trigger-source 1 --trigger-level 1.0 \
    --position 10 --sweep normal
```

- `--vdiv` is volts per division at the scope input; `--probe` is the probe
  attenuation. Values in the CSV are volts at the probe tip.
- `--zero` is the screen position (ADC code 0..255) of 0 V for each channel.
  Signals beyond the screen clip, exactly as on the scope display.
- `--trigger-level` is in volts at the probe tip of the trigger channel.
- `--position` is the share of the record before the trigger, in percent.
- `--sweep auto` captures even without a trigger and marks the file
  `triggered: NO`; `normal` waits (up to `--timeout`); `single` takes one
  capture. `--count N` writes a numbered series.
- Per-channel options accept one value for all channels or four values,
  e.g. `--vdiv 50mV,1V,1V,1V`.

Each capture is 4096 samples per channel by default; `--depth` takes up to
65024 samples with one channel, 32256 with two and 15872 with three or
four (multiples of 512). The CSV header records the
device, calibration mode, sample rate, trigger state and every channel
setting; columns are `time_s` (0 at the trigger) and `chN_v`.

Timebases from 2 ns/div to 500 ns/div (1 us/div with 3-4 channels) all use
the maximum sample rate of the ADC mode. The vendor software interpolates
those for display; this tool writes the real samples and the real rate.

Run the tests (no hardware needed):

```
cd hantek6254 && python3 -m unittest discover -s tests
```

## Pulse-width trigger

`--pulse-width SECONDS --pulse-condition {gt,lt,eq,ne}` triggers on a pulse
longer than, shorter than, equal to (within 5 %) or different from the
width, instead of on an edge; `--pulse-polarity negative` measures the low
pulses. The width has 8 ns resolution. The trigger point (t = 0) is the
end of the qualifying pulse.

```
python3 hantek6254.py capture -o long.csv --channels 1 --vdiv 200mV --probe 10 \
    --zero 32 --trigger-level 1.6 --timebase 50ms --sweep normal \
    --pulse-width 0.05 --pulse-condition gt
```

## Peak detect

`--peak-detect` makes the FPGA keep the extremes between samples, so pulses
shorter than the sample interval stay visible on slow timebases. The
record then alternates the maximum and the minimum of each interval; which
of the two comes first differs between captures, so read the record in
pairs, with one sample of timing uncertainty.

## Roll mode

For slow signals (500 ms/div to 1000 s/div) `roll` records continuously
for a given time, without trigger:

```
python3 hantek6254.py roll -o slow.csv --duration 600 \
    --channels 1 --vdiv 200mV --probe 10 --zero 32 --timebase 500ms
```

The sample rate is 250 samples per division (500 Sa/s at 500 ms/div); the
file grows while recording.

## Calibration

The device stores per-channel offset and gain tables in its EEPROM. The
tool applies the full gain table, as Hantek's Windows software does.
Hantek's Android SDK decodes that table with a bug and drops most of it;
`--sdk-gain-calibration` reproduces that behaviour for comparison.

If the zero level is off on all ranges, run the self-calibration of
Hantek's Windows software with the inputs disconnected; it rewrites the
offset table in the EEPROM, and this tool picks the new table up. Back the
EEPROM up first (see `backup/`).

## Repository layout

| Path | Content |
|---|---|
| `hantek6254/` | capture utility: `usbfs.py` (USB transport), `protocol.py` (command encoding), `device.py` (command sequences), `hantek6254.py` (CLI) |
| `hantek6254/tests/` | tests that replay recorded SDK traffic; `vectors/` holds 209 recorded scenarios |
| `backup/` | EEPROM dumps of one unit and tools to dump and restore calibration; see `backup/README.md` |
| `harness/` | JVM harness that runs Hantek's Android SDK against a fake device to record the test vectors; see `harness/README.md` |
| `firmware/` | the FX2 firmware extracted from the EEPROM, and what each on-board firmware is; see `firmware/README.md` |
| `driver-tests/` | tests of the libsigrok driver's command encoding against the SDK vectors; see `driver-tests/README.md` |
| `tools/` | analysis tools: FX2 firmware extraction, usbmon trace decoding, Ghidra scripts; see `tools/README.md` |
| `docs/reverse-engineering.md` | where each part of the protocol comes from and how it was checked |
| `docs/protocol.md` | USB protocol as implemented, with known vendor quirks |
| `docs/design.md` | goals, decisions and verification of the capture utility |

## Safety

The capture utility never writes the EEPROM or the FPGA flash and sends no
command outside the sequences recorded from the vendor SDK. Only
`backup/tools/restore_calibration.py --write` writes the EEPROM, and only
the calibration block, with a read-back check.

## License

GPL-3.0-or-later, see `LICENSE`. The images in `backup/raw/` and
`firmware/` contain Hantek's FX2 firmware and FPGA bitstream and are not
covered by this license.
