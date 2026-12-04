# EEPROM backup and calibration restore

Dumps of the 24LC64 I2C EEPROM of one Hantek 6254BD (serial `64D00335`,
FPGA version 0xD001, PCB V1.06) and tools to dump and restore it. The
calibration tables are specific to that unit; on another unit, use the
tools to make your own backup instead of restoring these files.

## Content

```
data/                    current state, after the vendor self-calibration of 2026-12-04
data-factory-2016/       factory state, dumped before that self-calibration
  info_1580.bin          71 B    device identification (ASCII)
  id_15f0.bin            4 B     BCD date
  calibration_1600.bin   1154 B  channel offset table, 577 x uint16 LE
  unknown_1b00.bin       1024 B  channel gain table, 289 x uint16 LE, then 0xFF
  SHA256SUMS
raw/
  24lc64.bin             8 KB    whole EEPROM, read with a programmer (factory state)
  24lc64-current.bin     8 KB    whole EEPROM, saved by Hantek's Windows software (current state)
  mx25l4006e.bin         512 KB  SPI flash with the FPGA bitstream, read over USB
  SHA256SUMS
tools/
  hantek_usb.py                  vendor control transfers through usbfs
  dump_eeprom.py                 read all blocks (IN requests only)
  restore_calibration.py         compare and restore the offset table
  dump_flash.py                  read the SPI flash over USB (request 0xF1 IN only)
```

The two `data` sets differ only in 72 values of `calibration_1600.bin` (the
reference rows of each channel); the other blocks are identical.

Check a backup:

```
cd data && sha256sum -c SHA256SUMS
```

## Blocks

| Block | Request | Address (`wValue`) | Content |
|---|---|---|---|
| info | `0xA2` IN | `0x1580` | `DSO`, `6000`, `V1.06`, `D1.00`, serial string with production dates |
| id | `0xE3` IN | `0x15F0` | `20 16 05 31`, a BCD date |
| offsets | `0xA2` IN | `0x1600` | offset DAC calibration per channel, ADC mode and range; last value `0xFBCF` marks a valid table |
| gains | `0xA2` IN | `0x1B00` | gain correction per channel and ADC core; value 1024 means none; last value `0xFACF` marks a valid table |

Request codes and addresses come from Hantek's Android SDK and were
confirmed against the raw image: every USB block matches the chip contents
at the same address.

## Requirements

- Linux, Python 3, standard library only.
- Write access to the device node (usbfs requires it even for reads):
  `sudo` or the udev rule from the repository root.
- Run the scripts from this directory as `python3 tools/<script>.py`; they
  import `hantek_usb.py` from their own folder.

## Dump

```
sudo python3 tools/dump_eeprom.py /path/to/new/folder
```

The folder must not exist. Only vendor IN requests are sent
(`bmRequestType 0xC0`), so the dump cannot change the device. A block that
is all `0xFF` or all `0x00` is flagged as `WARNING`: that indicates a
failed read, not an empty memory.

## Restore the offset table

Use this after a failed or unwanted self-calibration: zero levels that are
off on all ranges are the symptom.

1. Compare the device with a backup (writes nothing):
   ```
   sudo python3 tools/restore_calibration.py data
   ```
   It prints how many of the 577 values differ.
2. Write:
   ```
   sudo python3 tools/restore_calibration.py data --write
   ```
   The script:
   - refuses an image that does not match `SHA256SUMS` or is not 1154 bytes;
   - saves the current device table to `data/calibration_1600.before-restore.bin`
     and stops if that file already exists;
   - writes the image with request `0xA2` OUT at `0x1600`, as the SDK does;
   - reads the table back and exits with `VERIFY FAILED` on any difference.

The SDK adds 5 to each value when it saves its own self-calibration result;
that belongs to its calibration algorithm. The restore writes the backup
byte for byte, because the backup already holds the stored values.

The write path was tested on hardware with a round trip: a table from
`calibrate` was written with `--image`, read back, and used by the capture
tool; then `data` was restored, after which a full dump matched
`data/SHA256SUMS`.

