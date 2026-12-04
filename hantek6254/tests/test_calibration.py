import unittest

import calibration
import protocol


class StepInput:
    """Grounded input: the code rises linearly with the DAC value, rounded to
    raw ADC steps of 1.28 codes, clipped at 0 and 255, without noise."""

    RAW_STEP = 256 / 200

    def __init__(self, dac0: float, dac255: float):
        self.dac0, self.dac255 = dac0, dac255
        self.calls = 0

    def __call__(self, dac: int) -> float:
        self.calls += 1
        code = (dac - self.dac0) / (self.dac255 - self.dac0) * 255
        stepped = round(code / self.RAW_STEP) * self.RAW_STEP
        return float(min(max(stepped, 0), 255))


class FitTest(unittest.TestCase):
    def test_line_through_exact_points(self):
        offset, slope = calibration.fit_line([(0, 1.0), (10, 21.0), (20, 41.0)])
        self.assertAlmostEqual(offset, 1.0)
        self.assertAlmostEqual(slope, 2.0)

    def test_point_lands_within_a_tenth_of_a_code_despite_the_steps(self):
        for dac0, dac255 in ((13943.0, 45311.0), (15483.4, 43723.9), (14787.7, 44514.2)):
            measure = StepInput(dac0, dac255)
            got0, got255 = calibration.calibrate_point(measure)
            codes_per_dac = 255 / (dac255 - dac0)
            mid_error = ((got0 + got255) / 2 - (dac0 + dac255) / 2) * codes_per_dac
            self.assertLess(abs(mid_error), 0.1)
            self.assertLess(measure.calls, 60)

    def test_clipped_trace_is_an_error(self):
        with self.assertRaises(ValueError):
            calibration.calibrate_point(lambda dac: 255.0)

    def test_falling_code_is_an_error(self):
        with self.assertRaises(ValueError):
            calibration.calibrate_point(lambda dac: 255.0 - (dac - 10000) / 200)


class TableTest(unittest.TestCase):
    def test_index_follows_the_sdk(self):
        # SDK: ch * 144 + vdiv ordinal * 12 + (0 up to 200 ns, 2 at 500 ns, 4 above)
        self.assertEqual(calibration.table_index(0, 5, 6), 60)
        self.assertEqual(calibration.table_index(1, 8, 7), 144 + 96 + 2)
        self.assertEqual(calibration.table_index(3, 11, 8), 432 + 132 + 4)

    def test_columns_match_the_columns_the_capture_reads(self):
        for timebase in calibration.TIMEBASE_STEPS:
            mode = protocol.sampling_mode(0b0001, timebase)
            self.assertEqual(calibration.column(timebase), {4: 4, 2: 2}.get(mode, 0))

    def test_store_adds_the_sdk_bias_and_marks_the_table_valid(self):
        stored = [1000] * protocol.CAL_OFFSET_LEN
        stored[-1] = 0
        values = calibration.store(stored, {(2, 8, 7): (20000, 30000)})
        i = calibration.table_index(2, 8, 7)
        self.assertEqual(values[i:i + 2], [20005, 30005])
        self.assertEqual(values[-1], protocol.CAL_OFFSET_VALID)
        changed = [k for k in range(len(values) - 1) if values[k] != stored[k]]
        self.assertEqual(changed, [i, i + 1])

    def test_image_round_trip(self):
        values = list(range(protocol.CAL_OFFSET_LEN))
        image = calibration.encode_image(values)
        self.assertEqual(len(image), calibration.IMAGE_LEN)
        self.assertEqual(calibration.decode_image(image), values)

    def test_full_run_changes_72_values_like_the_vendor_calibration(self):
        stored = [1000] * protocol.CAL_OFFSET_LEN
        results = {(ch, v, t): (20000, 30000) for ch in range(4)
                   for v in calibration.VDIV_ROWS for t in calibration.TIMEBASE_STEPS}
        values = calibration.store(stored, results)
        self.assertEqual(sum(1 for a, b in zip(values[:-1], stored[:-1]) if a != b), 72)


if __name__ == "__main__":
    unittest.main()
