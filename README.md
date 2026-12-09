# hantek6254-linux

Linux support for the Hantek 6254BD USB oscilloscope (USB `04b5:6cde`,
"DSO Device"): a command-line capture utility that writes waveforms to CSV,
a libsigrok driver (`hantek-6xx4`, for sigrok-cli and PulseView; PulseView
with the driver is available as an AppImage), and a backup and restore kit
for the device's EEPROM and flash.

Hantek ships software for Windows and Android only; sigrok lists the
6254BD as "planned". The protocol here is ported from Hantek's own Android
SDK and is checked byte for byte against that SDK's USB traffic, then
verified on hardware.

Status: captures work on all four channels in every ADC mode (1 channel up
to 1 GSa/s, 2 channels up to 500 MSa/s, 3-4 channels up to 250 MSa/s) with
edge and pulse-width triggering, pre-trigger position, auto/normal/single
sweep, records up to 65024 samples per channel, roll mode and peak detect.
Tested on one unit (FPGA version 0xD001, PCB V1.06). The signal generator
of the "D" model works with standard shapes, arbitrary waveforms, sweep,
burst and AM; FM does not work on the tested unit (see "Signal generator").

**Set the input range of every enabled channel to suit its signal.** A
channel driven far beyond its range is reported to corrupt the data of the
other channels, an effect of the analog front end; see "Input ranges"
below.

## Requirements

- Linux, Python 3 (tested with 3.14). Standard library only; no `pyusb`/`libusb`.
- Write access to the device node `/dev/bus/usb/BBB/DDD`. Either run with
  `sudo` or install the udev rule:
  ```
  sudo cp 70-hantek6254.rules /etc/udev/rules.d/
  sudo udevadm control --reload && sudo udevadm trigger
  ```
  The rule tags the scope `uaccess`, so systemd gives the user of the
  active local session access; its number must stay below 73, where that
  tag is turned into permissions.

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

## Sample rate and bandwidth

- `--sample-rate HZ` sets the sample rate directly instead of
  `--timebase`, up to 125 MSa/s: the scope divides 125 MHz, and the
  nearest available rate is used and written to the CSV header (for
  example 3 MSa/s gives 2.976 MSa/s). The 250 MSa/s - 1 GSa/s rates come
  only through the fast timebases.
- `--bandwidth-limit on` (one value or per channel) switches in the front
  end's bandwidth limit, about 30-35 MHz on the tested unit; it slows
  edges and removes ringing and high-frequency pickup.

In the interleaved modes (250 MSa/s and faster) the trigger edge lands up
to 9 samples before t = 0; see `docs/protocol.md`.

## Input ranges

Choose `--vdiv` (and `--probe`) per channel so that each signal stays on
screen. Overdriving one channel far beyond its range is reported to corrupt
the samples of the other channels; the cause is in the analog front end,
not in the protocol, so no software setting avoids it.

This project's own check did not reproduce it at moderate overdrive: with
0.2 V at the input of CH4 at 5 mV/div and 2 mV/div (about 40 and 100 times
its range, clipped at the screen edge), the levels and edges of a signal on
CH1 stayed unchanged. Larger input voltages were not tested.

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

## Signal generator

`dds` drives the generator output (BNC "DDS" on the "D" model). The
setting stays on after the command returns; `dds off` switches it off.

```
python3 hantek6254.py dds wave --shape sine --frequency 1000 --amplitude 1 --offset 0
python3 hantek6254.py dds wave --shape square --frequency 50e3 --duty 0.25 --amplitude 2
python3 hantek6254.py dds wave --frequency 10e3 --am 0.8 --mod-frequency 100
python3 hantek6254.py dds wave --frequency 1000 --cycles 3   # then, per burst:
python3 hantek6254.py dds trigger
python3 hantek6254.py dds sweep --start 20 --stop 100e3 --steps 50 --step-time 200 --log
python3 hantek6254.py dds arb wave.txt --frequency 1000
python3 hantek6254.py dds off
```

- Shapes: `sine`, `square` and `ramp` (`--duty`), `trapezoid` (`--rise`,
  `--high`, `--fall` as fractions of a period), `exponent`
  (`--exponent-falling`), `noise` (uniform) and `gauss`; `--phase` shifts
  any of them.
