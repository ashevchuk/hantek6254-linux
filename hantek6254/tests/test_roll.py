import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import protocol  # noqa: E402
from device import Hantek6254  # noqa: E402
from replay import ReplayTransport, VECTOR_DIR, load_vector, transfers  # noqa: E402
from test_configure import settings_from_args  # noqa: E402


def roll_vectors():
    return sorted(p.name.removesuffix(".json.gz") for p in VECTOR_DIR.glob("roll_*.json.gz"))


def roll_reads(vector):
    """Transfers of each roll read, paired with the SDK's resulting state."""
    reads, current = [], None
    for record in vector["records"]:
        if record.get("phase") == "roll_read":
            current = []
        elif "op" in record and current is not None:
            current.append(record)
        elif "roll" in record:
            reads.append((current, record["roll"]))
            current = None
    return reads


class RollTest(unittest.TestCase):
    def test_vectors_exist(self):
        self.assertGreaterEqual(len(roll_vectors()), 10)

    def test_roll_reads_match_sdk(self):
        for name in roll_vectors():
            vector = load_vector(name)
            with self.subTest(vector=name):
                s = settings_from_args(vector["args"])
                setup = ReplayTransport(transfers(vector, "open") + transfers(vector, "configure"))
                device = Hantek6254(setup, pause=lambda ms: None, full_gain_calibration=False)
                device.open()
                device.configure(s)
                self.assertEqual(setup.position, len(setup.records))
                state = protocol.RollState()
                total = 0
                for traffic, sdk in roll_reads(vector):
                    device.t = ReplayTransport(traffic)
                    channels = device.roll_read(s, state)
                    self.assertEqual(device.t.position, len(traffic), "unsent SDK transfers remain")
                    if channels:
                        total += len(next(iter(channels.values())))
                    self.assertEqual(state.last, sdk["last"])
                    self.assertEqual(total, sdk["count"])


if __name__ == "__main__":
    unittest.main()
