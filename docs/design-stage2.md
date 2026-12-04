# Stage 2: deep memory, roll mode and the remaining acquisition features

## Purpose

Bring the Python prototype to the full acquisition feature set of the
6254BD, except the signal generator, so that the libsigrok driver (stage 3)
is a port of a verified protocol rather than research in C.

## Scope

In:
- Deep memory: records longer than 4096 samples per channel, up to what
  the hardware supports (64K buffer per the vendor headers).
- Roll mode (500 ms/div and slower), continuous data.
- Every further acquisition feature the vendor Windows driver implements
  for this model, decided per feature from its code: candidates are scan
  mode, peak detect, force trigger and pulse-width trigger. Features the
  code reserves for other models are out.

Out:
- The signal generator (DDS).
- Serial-protocol triggers and decoding (CAN, LIN, UART, SPI, I2C), if the
  driver confirms them as other models' features; sigrok decodes in
  software anyway.
- Writing the whole EEPROM over USB (`RestoreIIC.exe`): a separate, later
  decision.
- The libsigrok driver.

Anti-goals:
- Commands invented by guessing. Every byte sent comes from vendor code
  (Android SDK or Windows `HTHardDll.dll`) or from recorded vendor traffic.
- Any write to the EEPROM or flash.

## Sources

1. `HTHardDll.dll` of Hantek software 2.2.7 (the installed x86 build, the
   one whose traffic was recorded), decompiled statically. It builds all
   USB commands itself; the kernel driver only forwards them.
2. The SDK headers (`HTHardDll.h`, `DefMacro.h`) for function names, data
   structures and constants.
3. The recorded Windows traffic (`.notes`, not published) and new
   recordings of specific features in the Windows VM where the code alone
   is ambiguous.
4. The Android SDK and its vectors for everything already implemented.

## Approach

Per feature: read the DLL function, write down the command sequence,
compare with a Windows recording of the same feature, implement it in the
Python prototype, test on hardware. The existing vectors stay the
regression suite for normal capture; new features get tests built from
the Windows recordings (replayed the same way), since the Android SDK does
not cover them.

Deep memory first: it changes the capture path every other feature uses.

## Verification

- Deep memory: a record of N samples of the 1 kHz probe-compensation
  signal shows N/(rate/1000) clean periods without gaps or repeated
  segments at every supported length; the trigger lands at the requested
  position.
- Roll: a continuous stream at 500 ms/div and slower without gaps or
  duplicated blocks over several minutes.
- Each further feature: one hardware test with a known signal.
- Normal capture: all 209 vectors still pass; the EEPROM matches the
  backup after each session.

## Left to the builder

Order of the remaining features, the CLI options for them, the structure
of the Windows-trace tests.

## Outcome

- Deep memory: up to 65024 / 32256 / 15872 samples per channel with 1 / 2 /
  3-4 channels.
- Roll mode, peak detect and the pulse-width trigger: implemented and
  verified on hardware.
- Force trigger: absent over USB in the vendor driver; auto sweep covers it.
- Scan mode: a display mode over normal acquisition; not implemented.
- Peak-detect pair order: set by the hardware phase; the Windows address
  rounding does not change it.