- `--amplitude` is the peak voltage (0..3.5 V), `--offset` the DC offset
  (-3.5..3.5 V), both at the output into a high-impedance load.
- `--am DEPTH` modulates the amplitude between `1 - DEPTH` and 1 of the
  set amplitude. `--mod-source N` asks for the modulating signal from scope
  input N instead of the internal oscillator; on the tested unit the
  amplitude then stays at about `1 - DEPTH/2` whatever the input carries,
  with the vendor software as well.
- `--cycles N` arms a burst of N periods; each `dds trigger` emits one.
- The sweep is stepped by the host (as the vendor software does): it runs
  until Ctrl-C or `--count` sweeps, with `--steps + 1` frequencies per
  sweep including both ends.
- `arb` plays one period from a text file of samples in -1..1 (full scale,
  +-3.5 V), resampled to the length the sample clock allows; amplitude and
  offset options do not apply. The sample clock is 200 MHz divided by an
  integer, so the frequency is approximate below 200 kHz (1000 Hz gives
  996.5 Hz; the vendor software has the same error).

Checked on the tested unit with CH1 (x10 probe) and a multimeter with
0.1 V resolution: frequency within 0.03% of the scope's own clock;
amplitude and offset within a few percent after the correction described in
`docs/protocol.md` (without it, as with the vendor software, a 1 V offset
measured 1.1 V). FM (`--fm`) is implemented as the vendor software sends it, but
the output is then an unmodulated carrier at half the frequency, with
`Scope.exe` as well.

## Calibration

The device stores per-channel offset and gain tables in its EEPROM. The
tool applies the full gain table, as Hantek's Windows software does.
Hantek's Android SDK decodes that table with a bug and drops most of it;
`--sdk-gain-calibration` reproduces that behaviour for comparison.

If the zero level is off on all ranges, recalibrate the offset table:

```
sudo python3 hantek6254.py calibrate --channels 1,2 -o cal.bin
sudo python3 hantek6254.py calibrate --channels 3,4 --base cal.bin -o cal-all.bin
```

The calibrated channels must be at 0 V: probe tips clipped to their ground
leads, or the inputs left open. Channels can be done in several runs, each
starting from the previous file with `--base`; each channel takes about a
minute. The command prints the new and the stored values and writes the
table to a file only; the EEPROM is not changed. To store the table in the
EEPROM, use `backup/tools/restore_calibration.py --image` (see
`backup/README.md`). See
`docs/protocol.md#self-calibration` for the method and how the result
compares with the vendor's.

Hantek's Windows software has the same self-calibration and writes its
result to the EEPROM, which this tool then picks up. Back the EEPROM up
first (see `backup/`).

## Firmware images

The repository holds every piece of firmware of the tested unit, so a
damaged scope can be restored:

| File | Size | Content | How it was read |
|---|---|---|---|
| `backup/raw/24lc64.bin` | 8 KB | whole 24LC64 EEPROM, factory state: FX2 firmware, device info, factory calibration | TL866II Plus, chip desoldered |
| `backup/raw/24lc64-current.bin` | 8 KB | whole EEPROM, current state (calibration after the vendor self-calibration) | backup made by Hantek's Windows software over USB |
| `backup/raw/mx25l4006e.bin` | 512 KB | MX25L4006E SPI flash: Spartan-6 FPGA bitstream | over USB, `backup/tools/dump_flash.py` |
| `firmware/fx2-code.bin` | 5084 B | FX2 (8051) code extracted from the EEPROM image | `tools/fx2_firmware.py` |

SHA-256: `24lc64.bin` `aace1bf1b4f230c7…`,
`24lc64-current.bin` `2b9d0898f6da5121…`,
`mx25l4006e.bin` `5f5a93ac8d52c7ae…`,
`fx2-code.bin` `2b4f2585832563a5…` (full values in
`backup/raw/SHA256SUMS` and `firmware/SHA256SUMS`). The calibration blocks alone, with restore
tools, are in `backup/data/` (current) and `backup/data-factory-2016/`.
How to restore each part is in `backup/README.md`; what the firmware does
is in `firmware/README.md`.

