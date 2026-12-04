import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import protocol  # noqa: E402
from device import Hantek6254  # noqa: E402
from replay import ReplayTransport, load_vector, transfers  # noqa: E402
from test_configure import settings_from_args  # noqa: E402

EEPROM_GAINS = Path(__file__).resolve().parents[2] / "backup" / "data" / "unknown_1b00.bin"


def result(vector):
    return next(r["result"] for r in vector["records"] if "result" in r)


class ScalingTest(unittest.TestCase):
    def test_volts_per_code_matches_sdk_for_every_vdiv(self):
        for vdiv, name in enumerate(protocol.VDIVS):
            with self.subTest(vdiv=name):
                sdk = result(load_vector(f"vdiv_Vdiv{name}"))["ch0"]["v_per_code"]
                self.assertEqual(protocol.volts_per_code(vdiv), sdk)

    def test_probe_factor_scales_linearly(self):
        self.assertAlmostEqual(protocol.volts_per_code(8, 10.0), 10.0 / 31.0)

    def test_raw_to_code_matches_sdk_single_channel_capture(self):
        vector = load_vector("tb_1ch_a_Tdiv1ms")
        raw = b"".join(bytes.fromhex(r["data"]) for r in transfers(vector, "capture")
                       if r["op"] == "bulk_in" and r["after_cmd"] == 0x05)
        sdk = bytes.fromhex(result(vector)["ch0"]["samples"])
        self.assertEqual(len(raw), 4096)
        self.assertEqual(bytes(protocol.code_from_raw(b) for b in raw), sdk)

    def test_raw_outside_screen_window_clamps(self):
        self.assertEqual(protocol.code_from_raw(0), 0)
        self.assertEqual(protocol.code_from_raw(255), 255)


class GainCalibrationModeTest(unittest.TestCase):
    def test_full_decode_is_plain_little_endian(self):
        raw = EEPROM_GAINS.read_bytes()[:578]
        self.assertEqual(protocol.decode_gains(raw)[:3],
                         [int.from_bytes(raw[i:i + 2], "little") for i in (0, 2, 4)])

    def test_sdk_decode_drops_values_with_low_byte_below_0x80(self):
        self.assertEqual(protocol.decode_gains_like_sdk(bytes([0x13, 0x04, 0xFC, 0x03])), [0x13, 0x03FC])

    def test_full_mode_sends_different_gain_command(self):
        vector = load_vector("vdiv_mixed_4ch")
        open_traffic = transfers(vector, "open")
        sdk = Hantek6254(ReplayTransport(open_traffic), pause=lambda ms: None, full_gain_calibration=False)
        full = Hantek6254(ReplayTransport(open_traffic), pause=lambda ms: None, full_gain_calibration=True)
        sdk.open()
        full.open()
        s = settings_from_args(vector["args"])
        self.assertNotEqual(protocol.cmd_gain_calibration(sdk.cal_gains, s),
                            protocol.cmd_gain_calibration(full.cal_gains, s))


class DepthLimitTest(unittest.TestCase):
    def check(self, enabled, depth):
        protocol.check_depth(protocol.Settings(enabled=enabled, depth=depth))

    def test_limits_per_channel_count(self):
        for enabled, limit in [([True, False, False, False], 65024),
                               ([True, True, False, False], 32256),
                               ([True, True, True, False], 15872),
                               ([True, True, True, True], 15872)]:
            with self.subTest(enabled=enabled):
                self.check(enabled, limit)
                with self.assertRaises(ValueError):
                    self.check(enabled, limit + protocol.DEPTH_STEP)

    def test_depth_must_be_whole_packets(self):
        with self.assertRaises(ValueError):
            self.check([True, False, False, False], 5000)


class PeakDetectTest(unittest.TestCase):
    def test_peak_detect_sets_bit_6_of_channel_select(self):
        s = protocol.Settings(enabled=[True, True, True, True], timebase=17)
        plain = protocol.cmd_channel_select(s, 4)
        s.peak_detect = True
        peak = protocol.cmd_channel_select(s, 4)
        self.assertEqual(plain[2] | 0x40, peak[2])
        self.assertEqual(plain[:2] + plain[3:], peak[:2] + peak[3:])


class PulseTriggerTest(unittest.TestCase):
    def test_width_command_layout(self):
        cmd = protocol.cmd_pulse_width(100_000_000, protocol.PULSE_CONDITIONS.index("gt"))
        self.assertEqual(cmd[:2], bytes([0x13, 0]))
        base, upper, lower = (int.from_bytes(cmd[i:i + 4], "little") for i in (2, 6, 10))
        self.assertEqual(base, 12_500_000)
        self.assertEqual((upper, lower), (int(base * 1.05), int(base * 0.95)))
        self.assertEqual(cmd[14:], bytes([4, 0]))

    def test_trigger_mode_command(self):
        self.assertEqual(protocol.cmd_trigger_mode(protocol.TRIGGER_PULSE, 1), bytes([0x11, 0, 1, 1, 1, 0]))


if __name__ == "__main__":
    unittest.main()
