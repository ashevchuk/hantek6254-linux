# Capture utility: design

## Purpose

A command-line utility that configures the Hantek 6254BD, captures and
writes the waveform to a file, on Linux, where no working driver exists.
Its protocol module doubles as the description for a later libsigrok
driver.

## Goals

- Capture on 1-4 channels with per-channel V/div, coupling (AC/DC/GND) and
  zero position; timebase; edge trigger with source, level, slope and
  pre-trigger position; auto, normal and single sweep.
- Write values in volts, using the factory calibration from the EEPROM,
  with all capture settings in the file header.
- Keep the protocol separate from the CLI so it can be read as a
  specification.

## Non-goals

- The signal generator (absent from the SDK; protocol unknown).
- GUI, FFT, automatic measurements.
- Roll mode (500 ms/div and slower).
- The libsigrok driver itself, which is a separate stage.
- Use as a library from other programs; capture is blocking.

## Anti-goals

- Any write to the EEPROM or the SPI flash. The capture tool never sends
  `0xA2` OUT and never runs a self-calibration. Backup and restore live in
  `backup/`.
- Data with a wrong scale that looks right. A missing calibration is
  marked in the header instead of being replaced silently; the probe
  factor is always written to the header.

## Constraints

- Python 3 standard library; USB through the usbfs ioctl interface.
- Access to the device node requires root or a udev rule.
- The hardware is an 8-bit ADC with four cores; the FPGA loads its
  bitstream from SPI flash on its own.

## Approach

The protocol comes from Hantek's Android SDK, decompiled with jadx; where
jadx is wrong, from the bytecode. Three ways were considered:

1. A Python prototype first, a C libsigrok driver later (chosen): the
   fastest change-and-test loop on hardware, which is where most of the
   work is. The Python code does not carry over; the protocol knowledge
   does.
2. C with libusb in the shape of a libsigrok driver: less to rewrite, but
   protocol work in C is slower.
3. A libsigrok driver straight away with `sigrok-cli` as the utility:
   nothing thrown away, but the longest path to a first waveform.

## Decisions

- CSV output: comment header with all settings, then `time_s` and one
  volts column per enabled channel.
- Volts at the probe tip; the probe factor is per channel, default x1,
  always in the header.
- Trigger: `single` and `normal` wait for a trigger; `normal --count N`
  writes N files; `auto` records without a trigger and marks it in the
  header. The pre-trigger position is configurable.
- All timebases of normal capture mode, 2 ns/div to 200 ms/div.
- Gain calibration: the full EEPROM table by default, as the Windows
  software does; `--sdk-gain-calibration` reproduces the Android SDK.
- Every capture is started with the start command, and the first one after
  configuring waits 200 ms for the front end to settle (both found on
  hardware, see `protocol.md`).

## Verification

- Reference traffic: the SDK runs on a desktop JVM against a recording fake
  device (`harness/`), so the expected bytes come from the vendor code,
  not from a reading of it. 209 scenarios cover channel sets, all V/div,
  couplings, zero levels, all normal-mode timebases, trigger modes,
  slopes, sources, levels and positions, statuses and capture pointers.
- Tests replay that traffic: start-up, configure and capture must match
  byte for byte, and the decoded samples must equal the SDK's. Deliberate
  faults (swapped channels, wrong phase correction) make the tests fail.
- Hardware, probe compensation output (1 kHz square, x10 probe), every
  channel as signal and trigger source: 1000.0 Hz, edge at t = 0 within
  one sample, signal only in its own column, in every ADC mode; trigger
  positions 0/10/90/100 %; normal sweep times out on an unreachable
  level, auto marks it untriggered; extreme timebases give the expected
  sample rates. The EEPROM was compared with the backup after each
  session and never changed.
