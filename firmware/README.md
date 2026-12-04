# Firmware of the Hantek 6254BD

The scope runs two pieces of vendor firmware, both stored on the board
and both loaded without help from the host:

| Chip | Content | Image in this repository |
|---|---|---|
| 24LC64 I2C EEPROM | Cypress FX2 (CY7C68013A) firmware in C2 boot format, plus device info and calibration | `backup/raw/24lc64.bin` (factory), `backup/raw/24lc64-current.bin` (current) |
| MX25L4006E SPI flash, 512 KB | Xilinx Spartan-6 (XC6SLX16) bitstream | `backup/raw/mx25l4006e.bin` |

`fx2-code.bin` here is the FX2 firmware extracted from the EEPROM image:
the 8051 code space 0x0000-0x13DB (5084 bytes), as the FX2 loads it.

```
python3 tools/fx2_firmware.py backup/raw/24lc64.bin -o firmware/fx2-code.bin
```

The same tool lists the vendor requests the firmware handles:

| Request | Direction | Handler | Use |
|---|---|---|---|
| `0xA2` | IN / OUT | 0x01C7 | EEPROM read / write |
| `0xB2` | IN | 0x016B | USB speed |
| `0xB3` | OUT | 0x0187 | command begin (before each bulk command) |
| `0xE0` | OUT | 0x0357 | data to an address given in `wValue` (not used by any tool here) |
| `0xE3` | IN | 0x03C6 | id date |
| `0xE4` | OUT | 0x05E1 | data to an address given in `wValue` (not used by any tool here) |
| `0xF0` | OUT | 0x04A8 | SPI flash write (never sent by these tools) |
| `0xF1` | IN | 0x054E | SPI flash read |

Every other request stalls; the vendor software still sends `0xEA` and
`0xED`, which therefore fail on this firmware. How the list is derived and
what the `0xF1` handler does is in `docs/reverse-engineering.md`.

The FX2 firmware of this unit (serial 64D00335, made 2016) is identical to
that of another 6254BD (serial 64D03491, made 2018).

Both images are Hantek's work and are not covered by the repository
license.
