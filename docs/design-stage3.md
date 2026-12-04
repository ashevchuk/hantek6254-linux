# Stage 3: libsigrok driver

## Purpose

A libsigrok driver for the Hantek 6254BD, written for inclusion in the
upstream sigrok project, so the scope works in `sigrok-cli`, PulseView and
every other libsigrok frontend. The Python tool in this repository is the
reference; the driver ports its verified protocol.

## Scope

The first submission ports what the Python tool does, as a series of small
patches in the order upstream can review them:

1. Driver skeleton, generated with sigrok-util's `new-driver` script.
2. Scan, open, start-up sequence, calibration tables (full gain
   calibration, as the Windows software applies it), configuration of
   channels, V/div, coupling, timebase, edge trigger (source, slope,
   level, horizontal position), auto and normal acquisition, 4096 samples
   per channel; analog data in volts.
3. Record length (`SR_CONF_BUFFERSIZE`) up to the seamless limits.
4. Roll mode for 500 ms/div and slower, as continuous acquisition.
5. Peak detect (`SR_CONF_PEAK_DETECTION`).

Out of the first submission:
- The pulse-width trigger: libsigrok has no configuration keys for it, and
  adding keys needs the maintainers' agreement. Proposed separately once
  the driver is accepted.
- The signal generator, scan mode, force trigger (see `protocol.md`).
- The Android SDK's partial gain decode.

Anti-goals:
- Commands not in the Python tool. The driver sends nothing the reference
  has not verified on hardware.
- Writes to the EEPROM or flash.

## Constraints

- Upstream rules (`HACKING`): Linux kernel coding style, declarations at
  the start of functions, the existing driver API (`api.c`, `protocol.c`,
  `protocol.h`), libusb through libsigrok's helpers, GPL-3.0-or-later.
- Upstream reviews slowly (about a hundred open pull requests); small,
  self-contained patches have the best chance.
- Driver name `hantek-6xx4`: the Android SDK serves the 6074, 6104, 6204
  and 6254 in the BC/BD variants and the 6074BE with the same protocol.
  Only the 6254BD (USB `04b5:6cde`) is tested; the driver says so and
  matches only that VID:PID until other models are reported to work.
- Development against libsigrok git master in a separate prefix
  (`~/opt/sigrok`); system packages stay untouched. All libsigrok build
  dependencies are installed. PulseView from git additionally needs Boost
  headers (not installed; requires approval before installing); its build
  accepts the installed Qt 5.

## Verification

- Protocol encoding in C is tested against the same recorded SDK vectors
  as the Python tool: the command builders stay free of USB and session
  code, and a test program in this repository runs them on the vectors'
  settings and compares the bytes. The vectors are converted for the C
  test by a script; no JSON parser enters the driver.
- Hardware, with `sigrok-cli` first: the same checks as for the Python
  tool (1 kHz probe compensation signal on each channel, trigger position,
  record lengths with an edge fit, GPS PPS for roll and timing), and the
  EEPROM compared with the backup after each session.
- Then PulseView: one capture per mode on screen.
- Upstream build checks: the driver compiles without warnings with the
  project's flags and passes `make check`.

## Decisions

- User: upstream as the target; everything except the generator.
- Author's calls: patch order above; pulse-width trigger deferred to a
  separate proposal; driver name `hantek-6xx4` with only the tested
  VID:PID; full gain calibration only; work in a fork of libsigrok on the
  user's GitHub account when it is time to submit (a public action, to be
  confirmed then).

## Left to the builder

Internal structure of `protocol.c`, the acquisition state machine, the
vector conversion format, the order of hardware tests.

## Outcome (first submission, code complete)

Branch `hantek-6xx4` of libsigrok, five commits: skeleton, base driver,
record length, roll mode, peak detect. Verified:

- Command encoding: 229 recorded SDK scenarios (209 capture, 20 roll)
  reproduced byte for byte by `driver-tests/`; deliberate faults are
  detected.
- Hardware through `sigrok-cli`: 1 kHz probe-compensation signal at
  1000.00 Hz with the edge on the trigger sample; three frames in a row;
  normal and auto sweep; falling slope; 1 GSa/s at 2 ns/div; the GPS PPS on
  CH1 triggering in 2-, 3- and 4-channel modes; records of 65024, 32256 and
  15872 samples without seams; roll mode for 150 s with every PPS period
  exactly 500 samples; peak detect on 1, 2 and 4 channels. The EEPROM was
  unchanged after every session.

Decisions made during the work:

- `vdiv`, `coupling` and `probe_factor` without a channel group apply to
  all channels, because `sigrok-cli` cannot combine a channel group with
  device-wide options in one call. Per-channel setting through the groups
  is unchanged.
- Roll mode always sets the auto bit in the start command, as the SDK's
  roll mode does.
- `buffersize` offers fixed values; the driver rejects a size above the
  limit for the enabled channels when the acquisition starts.

Open:

- PulseView test (needs Boost to build PulseView from git).
- Records of the full buffer (65536/32768/16384) by reading back from the
  write pointer, as another project does; not yet tried here.
- libsigrok's CSV output fails on variable-size packets in roll mode.
- Submission: a fork of libsigrok and a review request.

