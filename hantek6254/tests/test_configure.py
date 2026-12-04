import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import protocol  # noqa: E402
from device import Hantek6254  # noqa: E402
from replay import VECTOR_DIR, ReplayTransport, load_vector, transfers  # noqa: E402

SWEEPS = {"Auto": True, "Normal": False, "Single": False}
DEFAULTS = {"en": "1,0,0,0", "vdiv": "Vdiv1V,Vdiv1V,Vdiv1V,Vdiv1V", "cpl": "DC,DC,DC,DC",
            "level": "192,160,96,64", "tb": "Tdiv1ms", "sweep": "Auto", "slope": "Rising",
            "src": "0", "tlevel": "128", "hpos": "50"}


def settings_from_args(args: dict) -> protocol.Settings:
    a = {**DEFAULTS, **args}
    return protocol.Settings(
        enabled=[x == "1" for x in a["en"].split(",")],
        vdiv=[protocol.VDIVS.index(x.removeprefix("Vdiv")) for x in a["vdiv"].split(",")],
        coupling=[protocol.COUPLINGS.index(x) for x in a["cpl"].split(",")],
        level=[int(x) for x in a["level"].split(",")],
        timebase=protocol.TIMEBASES.index(a["tb"].removeprefix("Tdiv")),
        auto_sweep=SWEEPS[a["sweep"]],
        slope=["Rising", "Falling"].index(a["slope"]),
        trigger_source=int(a["src"]),
        trigger_level=int(a["tlevel"]),
        trigger_position=int(a["hpos"]),
        roll=a.get("roll") == "1",
    )


def vector_names():
    return sorted(p.name.removesuffix(".json.gz") for p in VECTOR_DIR.glob("*.json.gz"))


class ConfigureTest(unittest.TestCase):
    def test_open_and_configure_match_sdk_traffic(self):
        for name in vector_names():
            with self.subTest(vector=name):
                vector = load_vector(name)
                transport = ReplayTransport(transfers(vector, "open") + transfers(vector, "configure"))
                device = Hantek6254(transport, pause=lambda ms: None, full_gain_calibration=False)
                device.open()
                device.configure(settings_from_args(vector["args"]))
                self.assertEqual(transport.position, len(transport.records), "unsent SDK transfers remain")


if __name__ == "__main__":
    unittest.main()
