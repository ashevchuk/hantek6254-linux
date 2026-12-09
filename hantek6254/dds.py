"""Signal generator (DDS) commands of the Hantek 6254BD.

Pure functions, no USB access. Encodings come from HTHardDll.dll (dds*,
dsoGetDDSCali) and are checked against USB traffic of the vendor's
Scope.exe in tests/vectors/dds. Only FPGA versions from 0xC000 are covered.
The DLL computes in x87 floating point and converts with truncation; the
constants it uses in single precision are kept as f32 here.
"""

import math
import random
from dataclasses import dataclass

from protocol import f32, le

MIN_FPGA = 0xC000

CMD_OUTPUT = 0x30
CMD_DIVIDER = 0x31  # 6 bytes: arbitrary-mode clock divider; 8 bytes: modulation frequency
CMD_SAMPLES = 0x32
CMD_LENGTH = 0x33
CMD_MODE = 0x34
CMD_CARRIER = 0x35

FLAG_DDS = 0x01
FLAG_EXTERNAL = 0x02  # modulation from a scope input instead of the internal oscillator
FLAG_BURST = 0x04
FLAG_AM = 0x08
FLAG_FM = 0x10
FLAG_TRIGGER = 0x40
ARBITRARY_MODE = 0x00

FREQUENCY_SCALE = 1408062.41402888  # frequency word per Hz: 2^48 / 199.902 MHz
FREQUENCY_BITS = 48
FULL_SCALE_MV = 3500
AMPLITUDE_FULL_SCALE = 2048
INV_FULL_SCALE_F32 = f32(1 / 3500)  # the DLL scales the amplitude with this single-precision constant
OFFSET_ZERO = 1 << 22
AM_SCALE = f32(2097152.0)
AM_DEPTH_SCALE = f32(1023.5)
FM_INDEX_SCALE = 2048.0
DEFAULT_AM_DEPTH = 0.5  # Scope.exe sends it also when nothing is modulated
CARRIER_LEN = 28
CARRIER_MARKER = 26  # byte set to 1 in every carrier command

WAVE_POINTS = 4096
CODE_MID = 2048
CODE_MAX = 4095
CODE_SCALE = 2047
BLOCK_SAMPLES = 250
U16 = 0xFFFF

ARB_CLOCK = 200e6
ARB_MAX_POINTS = 2048
ARB_SINGLE_PERIOD_LIMIT = 200e3  # above it the DLL packs several periods into the table
ARB_DIVIDER_SCALE = ARB_CLOCK / ARB_MAX_POINTS

CAL_ADDR = 0x15E0
CAL_WORDS = 4
CAL_WORD = 1
CAL_DIVISOR = 1024
CAL_LOW, CAL_HIGH = f32(0.8), f32(1.2)

# The trigger flag must stay set for a while: cleared at once (about 1 ms later)
# no burst starts; 1 ms works on the tested unit, Scope.exe holds it about 12 ms.
TRIGGER_HOLD_S = 0.01

EXPONENT_RATE = 5.0
SHAPES = ["sine", "square", "ramp", "trapezoid", "exponent", "noise", "gauss"]


def calibration(raw: bytes) -> float:
    """Amplitude correction from EEPROM 0x15E0 (dsoGetDDSCali)."""
    if len(raw) < 2 * (CAL_WORD + 1):
        raise ValueError(f"DDS calibration block too short: {raw.hex()}")
    value = int.from_bytes(raw[2 * CAL_WORD:2 * CAL_WORD + 2], "little") / CAL_DIVISOR
    return 1.0 if value >= CAL_HIGH or value <= CAL_LOW else f32(value)


def cmd_output(on: bool) -> bytes:
    return bytes([CMD_OUTPUT, 0, 0 if on else 1, 0])


def cmd_mode(flags: int, source: int = 0) -> bytes:
    if flags & FLAG_AM and flags & FLAG_FM:
        raise ValueError("AM and FM exclude each other")
    return bytes([CMD_MODE, 0, flags, source])