## libsigrok driver

The driver `hantek-6xx4` is kept in
[libsigrok-hantek6xx4](https://github.com/ashevchuk/libsigrok-hantek6xx4)
(libsigrok with the driver, branch `hantek6xx4`); `driver/` holds it as a
patch series with build instructions. Its submission to libsigrok
(sigrokproject/libsigrok#326) was closed without a technical review.
PulseView with this driver and the trigger controls of `pulseview/` is
built as an AppImage in
[pulseview-hantek6xx4](https://github.com/ashevchuk/pulseview-hantek6xx4/releases).
The driver
supports the same acquisition features as the Python tool except the
pulse-width trigger (libsigrok has no configuration keys for it yet). Its
command encoding is tested against the recorded SDK traffic by
`driver-tests/`, and it was checked on hardware with `sigrok-cli`.

| sigrok key | Meaning |
|---|---|
| `vdiv`, `coupling`, `probe_factor` | per channel group; without a group, for all channels |
| `timebase` | 2 ns/div .. 1000 s/div; from 500 ms/div the scope streams (roll mode) |
| `triggersource`, `triggerslope`, `triggerlevel` | edge trigger; the level is in volts at the probe tip |
| `horiz_triggerpos` | 0.0 .. 1.0 of the record before the trigger |
| `continuous` | on: auto sweep, off: normal sweep |
| `buffersize` | 4096, 8192, 15872, 32256 or 65024 samples per channel |
| `peakdetection` | peak detect |
| `filter` | bandwidth limit, per channel group; without a group, for all channels |
| `samplerate` | set: any rate up to 125 MSa/s as a 125 MHz divider (instead of `timebase`); get: the actual rate |
| `limit_frames`, `limit_samples`, `limit_msec` | end of acquisition |

```
sigrok-cli -d hantek-6xx4 -C CH1 \
    -c "vdiv=50mV:probe_factor=10:timebase=200us:triggersource=CH1:triggerlevel=1.0" \
    --frames 1 -O csv -o capture.csv
```

In roll mode the data packets vary in size; libsigrok's CSV output fails
on that (an issue of the output module), so use `-O analog` or `-O srzip`.

## Repository layout

| Path | Content |
|---|---|
| `hantek6254/` | capture utility: `usbfs.py` (USB transport), `protocol.py` (command encoding), `dds.py` (generator commands and waveforms), `device.py` (command sequences), `hantek6254.py` (CLI) |
| `hantek6254/tests/` | tests that replay recorded SDK traffic; `vectors/` holds 209 recorded scenarios and, in `vectors/dds/`, generator commands recorded from the vendor's Windows software |
| `backup/` | EEPROM dumps of one unit and tools to dump and restore calibration; see `backup/README.md` |
| `harness/` | JVM harness that runs Hantek's Android SDK against a fake device to record the test vectors; see `harness/README.md` |
| `firmware/` | the FX2 firmware extracted from the EEPROM, and what each on-board firmware is; see `firmware/README.md` |
| `driver/` | the libsigrok driver as a patch series; see `driver/README.md` |
| `pulseview/` | a PulseView patch for the trigger and peak-detect controls, and notes on using the scope in PulseView |
| `driver-tests/` | tests of the libsigrok driver's command encoding against the SDK vectors; see `driver-tests/README.md` |
| `tools/` | analysis tools: FX2 firmware extraction, usbmon trace decoding, Ghidra scripts; see `tools/README.md` |
| `docs/reverse-engineering.md` | where each part of the protocol comes from and how it was checked |
| `docs/protocol.md` | USB protocol as implemented, with known vendor quirks |
| `docs/design.md` | goals, decisions and verification of the capture utility |

## Safety

The capture utility never writes the EEPROM or the FPGA flash and sends no
command outside the sequences recorded from the vendor SDK; `calibrate`
sends the SDK's offset DAC command with the values it searches. Only
`backup/tools/restore_calibration.py --write` writes the EEPROM, and only
the calibration block, after saving the current one and with a read-back
check.

## License

GPL-3.0-or-later, see `LICENSE`. The images in `backup/raw/` and
`firmware/` contain Hantek's FX2 firmware and FPGA bitstream and are not
covered by this license.
