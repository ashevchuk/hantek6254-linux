"""Command encoding for the Hantek 6254BD, ported from the vendor Android SDK.

Pure functions, no USB access. The SDK does part of its arithmetic in Java
float and short; those steps are reproduced bit for bit (f32, java_short),
because the device receives the rounded results.
"""

import struct
from dataclasses import dataclass, field

CHANNELS = 4
DEFAULT_DEPTH = 4096
RING_BUFFER_BYTES = 0x10000  # shared by the interleaved channels (HTHardDll FUN_10001460)
DEPTH_STEP = 512  # record lengths are whole USB packets
FPGA_NEW_PROTOCOL = 0xB002
TIMEBASE_500NS = 7  # the fastest timebases (<= this) run in 1- or 2-channel ADC modes

CAL_OFFSET_LEN = 577  # EEPROM 0x1600
CAL_OFFSET_VALID = 0xFBCF
CAL_GAIN_LEN = 289  # EEPROM 0x1B00
CAL_GAIN_VALID = 0xFACF
CAL_GAIN_UNITY = 1024
CAL_GAIN_MAX_DEVIATION = 180

ADC_CENTER = 128

# TimeBase enum of the SDK: Tdiv2ns .. Tdiv1000s.
TIMEBASES = ["2ns", "5ns", "10ns", "20ns", "50ns", "100ns", "200ns", "500ns", "1us", "2us",
             "5us", "10us", "20us", "50us", "100us", "200us", "500us", "1ms", "2ms", "5ms",
             "10ms", "20ms", "50ms", "100ms", "200ms", "500ms", "1s", "2s", "5s", "10s",
             "20s", "50s", "100s", "200s", "500s", "1000s"]
# VoltsPerDivision enum of the SDK.
VDIVS = ["2mV", "5mV", "10mV", "20mV", "50mV", "100mV", "200mV", "500mV", "1V", "2V", "5V", "10V"]
COUPLINGS = ["DC", "AC", "GND"]
SLOPES = ["rising", "falling"]


def f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", x))[0]


def java_int(x: float) -> int:
    """Java float/double to int conversion: truncation toward zero."""
    return int(x)


def java_short(x: int) -> int:
    return ((int(x) + 0x8000) & 0xFFFF) - 0x8000


def le(value: int, size: int) -> bytes:
    return (value & ((1 << (8 * size)) - 1)).to_bytes(size, "little")


@dataclass
class Settings:
    enabled: list = field(default_factory=lambda: [True, False, False, False])
    vdiv: list = field(default_factory=lambda: [8] * CHANNELS)  # VDIVS index
    coupling: list = field(default_factory=lambda: [0] * CHANNELS)  # COUPLINGS index
    level: list = field(default_factory=lambda: [192, 160, 96, 64])  # zero level, ADC code
    timebase: int = 17  # TIMEBASES index
    auto_sweep: bool = True
    slope: int = 0  # SLOPES index
    trigger_source: int = 0
    trigger_level: int = 128  # ADC code
    trigger_position: int = 50  # percent of the record before the trigger
    depth: int = DEFAULT_DEPTH
    roll: bool = False
    peak_detect: bool = False
    pulse_width_ns: int = 0  # 0 selects the edge trigger
    pulse_condition: int = 0  # PULSE_CONDITIONS index
    pulse_positive: bool = True
    bandwidth_limit: list = field(default_factory=lambda: [False] * CHANNELS)
    divider: int = 0  # sample clock divider D; 0 takes it from the timebase

    @property
    def mask(self) -> int:
        return sum(1 << ch for ch in range(CHANNELS) if self.enabled[ch])


def sampling_mode(mask: int, timebase: int) -> int:
    """How many ADC cores interleave per channel group: 1, 2 or 4 (0 if no channel)."""
    count = bin(mask & 0xF).count("1")
    if count >= 3:
        return 4
    if count == 2:
        return 2 if timebase <= TIMEBASE_500NS else 4
    if count == 1:
        if timebase < TIMEBASE_500NS:
            return 1
        return 2 if timebase == TIMEBASE_500NS else 4
    return 0


SAMPLE_CLOCK = 125e6
TICKS_PER_CLOCK = 8  # the window command counts 1 ns ticks
DIVIDED_TIMEBASE = 9  # 2 us/div: the fastest timebase that only divides the clock
MAX_DIVIDER = 0xFFFFFFFF


