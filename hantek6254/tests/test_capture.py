import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import protocol  # noqa: E402
from device import Hantek6254  # noqa: E402
from replay import ReplayMismatch, ReplayTransport, load_vector, transfers  # noqa: E402
from test_configure import settings_from_args, vector_names  # noqa: E402


def result(vector):
    return next(r["result"] for r in vector["records"] if "result" in r)


class CaptureTest(unittest.TestCase):
    def test_capture_matches_sdk_traffic_and_samples(self):
        for name in vector_names():
            vector = load_vector(name)
            if vector["args"].get("roll") == "1":
                continue  # roll vectors have no single capture; see test_roll
            sdk = result(vector)
            with self.subTest(vector=name):
                traffic = transfers(vector, "open") + transfers(vector, "configure") + transfers(vector, "capture")
                transport = ReplayTransport(traffic)
                device = Hantek6254(transport, pause=lambda ms: None, full_gain_calibration=False)
                device.open()
                s = settings_from_args(vector["args"])
                device.configure(s)
                status = device.read_status()
                self.assertEqual(status, sdk["status"])
                if sdk["received"] < 0:
                    # The SDK drops this capture because of its signed pointer sum;
                    # this tool reads it, so it sends commands past the SDK's traffic.
                    with self.assertRaisesRegex(ReplayMismatch, "beyond the recorded traffic"):
                        device.read_capture(s, status)
                    continue
                capture = device.read_capture(s, status)
                self.assertEqual(transport.position, len(transport.records), "unsent SDK transfers remain")
                self.assertEqual(capture.sample_rate, sdk["sample_rate"])
                for ch, codes in capture.channels.items():
                    if s.coupling[ch] == protocol.COUPLINGS.index("GND"):
                        continue  # the SDK fills GND channels in its UI thread, not in the read
                    self.assertEqual(bytes(codes).hex(), sdk[f"ch{ch}"]["samples"], f"channel {ch}")


if __name__ == "__main__":
    unittest.main()