def _frequency_word(frequency: float) -> bytes:
    if frequency < 0:
        raise ValueError(f"negative frequency {frequency}")
    return le(int(frequency * FREQUENCY_SCALE), FREQUENCY_BITS // 8)


@dataclass
class Carrier:
    frequency: float  # Hz
    amplitude_mv: int  # peak, at most 3500
    offset_mv: int = 0  # -3500..3500
    cycles: int = 0  # burst length; 0 or 1 is one cycle
    am_depth: float = DEFAULT_AM_DEPTH  # 0..1
    fm_index: float = None  # FM deviation / modulation frequency; None selects the AM fields


def offset_command_mv(offset_mv: float, cal: float) -> int:
    """Offset to put in Carrier for a wanted output offset.

    cal is the gain of the whole output stage (measured: 1 V offset gave 1.10 V
    with cal 0.919), but the DLL applies it only to the amplitude; Scope.exe
    output offsets are therefore 1/cal too large.
    """
    return round(offset_mv * cal)


def cmd_carrier(c: Carrier, cal: float) -> bytes:
    """ddsSetFAOC."""
    amplitude = min(int(c.amplitude_mv), FULL_SCALE_MV)
    offset = max(-FULL_SCALE_MV, min(int(c.offset_mv), FULL_SCALE_MV))
    if c.fm_index is None:
        depth = f32(c.am_depth)
        am_word = int((2.0 - depth) * AM_SCALE)
        depth_word = int(depth * AM_DEPTH_SCALE)
    else:
        am_word = 0
        depth_word = int(c.fm_index * FM_INDEX_SCALE)
        if not 0 <= depth_word <= U16:
            raise ValueError(f"FM index {c.fm_index} out of range 0..{U16 / FM_INDEX_SCALE:g}")
    cmd = bytearray(CARRIER_LEN)
    cmd[0] = CMD_CARRIER
    cmd[2:8] = _frequency_word(c.frequency)
    cmd[8:12] = le(int((1 - offset * (1 / FULL_SCALE_MV)) * OFFSET_ZERO), 4)
    cmd[12:14] = le(int(amplitude * AMPLITUDE_FULL_SCALE * cal * INV_FULL_SCALE_F32), 2)
    cmd[14:16] = le(max(int(c.cycles) - 1, 0), 2)
    cmd[16:20] = le(am_word, 4)
    cmd[20:22] = le(depth_word, 2)
    cmd[CARRIER_MARKER] = 1
    return bytes(cmd)


def cmd_modulation_frequency(frequency: float) -> bytes:
    """ddsSetAMFMFreq."""
    return bytes([CMD_DIVIDER, 0]) + _frequency_word(frequency)


def cmd_arb_divider(divider: int) -> bytes:
    return bytes([CMD_DIVIDER, 0]) + le(divider, 4)


def cmd_waveform(samples: list) -> list:
    """Length command and sample blocks (ddsDownload); samples are wire values."""
    if not 0 < len(samples) <= WAVE_POINTS:
        raise ValueError(f"waveform of {len(samples)} samples, expected 1..{WAVE_POINTS}")
    cmds = [bytes([CMD_LENGTH, 0]) + le(len(samples) - 1, 2)]
    for start in range(0, len(samples), BLOCK_SAMPLES):
        block = samples[start:start + BLOCK_SAMPLES]
        cmds.append(bytes([CMD_SAMPLES, len(block)]) + b"".join(le(s, 2) for s in block))
    return cmds


def code(y: float) -> int:
    """Waveform code of a shape value y in -1..1, as Scope.exe computes it."""
    return min(CODE_MAX, max(0, int(CODE_MID - CODE_SCALE * y)))


def dds_samples(codes: list) -> list:
    return [(c - CODE_MID) & U16 for c in codes]


def arb_samples(codes: list, cal: float) -> list:
    return [max(int((c - CODE_MID) * cal) + CODE_MID, 0) for c in codes]


def arb_clock(frequency: float) -> tuple:
    """(divider, points, periods) of the arbitrary mode, as ddsSetFrequency computes them."""
    if frequency <= 0:
        raise ValueError(f"frequency must be positive, got {frequency}")
    period = 1.0 / frequency
    if frequency <= ARB_SINGLE_PERIOD_LIMIT:
        divider = int(period * ARB_DIVIDER_SCALE)
        if divider:
            return divider, min(int(ARB_CLOCK * period / divider), ARB_MAX_POINTS), 1
    period_samples = ARB_CLOCK / frequency
    periods = 1
    while (periods + 1) * period_samples <= ARB_MAX_POINTS:
        periods += 1
    return 0, min(int(periods * period_samples), ARB_MAX_POINTS), periods


@dataclass
class Shape:
    name: str = "sine"
    phase: float = 0.0  # fraction of a period
    duty: float = 0.5  # square and ramp
    rise: float = 0.2  # trapezoid, fractions of a period
    high: float = 0.4
    fall: float = 0.2
    exponent_rise: bool = True


def _shape_value(s: Shape, u: float, rng: random.Random) -> float:
    if s.name == "sine":
        return math.sin(2 * math.pi * u)
    if s.name == "square":
        return 1.0 if u < s.duty else -1.0
    if s.name == "ramp":
        return 2 * u / s.duty - 1 if u < s.duty else 1 - 2 * (u - s.duty) / (1 - s.duty)
    if s.name == "trapezoid":
        if u < s.rise:
            return 2 * u / s.rise - 1
        if u < s.rise + s.high:
            return 1.0
        if u < s.rise + s.high + s.fall:
            return 1 - 2 * (u - s.rise - s.high) / s.fall
        return -1.0
    if s.name == "exponent":
        y = math.exp(-EXPONENT_RATE * u)
        return y if s.exponent_rise else 1 - y
    if s.name == "noise":
        return rng.uniform(-1.0, 1.0)
    if s.name == "gauss":  # HTHardDll FUN_10007b00 case 8: sine of a random angle times a random level
        return math.sin(rng.uniform(0, 2 * math.pi)) * rng.random()
    raise ValueError(f"unknown shape {s.name}; expected one of {', '.join(SHAPES)}")


def check_shape(s: Shape) -> None:
    if s.name in ("square", "ramp") and not 0 < s.duty < 1:
        raise ValueError(f"duty {s.duty} out of range 0..1")
    if s.name == "trapezoid" and (min(s.rise, s.high, s.fall) < 0 or min(s.rise, s.fall) == 0
                                  or s.rise + s.high + s.fall > 1):
        raise ValueError("trapezoid: rise and fall must be positive and rise + high + fall at most 1")


def shape_codes(s: Shape, points: int = WAVE_POINTS, rng: random.Random = None) -> list:
    check_shape(s)
    rng = rng or random.Random()
    return [code(_shape_value(s, (i / points + s.phase) % 1.0, rng)) for i in range(points)]


def resample(values: list, points: int, periods: int) -> list:
    """One period of a waveform (any length) repeated `periods` times over `points`, linearly."""
    if not values:
        raise ValueError("empty waveform")
    n = len(values)
    out = []
    for i in range(points):
        x = (i * periods * n / points) % n
        k = int(x)
        frac = x - k
        out.append(values[k] * (1 - frac) + values[(k + 1) % n] * frac)
    return out


def sweep_frequencies(start: float, stop: float, steps: int, logarithmic: bool) -> list:
    """The steps + 1 frequencies of one sweep, both ends included (Scope.exe then starts over)."""
    if steps < 1:
        raise ValueError("a sweep needs at least 1 step")
    if logarithmic:
        if start <= 0 or stop <= 0:
            raise ValueError("a logarithmic sweep needs positive frequencies")
        ratio = (stop / start) ** (1 / steps)
        return [start * ratio ** i for i in range(steps + 1)]
    return [start + (stop - start) * i / steps for i in range(steps + 1)]


def start_sequence(flags: int, codes: list, carrier: Carrier, cal: float, source: int = 0,
                   modulation_frequency: float = None) -> list:
    """Mode, waveform, modulation frequency, carrier, output on: the order Scope.exe uses."""
    cmds = [cmd_mode(flags, source)] + cmd_waveform(dds_samples(codes))
    if modulation_frequency is not None:
        cmds.append(cmd_modulation_frequency(modulation_frequency))
    return cmds + [cmd_carrier(carrier, cal), cmd_output(True)]


def arb_sequence(values: list, frequency: float, cal: float) -> list:
    """Arbitrary mode: values are one period, shape units -1..1 (full scale)."""
    divider, points, periods = arb_clock(frequency)
    codes = [code(v) for v in resample(values, points, periods)]
    return ([cmd_mode(ARBITRARY_MODE), cmd_output(False), cmd_arb_divider(divider), cmd_output(True)]
            + cmd_waveform(arb_samples(codes, cal)))


def trigger_sequence(flags: int, source: int = 0) -> list:
    """Set and clear the trigger flag; keep TRIGGER_HOLD_S between the two."""
    return [cmd_mode(flags | FLAG_TRIGGER, source), cmd_mode(flags, source)]