Pass `data-factory-2016` instead of `data` to go back to the factory table.
Move `data/calibration_1600.before-restore.bin` out of the backup folder
after a restore; the next restore refuses to run while it exists.

## Write a table from `calibrate`

```
sudo python3 tools/restore_calibration.py --image /path/to/cal.bin          # compare only
sudo python3 tools/restore_calibration.py --image /path/to/cal.bin --write
```

The image must be 1154 bytes and end with the marker `0xFBCF`; it already
holds the stored values (the +5 included). The current device table is
saved next to the image as `<image>.before-write.bin` first, and the write
is verified by reading it back.

## Raw images

`raw/24lc64.bin` is the whole 24LC64, read three times with a TL866II Plus
(`minipro -p 24LC64 -r`) from the desoldered chip; the reads were
identical. It holds the factory offset table, since it was taken before
the self-calibration.

`raw/24lc64-current.bin` is the backup Hantek's Windows software 2.2.7
writes to `Backup/<serial>.iic` over USB. Its firmware area is identical to
`24lc64.bin`, and its calibration blocks equal `data/`: it is the whole chip
in its current state.

- `0x0000-0x13FD`: FX2 firmware in `0xC2` boot format (VID:PID
  `04b5:6cde`); the FX2 loads it from the EEPROM at power-up. This is
  Hantek's firmware and is not covered by the repository license.
- `0x1580`, `0x15F0`, `0x1600`, `0x1B00`: the blocks above.

Restoring the whole chip (destroys its contents; chip desoldered, or the
scope unpowered with the programmer clipped on):

```
minipro -p 24LC64 -w raw/24lc64.bin
minipro -p 24LC64 -r check.bin && cmp check.bin raw/24lc64.bin
```

Writing `raw/24lc64-current.bin` instead restores the current state in one
step. Writing `24lc64.bin` brings back the factory offset table; restore
the current one afterwards with `restore_calibration.py data --write`.
This write path has not been exercised either.

A clip on the soldered chip shares the I2C bus with the FX2, which reads
the EEPROM as bus master at power-up and can corrupt the transfer; a
desoldered chip is safer.

`raw/mx25l4006e.bin` is the SPI flash (Macronix MX25L4006E) with the FPGA
bitstream (sync word `AA 99 55 66` at 0x10, data up to 0x70A13, then
0xFF). It was read over USB with `tools/dump_flash.py`, which sends the
request Hantek's `dsoReadFlash` uses (`0xF1` IN, 8192 x 64 bytes). The FX2
handler issues Write Enable and Read to the flash for each chunk; there is
no erase or program command on that path. The flash address lives in FX2
RAM, starts at 0 after power-up and advances with each read, so the dump
must be the first thing after powering the scope on; afterwards the FX2
keeps driving the SPI lines, so power-cycle the scope. Two dumps with a
power cycle between them were identical, and every 4 KB block on which at
least three earlier programmer reads agreed (66 blocks) matches byte for
byte. Those programmer reads, through a SOP8 adapter on a TL866II Plus,
were otherwise unusable (25-40 % of bytes differed between reads, from
clock glitches at the adapter).

The FX2 firmware handles vendor requests `A2 B3 E0 E3 E4 F0 F1 B2` only
(from its dispatch code); `F0` writes the flash and is never sent by
these tools.

A second 6254BD (serial 64D03491, made 2018-11-19, dumped by another
person in 2019) has an FX2 firmware area identical to this unit's
(64D00335, 2016-06-12), the same PCB version V1.06 and the same id date,
so the firmware in the raw images is not unit-specific.

## Hardware (from the sigrok wiki and the board)

Cypress CY7C68013A (FX2), Xilinx Spartan-6 XC6SLX16, ADC HMCAD1511, SPI
flash MX25L4006E (FPGA bitstream), I2C EEPROM 24LC64 (FX2 firmware and
calibration). Endpoints: bulk `0x02` OUT, `0x86` IN.
