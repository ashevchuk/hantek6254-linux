# Hantek 6254BD USB protocol

As implemented in `hantek6254/` and verified on one unit (FPGA 0xD001,
PCB V1.06). Sources: Hantek's Android SDK `ht6000api.aar` (class
`com.hantek.ht6000api.v` holds the protocol), its recorded traffic, a USB
capture of Hantek's Windows software, and hardware tests. The code is the
normative reference; this document explains it.

## Hardware and endpoints

Cypress FX2 (firmware loaded from the 24LC64 EEPROM), Spartan-6 FPGA
(bitstream in SPI flash, loaded without host involvement), HMCAD1511
8-bit ADC with four cores. High speed USB, interface 0, bulk `0x02` OUT and
`0x86` IN; control requests are vendor requests to the device.

## Control requests

| Request | Dir | Use |
|---|---|---|
| `0xB3` | OUT | "command begin": 10 bytes `0F 03 03 03 00 ...`; precedes every bulk command and the calibration reads |
| `0xB2` | IN | speed: first byte non-zero means high speed (bulk packets of 512 bytes, else 64); the device returns 1 byte although 10 are requested |
| `0xA2` | IN | EEPROM read at address `wValue` |
| `0xA2` | OUT | EEPROM write at `wValue`; the SDK uses it only to save self-calibration to `0x1600`. The capture tool never sends it |
| `0xE3` | IN | 4-byte BCD date at `0x15F0` |
| `0xEA` | OUT | "check connection", 10 bytes; the device stalls it (EPIPE) for the SDK and for the Windows software; both ignore the result |
| `0xED` | IN | sent by the Windows software with `wValue 0x1716`; also stalled |

A bulk command is: `0xB3` OUT, `0xB2` IN, then the payload on `0x02`. A
reply is: `0xB2` IN (to learn the packet size), then one bulk IN of that
size. Payloads start with a command code byte and a zero byte.

## Start-up (SDK `q.open`)

1. `0xEA` OUT (stalls; ignored).
2. Command `0C 00` three times, then one reply: FPGA version, LE16.
3. `0xA2` IN `0x1580`, 71 bytes: info block. Bytes 14..19 hold the PCB
   version (`V1.06`); its digits read right to left (106) select ADC trim
   values. Bytes 34..41 hold the serial.
4. `0xE3` IN `0x15F0`, 4 bytes.
5. ADC start-up writes (command `0x08`), with the SDK's pauses before
   each: `08 00 00 77 47 12 04 00`, 2 ms, `.. 03 00 33 04 00`, 2 ms,
   `.. 65 00 30 02 00`, 2 ms, `.. 28 F1 0F 02 00`, 15 ms,
   `.. 12 38 01 02 00`.
6. `0xB3`/`0xB2`, then `0xA2` IN `0x1600`, 1154 bytes: offset table.
7. `0xB3`/`0xB2`, then `0xA2` IN `0x1B00`, 578 bytes: gain table.

## Calibration tables

Offset table, 577 x uint16 LE, valid if the last value is `0xFBCF` (else
the SDK substitutes defaults). Index `ch*144 + row*12 + column + k`, row =
V/div index, column 0/2/4 for ADC mode 1/2/4, k = 0 (low) and 1 (high
DAC value). Only rows 5, 8 and 11 (100 mV, 1 V, 10 V) are calibrated; the
other ranges are interpolated from them (see `cmd_channel_offset`).

Gain table, 289 x uint16 LE, valid if the last value is `0xFACF`. Index
`ch*72 + class*6 + k`, class 5/7/9 for the three attenuator ranges, k =
0/1/2 for ADC mode 1/2/4. 1024 means unity; values more than 180 away from
1024 are reset to 1024.

The Android SDK decodes the gain table as `lo & (0xFF + (hi << 8))` with
`lo` a signed Java byte. Values whose low byte is below `0x80` lose their
high byte and are then reset to 1024; on the tested unit 36 of 40
non-unity values are lost. The Windows software sends the full table.
`protocol.decode_gains` is the plain decode (default);
`decode_gains_like_sdk` reproduces the SDK.