def effective_divider(divider: int) -> float:
    """The FPGA divides by 2.5 for register value 1 (D = 2), else by D."""
    return 2.5 if divider == 2 else float(divider)


def divider_for_rate(rate: float) -> int:
    """Divider D whose rate is closest to the requested one (at most 125 MSa/s)."""
    approx = max(1, min(MAX_DIVIDER, round(SAMPLE_CLOCK / rate)))
    candidates = {1, 2, 3, approx - 1, approx, approx + 1} - {0}
    return min(candidates, key=lambda d: abs(SAMPLE_CLOCK / effective_divider(d) - rate))


def effective_timebase(s) -> int:
    """Timebase index the mode and routing tables use; a divider acts as 2 us/div or slower."""
    return DIVIDED_TIMEBASE if s.divider else s.timebase


def capture_rate(s) -> float:
    if s.divider:
        return SAMPLE_CLOCK / effective_divider(s.divider)
    return sample_rate(s.timebase, sampling_mode(s.mask, s.timebase))


def capture_scale(s, mode: int) -> float:
    if s.divider:
        return TICKS_PER_CLOCK * effective_divider(s.divider)
    return _timebase_scale(s.timebase, mode)


def sample_rate(timebase: int, mode: int) -> float:
    """Samples per second per channel, as the SDK reports it."""
    if timebase <= TIMEBASE_500NS:
        if timebase == TIMEBASE_500NS:
            return 2.5e8 if mode == 4 else 5.0e8
        return {4: 2.5e8, 2: 5.0e8}.get(mode, 1.0e9)
    step = timebase + 1
    mantissa = 1 if step % 3 == 0 else (2 if step % 3 == 1 else 5)
    return 2.5e11 / (mantissa * 10.0 ** (step // 3))


def sanitize_offsets(cal: list) -> list:
    """Replace a missing offset table with the SDK's defaults (q.open)."""
    cal = list(cal)
    if cal[576] == CAL_OFFSET_VALID:
        return cal
    defaults = [16602, -5425 & 0xFFFF, 17528, -6335 & 0xFFFF, 17710, -6636 & 0xFFFF]
    for i in range(576):
        if (i % 144) // 12 in (5, 8, 11):
            j = (i % 144) % 12
            cal[i] = defaults[j] if j < len(defaults) else 0
    return cal


def decode_gains(raw: bytes) -> list:
    """Plain little-endian decode of the 0x1B00 table (full gain calibration)."""
    return [int.from_bytes(raw[2 * i:2 * i + 2], "little") for i in range(len(raw) // 2)]


def decode_gains_like_sdk(raw: bytes) -> list:
    """Decode the 0x1B00 table exactly as the SDK does (v.b(short[], int)).

    The SDK computes `lo & (0xFF + (hi << 8))` with `lo` a signed Java byte
    instead of `lo + (hi << 8)`. Values whose low byte is >= 0x80 decode
    correctly; the others lose their high byte, look implausible and are reset
    to unity gain by sanitize_gains(). The Android app drives the device so.
    """
    out = []
    for i in range(len(raw) // 2):
        lo, hi = raw[2 * i], raw[2 * i + 1]
        lo_signed = lo - 0x100 if lo >= 0x80 else lo
        out.append((lo_signed & (0xFF + (hi << 8))) & 0xFFFF)
    return out


def sanitize_gains(cal: list) -> list:
    """Replace a missing or implausible gain table as the SDK does (q.open)."""
    cal = list(cal)
    if cal[-1] != CAL_GAIN_VALID:
        return [CAL_GAIN_UNITY] * (len(cal) - 1) + [cal[-1]]
    for i in range(len(cal) - 1):
        if abs(java_short(cal[i]) - CAL_GAIN_UNITY) > CAL_GAIN_MAX_DEVIATION:
            cal[i] = CAL_GAIN_UNITY
    return cal


def cmd_mode(fpga_version: int, flags: int = 3) -> bytes:
    if fpga_version >= FPGA_NEW_PROTOCOL:
        return bytes([0x0B, 0, 0, 0xE1, 0xF5, 0x05]) + le(flags, 2)
    return bytes([0x0B, 0, 0, 0xE1, 0xF5, 0x05])


def _adc_trim(factor: float) -> int:
    return int(min(max((1.0 - factor) / 0.003 + 32.0 + 0.5, 0.0), 63.0))


def cmd_adc_trim(pcb_number: int, mode: int) -> bytes:
    if pcb_number == 105:
        trims = (0, 10, 55)
    elif pcb_number == 106:
        trims = (_adc_trim(1.1), _adc_trim(1.08), _adc_trim(0.95))
    else:
        trims = (25, 48, 63)
    value = trims[2] if mode == 4 else trims[1] if mode == 2 else trims[0]
    return bytes([0x08, 0, 0, value & 0xFF, 0, 0x55, 0x04, 0])


def pcb_number(pcb_version: bytes) -> int:
    """Digits of the 6-byte PCB version field read right to left, as the SDK does."""
    number, power = 0, 0
    for byte in reversed(pcb_version[:6]):
        digit = byte - 0x30
        if 0 <= digit <= 9:
            number += digit * 10 ** power
            power += 1
    return number


def _timebase_scale(timebase: int, mode: int) -> float:
    if timebase <= TIMEBASE_500NS:
        return float(mode)
    table = {8: 4.0, 9: 8.0}
    if timebase in table:
        return table[timebase]
    if 10 <= timebase <= 35:
        step = timebase - 10
        return (2.0, 4.0, 8.0)[step % 3] * 10.0 ** (step // 3 + 1)
    return 1.0


def _fpga_delay(fpga_version: int) -> int:
    return 246 if fpga_version & 0xFFFF in (0xA00A, 0xA00B) else 230


def cmd_window(s: Settings, fpga_version: int, mode: int) -> bytes:
    scale = capture_scale(s, mode)
    depth = min(s.depth, 65536)
    pre = java_int(f32(f32(float(s.trigger_position * depth)) / f32(100.0)))
    post = depth - pre + 8
    pre_total = pre + 100
    start = java_int((pre_total * scale + _fpga_delay(fpga_version)) / 8.0)
    length = java_int(post * scale / 8.0)
    # The SDK's round-up branch compares a value with itself and never fires.
    return bytes([0x10, 0]) + le(start, 6) + le(length, 6)


_GAIN_CODES = [13, 10, 7, 5, 2, 0, 5, 2, 0, 5, 2, 0]
_SINGLE_CHANNEL_SELECT = {1: 4112, 2: 2056, 4: 1028, 8: 514}
_TWO_OF_FOUR_SELECT = {1: (4112, 2056), 2: (1028, 2056), 4: (1028, 514), 8: (4112, 514)}
_PAIR_SELECT = {3: (4112, 2056), 5: (4112, 1028), 6: (2056, 1028), 9: (4112, 514),
                10: (2056, 514), 12: (1028, 514)}


def _nibbles(code: int) -> int:
    code &= 0xF
    return code << 12 | code << 8 | code << 4 | code


def cmd_adc_setup(s: Settings, timebase: int) -> list:
    """HMCAD1511 register writes for channel routing, clock and gain (v.b(s, int))."""
    codes = [_GAIN_CODES[v] if 0 <= v < len(_GAIN_CODES) else 0 for v in s.vdiv]
    mask = s.mask
    count = bin(mask).count("1")
    quad = (4, 516, 2064, 516,
            (codes[3] & 15) << 12 | (codes[2] & 15) << 8 | (codes[1] & 15) << 4 | codes[0] & 15)
    if count in (3, 4) or (count == 1 and timebase > TIMEBASE_500NS) or (count == 2 and timebase > TIMEBASE_500NS):
        mode, j3, j, j2, j4 = quad
    elif count == 1 and timebase == TIMEBASE_500NS:
        mode, j3 = 2, 258
        ch = max(c for c in range(CHANNELS) if s.enabled[c])
        j4 = _nibbles(codes[ch])
        j, j2 = _TWO_OF_FOUR_SELECT.get(mask, (0, 0))
    elif count == 1:
        mode, j3 = 1, 1
        ch = max(c for c in range(CHANNELS) if s.enabled[c])
        j4 = _nibbles(codes[ch])
        j = j2 = _SINGLE_CHANNEL_SELECT.get(mask, 0)
    elif count == 2:
        mode, j3 = 2, 258
        first = min(c for c in range(CHANNELS) if s.enabled[c])
        last = max(c for c in range(CHANNELS) if s.enabled[c])
        j4 = (codes[last] & 15) << 12 | (codes[last] & 15) << 8 | (codes[first] & 15) << 4 | codes[first] & 15
        j, j2 = _PAIR_SELECT.get(mask, (0, 0))
    else:
        return []
    out = [
        bytes([0x08, 0, 0, j & 0xFF, (j >> 8) & 0xFF, 0x3A, 0x04, 0]),
        bytes([0x08, 0, 0, j2 & 0xFF, (j2 >> 8) & 0xFF, 0x3B, 0x04, 0]),
        bytes([0x08, 0, 0, 0, 0, 0x0F, 0x04, 0]),
        bytes([0x08, 0, 0, j3 & 0xFF, (j3 >> 8) & 0xFF, 0x31, 0x04, 0]),
    ]
    if mode == 4:
        out.append(bytes([0x08, 0, 0, j4 & 0xFF, (j4 >> 8) & 0xFF, 0x2A, 0x04, 0]))
    else:
        out.append(bytes([0x08, 0, 0, ((j4 & 15) | ((j4 >> 8) & 240)) & 0xFF, j4 & 15, 0x2B, 0x04, 0]))
    return out


_DIVIDERS = {10: 2, 11: 5, 12: 10, 13: 25, 14: 50, 15: 100, 16: 250, 17: 500, 18: 1000,
             19: 2500, 20: 5000, 21: 10000, 22: 25000, 23: 50000, 24: 100000, 25: 250000,
             26: 500000, 27: 1000000, 28: 2500000, 29: 5000000, 30: 10000000, 31: 25000000,
             32: 50000000, 33: 100000000, 34: 250000000, 35: 500000000, 36: 500000000}


def cmd_divider(s) -> bytes:
    divider = s.divider or _DIVIDERS.get(s.timebase, 1)
    return bytes([0x0F, 0]) + le(divider - 1, 4)


def cmd_frontend(s: Settings) -> list:
    """Relay and attenuator settings of the analog inputs (v.a(s, int))."""
    values = []
    for ch in range(CHANNELS):
        dc = 1 if s.coupling[ch] == 0 else 0
        high_range = 1 if s.vdiv[ch] > 8 else 0
        mid_range = 1 if s.vdiv[ch] > 5 else 0
        # Bit 7 limits the bandwidth (libhantek6xx4, Windows bCHBWLimit); the SDK leaves it 0.
        bw = 1 if s.bandwidth_limit[ch] else 0
        values.append(bw << 7 | high_range << 6 | (1 - high_range) << 5 | mid_range << 4
                      | (1 - mid_range) << 3 | dc << 2 | 1 << 1)
    first = bytes([0x08, 0, *values, 1, 0])
    second = bytes([0x08, 0, *(v & 0x86 for v in values), 1, 1])
    return [first, second]


PEAK_DETECT_BIT = 0x40


def cmd_channel_select(s: Settings, mode: int) -> bytes:
    mask, tb, src = s.mask, effective_timebase(s), s.trigger_source
    count = bin(mask).count("1")
    if count == 1:
        i7 = 0 if tb <= 6 else 1 if tb == 7 else 2 if tb == 8 else 3
        i8 = 3 - i7
    elif count == 2:
        i7 = 0 if tb <= 7 else 1 if tb == 8 else 2
        i8 = 2 - i7
    elif count in (3, 4):
        i7 = 0 if tb <= 8 else 1
        i8 = 1 - i7
    else:
        i7 = i8 = 0
    source_disabled = 0 if (mask >> src) & 1 else 1
    if mode == 1:
        source_slot = 0
    elif mode == 2:
        if count == 1:
            source_slot = 0 if mask in (1, 4) else 1
        else:
            source_slot = 1 if (mask >> src) == 1 else 0
    elif mode in (3, 4):
        source_slot = src
    else:
        source_slot = 0
    i12 = 63 & (((mask & 15) << 2) | (i7 & 3))
    # Bit 6 enables peak detect; the Windows driver sets it (FUN_10008900 in
    # HTHardDll.dll), the Android SDK masks the byte to 6 bits.
    i12 |= PEAK_DETECT_BIT if s.peak_detect else 0
    return bytes([0x12, 0, i12 & 0xFF, (i12 >> 8) & 0xFF, i8 & 3, ((source_disabled << 2) | source_slot) & 0xFF])


_OFFSET_INTERPOLATION = {  # vdiv index -> (calibrated vdiv index, divisor)
    10: (11, 2.0), 9: (11, 5.0), 7: (8, 2.0), 6: (8, 5.0), 4: (5, 2.0),
    3: (5, 5.0), 2: (5, 10.0), 1: (5, 20.0), 0: (5, 50.0),
}


def cmd_channel_offset(cal: list, s: Settings, ch: int, mode: int) -> bytes:
    """DAC value that puts the channel's zero at its level code (v.a(short[], int, short, int, int))."""
    column = {4: 4, 2: 2}.get(mode, 0)
    vdiv, level = s.vdiv[ch], s.level[ch] & 0xFFFF

    def at(row: int, k: int) -> int:
        return cal[ch * 144 + row * 12 + column + k] & 0xFFFF

    if vdiv in _OFFSET_INTERPOLATION:
        row, divisor = _OFFSET_INTERPOLATION[vdiv]
        low, high = at(row, 0), at(row, 1)
        mid = java_short(java_int(f32(f32(float(low + high)) / f32(2.0)) + f32(0.5))) & 0xFFFF
        if vdiv == 3:
            half = java_short(java_int((high - mid) / 5.0 + 0.5)) & 0xFFFF
        else:
            half = java_short(java_int(f32(f32(f32(float(high - mid)) / f32(divisor)) + f32(0.5)))) & 0xFFFF
        high = java_short(mid + half) & 0xFFFF
        low = java_short(mid - half) & 0xFFFF
    else:
        low, high = at(vdiv, 0), at(vdiv, 1)
    span = f32(f32(float(high - low)) * f32(1.0))
    value = f32(f32(f32(span / f32(255.0)) * f32(float(level))) + f32(float(low)))
    return cmd_offset_dac(ch, java_short(java_int(value)))


def cmd_offset_dac(ch: int, dac: int) -> bytes:
    """Offset DAC value of one channel (v.b(int, int))."""
    code = 0 if ch == 0 else 1 << (ch - 1)
    return bytes([code, 0, dac & 0xFF, (dac >> 8) & 0xFF])


def _vdiv_class(vdiv: int) -> int:
    if 0 <= vdiv <= 5:
        return 5
    if 6 <= vdiv <= 8:
        return 7
    if 9 <= vdiv <= 11:
        return 9
    return vdiv


def cmd_gain_calibration(gains: list, s: Settings) -> bytes:
    """Per-ADC-core gain correction from EEPROM 0x1B00 (v.a(int, int, short[], int[], int[]))."""
    mask = s.mask
    mode = sampling_mode(mask, effective_timebase(s))
    if mode == 0:
        return b""
    cal = [0] * 4
    levels = [0] * 4

    def gain(ch: int, k: int) -> int:
        return java_short(gains[ch * 72 + _vdiv_class(s.vdiv[ch]) * 6 + k])

    if mode == 1:
        ch = next(c for c in range(CHANNELS) if s.enabled[c])
        cal = [gain(ch, 0)] * 4
        levels = [s.level[ch]] * 4
    elif mode == 2:
        enabled = [ch for ch in range(CHANNELS) if s.enabled[ch]]
        first = enabled[0]
        cal = [gain(first, 1)] * 4
        levels = [s.level[first]] * 4
        if len(enabled) > 1:
            levels[2] = levels[3] = s.level[enabled[1]]
    else:
        cal = [gain(ch, 2) for ch in range(CHANNELS)]
        levels = list(s.level)
    levels = [java_short(java_int(((lv & 0xFFFF) - ADC_CENTER) * 200.0 / 256.0 + 128.5)) for lv in levels]
    out = bytearray([0x1E, 0])
    for c in cal:
        out += le(c, 2)
    out += bytes(16)
    for k in range(4):
        if cal[k] != CAL_GAIN_UNITY:
            value = java_int((1.0 - (cal[k] & 0xFFFF) * 1.0 / 1024.0) * (levels[k] & 0xFFFF) * 1024.0 * 1.0 + 0.5)
            if value < 0:
                value += 33554432
            out[10 + 4 * k:14 + 4 * k] = le(value, 4)
    return bytes(out)


def cmd_trigger_level(level: int) -> bytes:
    center = java_short(java_int(f32(f32(f32(float((level & 0xFFFF) * 200)) / f32(256.0)) + f32(28.5))))
    upper = java_short(center + 4)
    lower = java_short(center - 4)
    upper = min(max(upper, 0), 228)
    lower = max(lower, 0)
    lower = 552 if lower > 228 else lower  # SDK quirk, kept for byte equality
    pair = bytes([upper & 0xFF, upper & 0xFF, lower & 0xFF, lower & 0xFF])
    return bytes([0x07, 0]) + pair * 4 + bytes([center & 0xFF]) * 8


def cmd_trigger_edge(slope: int, trigger_type: int = 0) -> bytes:
    return bytes([0x11, 0, trigger_type & 0xFF, slope & 0xFF, 1, 0])


def cmd_start(auto_sweep: bool, roll: bool = False) -> bytes:
    flags = (1 if auto_sweep else 0) | (2 if roll else 0)
    return bytes([0x03, 0, flags & 7, 0])


VDIV_VOLTS = [0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0]
CODES_PER_DIV = 31.0  # the SDK's Channel.toVoltage divides by 31, not 32
ADC_RAW_LOW, ADC_RAW_SPAN = 28, 200
CODE_MAX = 255


def code_from_raw(raw: int) -> int:
    """Map a raw ADC byte (screen window 28..228) to the SDK's 0..255 code."""
    code = java_short(java_int(256.0 * (raw - ADC_RAW_LOW) / ADC_RAW_SPAN + 0.5))
    return min(max(code, 0), CODE_MAX)


def volts_per_code(vdiv: int, probe: float = 1.0) -> float:
    return VDIV_VOLTS[vdiv] * probe / CODES_PER_DIV


def to_volts(code: int, level: int, vdiv: int, probe: float = 1.0) -> float:
    return (code - level) * volts_per_code(vdiv, probe)


STATUS_READY = 0x02
STATUS_TRIGGERED = 0x01
ADDRESS_WRAP = 65536


def cmd_status() -> bytes:
    return bytes([0x06, 0])


def cmd_pointer() -> bytes:
    return bytes([0x0D, 0])


def parse_pointer(reply: bytes) -> int:
    """Capture pointer: bytes 0-1 trigger address, 2-3 write address, 4 phase.

    The SDK (v.h) sums the low four bytes in a signed 32-bit int and drops
    the capture when the write address is 0x8000 or above; that happens on
    hardware, so the value is read unsigned here.
    """
    return int.from_bytes(reply[:5], "little")


def max_depth(mask: int) -> int:
    """Longest seamless record per channel.

    A record that fills the whole ring buffer starts with stale data (seen on
    hardware with 2 and 4 channels read); keeping one USB packet per channel
    free avoids it at every tested timebase.
    """
    _, n = read_layout(mask)
    return RING_BUFFER_BYTES // n - DEPTH_STEP if n else 0


def check_depth(s: Settings) -> None:
    limit = max_depth(s.mask)
    if s.depth % DEPTH_STEP or not DEPTH_STEP <= s.depth <= limit:
        raise ValueError(f"depth must be a multiple of {DEPTH_STEP} up to {limit} for these channels")


def read_layout(mask: int) -> tuple:
    """Channels in buffer order and the interleave factor (3 channels read as 4)."""
    enabled = [ch for ch in range(CHANNELS) if (mask >> ch) & 1]
    if len(enabled) == 3:
        return list(range(CHANNELS)), CHANNELS
    return enabled, len(enabled)


def start_address(s: Settings, pointer: int, fpga_version: int) -> int:
    """Buffer address of the first sample to read (v.a(short[]..., g), from bytecode)."""
    mode = sampling_mode(s.mask, effective_timebase(s))
    scale = capture_scale(s, mode)
    lag = java_int(_fpga_delay(fpga_version) / scale) if scale > 0 else 0
    fraction = 1.0 * s.trigger_position / 100.0
    write_pos = (pointer >> 16) & 0xFFFF
    phase = (pointer >> 32) & 0xFFFF
    _, n = read_layout(s.mask)
    # The Windows driver reads nReadDataLen samples, equal to the window depth here;
    # the Android SDK fixes both at 4096.
    samples = s.depth
    address = java_int(write_pos - n * ((1.0 - fraction) * s.depth + fraction * samples))
    if address < 0:
        address += ADDRESS_WRAP
    phase = (7 - phase) & 7
    correction = {1: phase & 7, 2: (phase & 3) - 4, 4: (phase & 1) - 6}.get(n, 0)
    address = address + correction * n - lag * n
    if address < 0:
        address += ADDRESS_WRAP
    return address


def cmd_read_address(address: int) -> bytes:
    return bytes([0x0E, 0, address & 0xFF, (address >> 8) & 0xFF])


def cmd_read(length: int) -> bytes:
    half = length // 2
    return bytes([0x05, 0, half & 0xFF, (half >> 8) & 0xFF])


def deinterleave(packets: list, n: int, samples: int) -> list:
    """Split raw packets into n channel arrays of 0..255 codes (v.a(short[][], int, long))."""
    out = [[0] * samples for _ in range(n)]
    for index, packet in enumerate(packets):
        per_channel = len(packet) // n
        for k in range(per_channel):
            position = index * per_channel + k
            if position >= samples:
                break
            for ch in range(n):
                out[ch][position] = code_from_raw(packet[n * k + ch])
    return out


ROLL_WRAP = 65535  # both vendor drivers wrap the roll read position at 0xFFFF, not 0x10000
ROLL_MAX_SAMPLES = DEFAULT_DEPTH  # samples per channel the SDK fetches per roll read
FIRST_ROLL_TIMEBASE = 25  # 500 ms/div; the SDK switches to roll mode from here


@dataclass
class RollState:
    last: int = 0  # buffer address up to which data has been read
    started: bool = False  # the first read only latches the write position


def roll_step(state: RollState, pointer: int, mask: int) -> tuple:
    """Plan one roll read from a pointer reply (v.b(short[]..., g)).

    Returns (address, samples per channel, channels read) or None when there
    is nothing to read; updates state.
    """
    _, n = read_layout(mask)
    write = (pointer >> 16) & 0xFFFF
    available = write - state.last if write >= state.last else write + ADDRESS_WRAP - state.last
    available -= available % n
    if available <= 1:
        return None
    if not state.started:
        state.started = True
        state.last = write
        return None
    if available > ROLL_MAX_SAMPLES * n:
        available = ROLL_MAX_SAMPLES * n
        write = state.last + available
        if write > ROLL_WRAP:
            write -= ROLL_WRAP
    odd = available % 2
    address = state.last
    count = available // n - odd
    state.last = write - odd
    return address, count, n


PULSE_TICK_NS = 8  # the Windows driver scales the width by 0.125
PULSE_TOLERANCE = (1.05, 0.95)  # upper and lower bound the driver sends with the width
TRIGGER_EDGE, TRIGGER_PULSE = 0, 1
# Codes of nPWCondition as observed on hardware with a GPS PPS pulse.
PULSE_CONDITIONS = ["eq", "ne", "gt", "lt"]
PULSE_MAX_NS = 0xFFFFFFFF * PULSE_TICK_NS // 105 * 100  # upper bound must fit 32 bits


def cmd_trigger_mode(trigger_type: int, slope_or_polarity: int, coupling: int = 1) -> bytes:
    """Command 0x11 as dsoHTSetTrigerMode builds it."""
    return bytes([0x11, 0, trigger_type & 0xFF, slope_or_polarity & 0xFF, coupling & 0xFF, 0])


def cmd_pulse_width(width_ns: int, condition: int) -> bytes:
    """Command 0x13 as dsoHTSetPulseTriger builds it."""
    base = int(width_ns * (1 / PULSE_TICK_NS))
    upper = int(base * PULSE_TOLERANCE[0])
    lower = int(base * PULSE_TOLERANCE[1])
    return bytes([0x13, 0]) + le(base, 4) + le(upper, 4) + le(lower, 4) + bytes([(condition << 1) & 0xFF, 0])
