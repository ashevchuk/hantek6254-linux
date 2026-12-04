# Analysis tools

Tools used to recover the protocol; none of them is needed to use the
capture utility.

## `fx2_firmware.py`

Extracts the FX2 code from an EEPROM image (C2 boot format) and lists the
vendor requests it dispatches. See `firmware/README.md`.

## `usb_trace.py`

Turns a usbmon capture into a transfer log. Recording the vendor software
in a Windows VM on a Linux host, with the scope passed through to the VM:

```
sudo modprobe usbmon
lsusb -d 04b5:6cde                         # note "Bus 00B" and "Device DDD"
sudo dumpcap -i usbmonB -w - > vendor.pcapng   # stop with Ctrl-C
python3 tools/usb_trace.py vendor.pcapng --address DDD
sudo modprobe -r usbmon
```

Each line is one completed transfer: `CTRL IN/OUT` with request, value and
data (`status=-32` marks a stall), `BULK OUT` payloads, and the start of
`BULK IN` data.

## `ghidra/`

Ghidra headless scripts used on the vendor Windows binaries
(`HTHardDll.dll`, `Scope.exe` of Hantek software 2.2.7) and on the FX2
code. Ghidra refuses project paths with a component starting with `.`.

```
G=/path/to/work; S=$PWD/tools/ghidra
analyzeHeadless $G hthard -import HTHardDll.dll -scriptPath $S \
    -postScript DecompileExports.java '^dso' $G/dso.c
analyzeHeadless $G hthard -process HTHardDll.dll -noanalysis -readOnly -scriptPath $S \
    -postScript DecompileAt.java 10007140,10005bc0 $G/functions.c
analyzeHeadless $G scope -import Scope.exe -scriptPath $S \
    -postScript CallersOf.java dsoHTSetPulseTriger,dsoReadFlash $G/callers.c
analyzeHeadless $G fx2 -import firmware/fx2-code.bin -processor 8051:BE:16:default \
    -loader BinaryLoader -scriptPath $S -postScript DecompAt8051.java 054e $G/fx2.c
```

- `DecompileExports.java <regex> <out>`: decompiles every function whose
  name matches.
- `DecompileAt.java <addr,...> <out>`: decompiles the functions containing
  the addresses.
- `CallersOf.java <symbol,...> <out>`: decompiles every function that
  calls an imported symbol (directly or through its thunk).
- `DecompAt8051.java <addr,...> <out>`: disassembles a raw 8051 image at
  the addresses and prints the instructions and pseudocode.

x87 floating-point arguments are invisible in Ghidra's pseudocode of these
DLLs (`__ftol()` without operands); read the disassembly (`objdump -d -M
intel`) for those.

## Other tools

- `backup/tools/`: EEPROM dump and calibration restore, SPI flash dump.
- `harness/`: runs Hantek's Android SDK to record reference traffic.
- `minipro` (TL866II Plus) for the raw EEPROM image; see `backup/README.md`.