### Self-calibration

The calibrated rows hold, per channel and ADC mode, the offset DAC values
that put a 0 V input at screen code 0 (k = 0) and 255 (k = 1). The offset
DAC command is `cc 00 lo hi` with `cc` = 0, 1, 2, 4 for CH1..CH4 (the same
command `configure` sends); the code rises with the DAC value, about 0.0096
codes per step, and settles within 20 ms of a change. Every stored value is
the DAC value plus 5 (the SDK's EEPROM write adds it; the marker excepted).

The Android SDK (`t`, `q` in `ht6000api`) calibrates one channel at a time
on 100 mV, 1 V and 10 V/div at 200 ns, 500 ns and 1 us/div (ADC modes
1, 2, 4): it bisects the DAC value in 10000..60000 until the integer mean
code of a capture is 10, then 245, and extrapolates linearly to 0 and 255.
That changes 72 values for four channels, the same 72 Hantek's Windows
software changed on the tested unit.

Two things make that result inaccurate, and `calibrate` differs from the
SDK in both:

- The gain correction (`0x1E`) scales the codes around the configured zero
  level, so with a non-unity gain table the codes measured at 10 and 245
  are not those of the front end. `calibrate` sends unity gains. A table
  calibrated with the gain correction active put the zero up to 25 codes
  off.
- The integer mean is truncated, and the trace moves in raw ADC steps of
  1.28 codes, so both bisected points end about half a code high. The
  ranges below 100 mV/div are derived from the 100 mV row with divisors up
  to 50 (`_OFFSET_INTERPOLATION`), which turned that into up to 37 codes on
  2 mV/div. `calibrate` measures the mean code at about 30 DAC values
  across the unclipped range and fits a straight line.

Measured zero error (grounded input, zero level requested at codes 20, 128
and 235, all channels, 200 ns .. 200 us/div; worst case per group):

| Table | 20 mV .. 10 V/div | 2 and 5 mV/div |
|---|---|---|
| Hantek Windows self-calibration | within 2.6 codes | up to 8.4 codes, either sign |
| `calibrate` | within 1.2 codes | +2 .. +10 codes |
| SDK method, gain correction active | up to 25 codes | up to 38 codes |

The calibrated values of `calibrate` and of the Windows software agree
within about 100 DAC steps (one code).

## Settings and ADC modes

Indices follow the SDK enums: timebase 0..35 = 2 ns .. 1000 s per
division (1-2-5 steps), V/div 0..11 = 2 mV .. 10 V, coupling DC/AC/GND.
From 500 ms/div the SDK switches to roll mode, which is not implemented.

ADC mode = number of ADC cores interleaved per channel group:

| Enabled channels | Mode |
|---|---|
| 1 | 1 up to 200 ns/div, 2 at 500 ns/div, 4 above |
| 2 | 2 up to 500 ns/div, 4 above |
| 3 or 4 | 4 |

Sample rate per channel: at timebase index <= 7 (500 ns/div) it is the ADC
maximum for the mode (1 GSa/s, 500 MSa/s, 250 MSa/s); above, 250
samples per division (`2.5e11 / time per division in ns`). Three enabled channels are read as
four.

## Configure (SDK `q.d`)

Order, all bulk commands; mode as above:

1. `0B 00 00 E1 F5 05 03 00`: run flags (6-byte form without flags for
   FPGA versions below `0xB002`).
2. `08 00 00 tt 00 55 04 00`: ADC trim for the mode (PCB-dependent).
3. `10 00 <start:6> <length:6>`: acquisition window from depth (4096),
   trigger position and timebase.
4. Five `0x08` HMCAD1511 writes (registers `0x3A`, `0x3B`, `0x0F`, `0x31`,
   then `0x2A` or `0x2B`): channel routing, clock and per-channel gain,
   3 ms apart.
5. `0F 00 <divider-1:4>`: sample clock divider (1 up to 2 us/div, then
   2, 5, 10, 25 ... 500000000).
6. Command 3 again.
7. Front end: `08 00 c0 c1 c2 c3 01 00`, 4 ms, then each byte `& 0x86`
   with `.. 01 01`, then 50 ms. Per channel: bit 1 always, bit 2 DC
   coupling, bits 3/4 range above 100 mV/div, bits 5/6 range above
   1 V/div, bit 7 bandwidth limit (see below).
8. The five `0x08` ADC writes again.
9. `12 00 ...`: channel mask, mode and trigger source slot.
10. Per channel, code `00`/`01`/`02`/`04` for channels 1-4: offset DAC
    value interpolated from the offset table for the zero level.
11. `1E 00 ...`: gain calibration from the gain table.
12. `07 00 ...`: trigger level as ADC thresholds (level +/- 4).
13. `11 00 00 <slope> 01 00`: edge trigger, slope 0 rising, 1 falling.
14. `03 00 <flags> 00`: start; bit 0 auto sweep.

Several steps use Java `float` arithmetic; `protocol.py` reproduces it
(`f32`, `java_short`) because the device receives the rounded values.

## Capture

1. `06 00`, reply LE16 status: bit 1 ready, bit 0 triggered. Poll until
   ready (the SDK polls every 3 ms).
2. `0D 00`, reply 5 bytes: bytes 0-1 trigger address, 2-3 write address,
   4 phase. The SDK sums the low 4 bytes in a signed 32-bit int and
   abandons the capture when the write address is 0x8000 or above; on
   hardware that was 65 of 180 captures (36 %). This tool reads the reply
   unsigned and keeps those captures.
3. `0E 00 <addr:2>`: read start address, computed from the write position
   (pointer bits 16..31), the phase (bits 32..47), the channel count,
   trigger position, depth and a fixed lag of 230 / timebase scale.
   jadx decompiles this method wrongly; `protocol.start_address` follows
   the bytecode.
4. `05 00 <length/2:2>`, then `length / 512` bulk IN packets; length =
   4096 x channels read.
5. Bytes are interleaved by channel; each raw byte maps to a screen code
   as `clamp(round(256 * (raw - 28) / 200), 0, 255)`.
6. Volts = `(code - zero) * V/div * probe / 31`. The SDK divides by 31,
   not 32 (8 divisions of 32 codes would be 256).

### Record length

The 64K-byte ring buffer is shared by the channels read. A record of N
samples per channel uses N as the window depth in command `0x10`, as the
sample count in the start address and as the read length (`0x05` takes
N x channels read / 2). The Android SDK fixes N at 4096; the Windows driver
(`HTHardDll.dll`, `dsoHTGetData`) reads `nReadDataLen` and uses the same
address formula with the window depth `nBufferLen`, and rounds the start
address to a multiple of 8, which this tool does not.

A record filling the whole buffer starts with stale data (seen with 2 and
4 channels read, at several timebases). Keeping one 512-sample packet per
channel free gives seamless records: up to 65024 samples with one channel,
32256 with two, 15872 with three or four, verified by fitting the edges of
a 1 kHz square over the whole record (residuals within 0.6 sample).

The device holds a finished capture until the next start command, so every
capture after the first needs `03` again; the Windows software sends it
before each capture.

## Sample clock

The FPGA samples at 125 MHz divided by D, where command `0F 00` carries
D - 1 and D = 2 divides by 2.5 (so 50 MSa/s, not 62.5). The SDK's
timebases from 2 us/div on are such dividers (500 for 1 ms/div); faster
timebases interleave the ADC cores instead (250, 500 MSa/s, 1 GSa/s).
Any D can be used, independent of the timebase table, as long as the
rest of the configuration treats it like a timebase of 2 us/div or
slower and the window command `0x10` counts 8 x D (1 ns ticks per
sample). Verified on hardware at 2 kSa/s, 37.004 kSa/s, 1 MSa/s,
2.976 MSa/s (D = 42), 9.615, 50 and 125 MSa/s: the 1 kHz signal measured
1000 Hz (to 0.1 Hz) and the trigger edge stayed on its sample within
one sample.

## Trigger position

The trigger lands on its nominal sample (position x depth) within one
sample up to 125 MSa/s. In the interleaved modes the edge comes earlier
(measured on a 5 ns GPS PPS edge, 6 captures per row):

| Mode | Edge relative to the nominal sample |
|---|---|
| 1 channel, 1 GSa/s | -3 .. -9 |
| 1 channel, 500 MSa/s | -2 .. -4 |
| 2 channels, 500 MSa/s | -3 .. -4 |
| 2 channels, 250 MSa/s | 0 .. -4 |
| 4 channels, 250 MSa/s | -1 .. -2 |

The trigger address in the pointer reply (bytes 0-1) does not locate the
edge better: a fitted model (address offset plus a fixed delay of about
175 ns) left an rms error of 2.05 samples against 2.31 for the nominal
sample, and the phase byte did not improve it. The tool keeps the nominal
sample as t = 0 and does not correct it.

## Bandwidth limit

Bit 7 of each channel byte of the front-end command (`08 00 c0 c1 c2 c3`,
kept through the `& 0x86` second write) limits the bandwidth; the
Android SDK leaves it clear, the Windows driver sets it from
`bCHBWLimit`. On a GPS PPS edge at 1 GSa/s the 10-90 % rise time went
from 5-6 ns to 11 ns and the overshoot from 0.8 V to 0.32 V, a limit
around 30-35 MHz.

## Pulse-width trigger

Scope.exe calls `dsoHTSetTrigerMode` with type 1 (pulse) and
`polarity == 0`, then `dsoHTSetPulseTriger(width, condition)`:

- `11 00 01 <p> <coupling> 00`: byte 3 is 1 for a positive pulse, 0 for a
  negative one.
- `13 00 <w:4> <w*1.05:4> <w*0.95:4> <condition << 1> 00`, with w the
  width in ns times 0.125 (8 ns ticks), each value truncated.

The condition codes and the units come from hardware tests with the PPS
pulse of a GPS receiver (100 ms high, 900 ms low): 0 equal (within the
+/-5 % window: triggers at 100 ms, not at 90 or 110 ms), 1 not equal,
2 longer than, 3 shorter than (the boundary falls between 97 and 103 ms
for the 100 ms pulse and between 880 and 920 ms for the 900 ms one). The
trigger point is the end of the qualifying pulse.

## Scan mode (not implemented)

The Windows driver's `dsoHTGetScanData` (100 and 200 ms/div) computes the
record start once and then reads the same record piece by piece, through
the roll reader with a cap at the record length, so the display fills
while the capture runs. The device is in normal auto acquisition; the
final record equals a normal capture, so this tool does not implement it.

## Force trigger

There is none over USB. `dsoHTForceTrigger` in `HTHardDll.dll` only returns
1 without sending anything; Scope.exe calls it for USB devices and
`dsoLANForceTrigger` for the network models. Auto sweep (flag bit 0 of the
start command) is the hardware way to get a capture without a trigger.

## Peak detect

Bit 6 of byte 2 of command `0x12` enables peak detect. The Windows driver
sets it from the `nPeak` argument of `dsoHTSetRamAndTrigerControl`; the
Android SDK masks that byte to 6 bits and never enables it. The header
declares `dsoHTSetPeakDetect`, but this DLL does not export it, and
`dsoHTClosePeakDetect` is an empty stub.

On hardware, a 1 kHz square at 200 ms/div (1250 Sa/s) aliases to an
irregular pattern without peak detect; with it every pair of samples holds
one maximum and one minimum, on 1, 2 and 4 channels. The order within the
pair varied between captures with 2 and 4 channels (maximum first in some,
minimum first in others) and was stable with one channel. Rounding the
read start address to a multiple of 8, as the Windows driver does, does
not change that (tested, 4 captures per channel count); the order follows
the hardware phase. A record cannot tell which sample of a pair belongs to
the earlier interval, so peak-detect timing is good to one sample.

## Roll mode

From 500 ms/div the SDK starts the capture with flag bit 1 set
(`03 00 03 00` with auto sweep) and reads new data every 100 ms instead of
waiting for a ready status (SDK `v.b(short[]..., g)`; the Windows driver's
`dsoHTGetRollData` does the same):

1. `0D 00`: the write position is pointer bits 16..31. Only those bits are
   used, so the 32-bit overflow that aborts a normal capture does not
   matter here.
2. Available = write position - last read position (plus 65536 when the
   write position has wrapped), rounded down to a multiple of the channels
   read. Nothing is read if it is 1 or less. The first read after the
   start only latches the write position.
3. At most 4096 samples per channel are read; a larger gap is skipped by
   advancing the last position by exactly that much (wrapping at 65535).
4. With an odd amount, one sample is left for the next read.
5. `0E 00 <last:2>`, then `05 00 <length/2:2>` and the bulk packets, as in
   a normal capture; the last position becomes the write position.

Verified on hardware with the PPS output of a GPS receiver (1 Hz, 100 ms
pulses) for 150 s at 500 ms/div: every period exactly 500 samples across
about 1500 reads, so no sample was lost or repeated and the sample clock is
within about 13 ppm (one 2 ms sample over 150 s).

## Signal generator (DDS)

From `HTHardDll.dll` (`dds*`, `dsoGetDDSCali`) and USB traces of
`Scope.exe` driving every generator mode. All commands are ordinary bulk
commands; none has a reply. FPGA versions from `0xC000` (the tested unit
has `0xD001`) take the encodings below; older FPGAs are not covered.

| Command | Bytes | Meaning |
|---|---|---|
| `30 00 x 00` | 4 | output on (`x` = 0) or off (`x` = 1) |
| `34 00 c h` | 4 | mode: `c` flags, `h` modulation source channel |
| `35 00 ...` | 28 | carrier: frequency, amplitude, offset, burst, modulation depth |
| `31 00 f:6` | 8 | modulation frequency |
| `31 00 d:4` | 6 | sample clock divider of the arbitrary-waveform mode |
| `33 00 n-1:2` | 4 | waveform length `n`, followed by the samples |
| `32 cnt s:2...` | 2 + 2 cnt | up to 250 samples (u16 LE) |

Mode flags `c`: `0x01` DDS (phase accumulator), `0x02` modulation taken
from scope input `h` (0 = CH1) instead of the internal oscillator, `0x04`
burst, `0x08` AM, `0x10` FM, `0x40` burst trigger. AM and FM exclude each
other (the driver clears `0x10` when both are set). `Scope.exe` fires a
burst with `c | 0x40` followed by `c`. `c` = 0 selects the
arbitrary-waveform mode.

Carrier command (`ddsSetFAOC`), fields little-endian, values truncated
toward zero:

| Offset | Size | Value |
|---|---|---|
| 2 | 6 | frequency word: `f[Hz] * 1408062.41402888` (2^48 / 199.902 MHz) |
| 8 | 4 | offset: `(1 - offset[mV] / 3500) * 2^22`, offset clamped to +-3500 mV |
| 12 | 2 | amplitude: `amplitude[mV] * 2048 * cal / 3500`, amplitude at most 3500 mV |
| 14 | 2 | burst cycles minus 1 (0 for 0 or 1) |
| 16 | 4 | AM: `(2 - depth) * 2^21`; FM: 0 |
| 20 | 2 | AM: `depth * 1023.5`; FM: `deviation / f_mod * 2048` (modulation index) |
| 26 | 1 | 1 |

`Scope.exe` sends depth 0.5 also when no modulation is selected. `cal` is
the generator calibration: EEPROM `0x15E0`, word 1 / 1024, replaced by 1.0
outside 0.8..1.2 (`0x03AD`, 0.919, on the tested unit). The modulation
frequency word uses the same scale as the carrier.

Waveforms are computed by the host: 4096 points, codes 0..4095 with 2048
at 0 V. In DDS mode each sample is sent as `code - 2048` (signed);
`Scope.exe` computes `code = 2048 - 2047 * y` for a shape `y` in -1..1.
Phase, duty cycle and the shape change only the samples; frequency,
amplitude and offset only the carrier command. A frequency sweep is done by
the host as well, one carrier command per step.

Arbitrary-waveform mode (`ddsSetFrequency`): the samples are played at
200 MHz / `d` and sent unsigned, `(code - 2048) * cal + 2048`. For
`f <= 200 kHz`, `d = floor(97656.25 / f)` and one period of
`n = floor(200e6 / (f * d))` samples; if `d` comes out 0, or for
`f > 200 kHz`, `d = 0` and `p = floor(2048 * f / 200e6)` periods (at least
one) of `n = floor(p * 200e6 / f)` samples. `n` is at most 2048. The
divider is sent with the output off (`30` off, `31`, `30` on).

Sequences of `Scope.exe`: enabling or changing the shape sends `34`, the
waveform, `35`, then `30` on; AM/FM sends `31` (modulation frequency)
before `35`; the arbitrary mode sends `34 00 00 00`, the divider and the
waveform.

Seen on hardware (tested unit, CH1 and a multimeter):

- `cal` is the gain of the whole output stage, not of the amplitude only:
  with the DLL's encoding a 1 V offset measures 1.10 V (1 / 0.919) while
  the amplitude is right. `Scope.exe` therefore sets offsets 1/cal too
  large. The capture tool sends `offset * cal` in the offset field.
- The waveform comes out as `y`, not inverted: the inversion of
  `code = 2048 - 2047 * y` is undone by the output stage.
- Burst: the trigger flag has to stay set for a while. `c | 0x40`
  followed by `c` about 1 ms later emits nothing; 1 ms and more emits the
  burst (`Scope.exe` holds it about 12 ms).
- AM: the envelope runs from `1 - depth` to 1 times the amplitude, and its
  shape follows the waveform table: a sine gives a sine envelope, a square
  a square envelope, at the modulation frequency.
- FM: the output is an unmodulated sine at half the carrier frequency, for
  any index, with `Scope.exe` too. The 16-bit field limits the index to
  less than 32 anyway.
- Modulation from a scope input (flag `0x02`): with the 1 kHz probe
  compensation square wave on CH2 and `h` = 1, the AM output has a constant
  envelope of about `1 - depth / 2` times the amplitude, for any input range
  of CH2 and with CH2 disabled; FM stays an unmodulated half-frequency
  sine. `Scope.exe`, sending the same commands, behaves the same.
- Arbitrary mode: the sample clock is 200 MHz / (`d` + 1), not / `d`, so
  1000 Hz requested (`d` = 97) gives 996.5 Hz. Full scale is +-3.5 V; the
  carrier's amplitude and offset do not apply.

## Behaviour seen on hardware

- After relays or offset DACs change, the input drifts for a few ms; the
  first capture after configure records that drift. The tool waits 200 ms
  and restarts the capture.
- The front LED blinks green while the host captures continuously and red
  when idle; no command sets it.
- The Windows software sends `30 00 01 00` once before the first start: it
  switches the generator output off (see above). The capture tool does not
  send it.
- Crosstalk to the neighbouring channel is about 2 codes in the 2-channel
  500 MSa/s mode and at most 1 code otherwise.
- A channel driven far beyond its input range is reported to corrupt the
  data of the other channels (analog front end). Not reproduced here with
  0.2 V at the input of CH4 at 5 and 2 mV/div while CH1 carried a 3.5 V
  pulse at 200 mV/div with a x10 probe: CH1 levels and edges were unchanged
  in two captures each. Larger overdrive was not tested.
