import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from device import Hantek6254  # noqa: E402
from replay import ReplayTransport, load_vector, transfers  # noqa: E402


class ReadInfoTest(unittest.TestCase):
    def setUp(self):
        self.open_traffic = transfers(load_vector("cpl_DC"), "open")

    def test_matches_sdk_open_sequence_prefix(self):
        transport = ReplayTransport(self.open_traffic)
        info = Hantek6254(transport, full_gain_calibration=False).read_info()
        # check, 3x (begin, speed, 0x0C), speed, bulk in, info, id
        self.assertEqual(transport.position, 1 + 3 * 3 + 2 + 2)
        self.assertEqual(info.fpga_version, 0xD001)
        self.assertEqual(info.pcb_version, "V1.06")
        self.assertEqual(info.driver_date, "20160531")

    def test_deviation_is_detected(self):
        traffic = [dict(r) for r in self.open_traffic]
        traffic[0]["data"] = "01" + traffic[0]["data"][2:]
        with self.assertRaises(AssertionError):
            Hantek6254(ReplayTransport(traffic)).read_info()


if __name__ == "__main__":
    unittest.main()
