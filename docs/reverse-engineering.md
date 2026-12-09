# How the protocol was recovered

Where each part of `protocol.md` comes from, so it can be rechecked.

## Sources

| Source | What it gives | How it was read |
|---|---|---|
| Hantek Android SDK `ht6000api.aar` (from `hackhantek/hantek6004`) | start-up, configuration, normal capture, roll read, calibration use | jadx; bytecode (`javap -c`) where jadx is wrong; executed on a desktop JVM by `harness/` to record exact traffic |
| Hantek Windows software 2.2.7: `HTHardDll.dll` | record length, peak detect, pulse-width trigger, flash read, force trigger (absent), generator commands (`dds*`) | Ghidra headless (`tools/ghidra/`), objdump for x87 arithmetic |
| Hantek Windows software 2.2.7: `Scope.exe` | which driver functions the application calls and with which arguments | Ghidra headless, `CallersOf.java` |
| Windows software running in a VM | traffic of the vendor application, LED behaviour, full gain calibration, every generator mode | usbmon + dumpcap, `tools/usb_trace.py` |
| FX2 firmware (`firmware/fx2-code.bin`) | which vendor requests exist, what `0xF1` does | `tools/fx2_firmware.py`, Ghidra 8051 |
| Hardware | units and codes the code does not state, timing, limits | the capture tool and probe scripts, with known signals |

## Methods

- **Reference traffic.** The Android SDK runs against a fake device that
  records every transfer (`harness/`). Tests replay those recordings
  against the Python code, so the expected bytes come from the vendor
  code, not from a reading of it. Where the decompiler was wrong (channel
  selection loops, the read start address), the recordings showed it.
- **Known signals.** The scope's 1 kHz probe-compensation output (on each
  channel in turn) and the PPS output of a GPS receiver (1 Hz, 100 ms
  pulses, a time reference independent of the scope's clock).
- **Edge fits.** Record continuity is checked by fitting all edges of the
  1 kHz square over the record; a gap or repeated block shows as a residual
  of hundreds of samples, a clean record stays within 0.6 sample.
- **Safety.** Only commands seen in vendor code or vendor traffic are sent.
  The EEPROM was dumped and compared with the backup after every session;
  it changed only when the vendor self-calibration was run on purpose.

## Facts found on hardware

- Request `0xEA` and `0xED` stall (also for the vendor software): they are
  missing from the FX2 dispatch.
- `0xB2` returns 1 byte although 10 are requested.
- The device holds a finished capture until the next start command.
- The first capture after the front end changes drifts for a few ms.
- A record filling the whole ring buffer starts with stale data.
- The LED blinks green while the host captures continuously, red when
  idle.
- Pulse-width units (ns, 8 ns ticks) and condition codes (0 equal, 1 not
  equal, 2 longer, 3 shorter): from the GPS PPS pulse.
- Peak detect pairs alternate maximum and minimum; the order within the
  pair follows the hardware phase.
- The sample clock agrees with GPS within about 13 ppm (150 s at 500 Sa/s).

## Signal generator

The `dds*` exports of `HTHardDll.dll` give the command layout; their x87
arithmetic (scale factors, truncation) was read from the disassembly and
the constants from `.rdata`. `Scope.exe` was then driven through every
generator control in a VM while usbmon recorded the traffic; one action at
a time, with timestamps, so each packet maps to one control. Those packets
are the test vectors in `hantek6254/tests/vectors/dds/`; the waveform
samples match the tool's shapes within one code. The meaning of the mode
flags, the burst trigger, the host-side sweep and the arbitrary-mode
divider come from those traces. Output levels were then checked with the
scope's own CH1 and a multimeter, and burst and FM side by side with
`Scope.exe` showing CH1, which found the offset calibration, the burst
trigger hold time and the FM failure listed in `protocol.md`.

## Flash read

The FX2 handler for `0xF1` (at 0x054E) reads `wLength` from the setup
packet, takes over the SPI lines (port D outputs), and for each chunk of up
to 64 bytes sends the flash Write Enable (`0x06`), Read (`0x03`) with a
24-bit address kept in FX2 RAM (0x47-0x4A), and copies the data into the
EP0 buffer; the address advances by the chunk size. There is no erase or
program command on that path; `0xF0` (at 0x04A8) is the write handler. The
address starts at 0 after power-up, so a full dump is the first 8192 reads
after powering on. The FX2 does not release the SPI lines afterwards.

## Second unit

An EEPROM dump of another 6254BD (serial 64D03491, made 2018-11-19),
dumped in 2019 by another person during an earlier reverse-engineering
effort, has an FX2
firmware area identical to this unit's, the same PCB version (V1.06) and
the same id date (2016-05-31). Its calibration tables differ, as expected.
