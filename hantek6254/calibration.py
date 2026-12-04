"""Zero-offset self-calibration (after the Android SDK, classes t and q of ht6000api).

With the input at 0 V, the offset DAC values that put the trace at screen codes
0 and 255 are found on 100 mV, 1 V and 10 V/div for the three timebase columns
of the offset table, and stored in the table; the other ranges are derived
from these rows with divisors up to 50. The SDK adds 5 to every value when it
writes the table to the EEPROM, and so does store().

The SDK bisects the DAC value until the integer mean code equals 10 and then
245 and extrapolates. The truncated mean and the 1.28-code steps of the ADC
leave both points about half a code high, which the divisors turn into tens of
codes on 2 mV/div. Here the mean code is measured at many DAC values across
the linear range and a straight line is fitted, which averages the steps out.
"""

from protocol import CAL_OFFSET_LEN, CAL_OFFSET_VALID, CODE_MAX, TIMEBASES, VDIVS

VDIV_ROWS = [VDIVS.index(v) for v in ("100mV", "1V", "10V")]
TIMEBASE_STEPS = [TIMEBASES.index(t) for t in ("200ns", "500ns", "1us")]
DAC_MIN, DAC_MAX = 10000, 60000
COARSE_STEP = 2500
FIT_POINTS = 24
LINEAR_MARGIN = 8  # codes kept away from 0 and 255, where the trace clips
STORE_BIAS = 5  # added by the SDK's EEPROM write (v.a(short[], int))
IMAGE_LEN = CAL_OFFSET_LEN * 2
VALUES_PER_CHANNEL = 144
VALUES_PER_ROW = 12


def column(timebase: int) -> int:
    """Offset table column of a timebase (the SDK's i5)."""
    if timebase <= TIMEBASES.index("200ns"):
        return 0
    return 2 if timebase == TIMEBASES.index("500ns") else 4


def table_index(ch: int, vdiv: int, timebase: int) -> int:
    """Index of the code-0 value; the code-255 value follows it."""
    return ch * VALUES_PER_CHANNEL + vdiv * VALUES_PER_ROW + column(timebase)


def linear(mean: float) -> bool:
    return LINEAR_MARGIN < mean < CODE_MAX - LINEAR_MARGIN


def fit_line(points: list) -> tuple:
    """Least-squares code = offset + slope * dac over (dac, mean code) points."""
    n = len(points)
    mx = sum(d for d, _ in points) / n
    my = sum(c for _, c in points) / n
    sxx = sum((d - mx) ** 2 for d, _ in points)
    if n < 2 or sxx == 0:
        raise ValueError("calibration: fewer than two distinct DAC values in the linear range")
    slope = sum((d - mx) * (c - my) for d, c in points) / sxx
    return my - slope * mx, slope


def calibrate_point(measure) -> tuple:
    """DAC values for codes 0 and 255 at one channel, V/div and timebase.

    measure(dac) returns the mean code (a float) at that DAC value; the code
    rises with the DAC value.
    """
    coarse = [(dac, measure(dac)) for dac in range(DAC_MIN, DAC_MAX + 1, COARSE_STEP)]
    inside = [dac for dac, mean in coarse if linear(mean)]
    if len(inside) < 2:
        raise ValueError(f"calibration: the trace stays clipped (means {[round(m) for _, m in coarse]}); "
                         "is the input at 0 V?")
    low, high = inside[0] - COARSE_STEP, inside[-1] + COARSE_STEP
    fine = [(dac, measure(dac)) for dac in
            (low + (high - low) * k // (FIT_POINTS - 1) for k in range(FIT_POINTS))]
    points = [(dac, mean) for dac, mean in coarse + fine if linear(mean)]
    offset, slope = fit_line(points)
    if slope <= 0:
        raise ValueError(f"calibration: the code does not rise with the DAC value (slope {slope})")
    return round((0 - offset) / slope), round((CODE_MAX - offset) / slope)


def decode_image(image: bytes) -> list:
    if len(image) != IMAGE_LEN:
        raise ValueError(f"offset table image: {len(image)} bytes, expected {IMAGE_LEN}")
    return [int.from_bytes(image[2 * i:2 * i + 2], "little") for i in range(CAL_OFFSET_LEN)]


def encode_image(values: list) -> bytes:
    return b"".join((v & 0xFFFF).to_bytes(2, "little") for v in values)


def store(stored: list, results: dict) -> list:
    """Stored table (as in the EEPROM) with the calibrated points replaced.

    results maps (ch, vdiv, timebase) to the (code 0, code 255) DAC values.
    """
    values = list(stored)
    for (ch, vdiv, timebase), (dac0, dac255) in results.items():
        i = table_index(ch, vdiv, timebase)
        values[i] = (dac0 + STORE_BIAS) & 0xFFFF
        values[i + 1] = (dac255 + STORE_BIAS) & 0xFFFF
    values[CAL_OFFSET_LEN - 1] = CAL_OFFSET_VALID
    return values
