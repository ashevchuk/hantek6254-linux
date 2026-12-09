import gzip
import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import dds  # noqa: E402
from device import REQ_COMMAND_BEGIN, REQ_EEPROM, REQ_SPEED, Hantek6254, COMMAND_BEGIN_PAYLOAD  # noqa: E402
from replay import ReplayTransport  # noqa: E402

VECTORS = json.loads(gzip.decompress((Path(__file__).parent / "vectors/dds/scope_exe.json.gz").read_bytes()))
CASES = VECTORS["cases"]
CAL = dds.calibration(bytes.fromhex(VECTORS["calibration"]["eeprom_15e0"]))
CARRIER_FIELDS = ("frequency", "amplitude_mv", "offset_mv", "cycles", "am_depth", "fm_index")
SHAPE_FIELDS = ("phase", "duty", "rise", "high", "fall", "exponent_rise")
RANDOM_SHAPES = ("noise", "gauss")
TOLERANCE = 1  # codes; Scope.exe computes the shapes in x87 single/extended precision


def hexes(cmds: list) -> list:
    return [c.hex() for c in cmds]


def samples(blocks: list) -> list:
    out = []
    for b in blocks:
        raw = bytes.fromhex(b)
        out += [int.from_bytes(raw[2 + 2 * i:4 + 2 * i], "little") for i in range(raw[1])]
    return out


def signed(v: int) -> int:
    return v - 0x10000 if v & 0x8000 else v


class Calibration(unittest.TestCase):
    def test_tested_unit(self):
        self.assertEqual(CAL, 941 / 1024)

    def test_short_block(self):
        with self.assertRaises(ValueError):
            dds.calibration(b"\x00")

    def test_bounds(self):
        for word, expected in ((0x0000, 1.0), (0x0400, 1.0), (0x0334, 820 / 1024), (0x0333, 1.0),
                               (0x04CC, 1228 / 1024), (0x04CD, 1.0)):
            with self.subTest(word=hex(word)):
                raw = bytes(2) + word.to_bytes(2, "little")
                self.assertAlmostEqual(dds.calibration(raw), expected, places=6)


class Commands(unittest.TestCase):
    def test_carrier(self):
        for case in CASES["carrier"]:
            with self.subTest(case["what"]):
                c = dds.Carrier(**{k: case[k] for k in CARRIER_FIELDS if k in case})
                self.assertEqual(hexes([dds.cmd_carrier(c, CAL)]), case["packets"])

    def test_mode(self):
        for case in CASES["mode"]:
            with self.subTest(case["what"]):
                self.assertEqual(hexes([dds.cmd_mode(case["flags"], case["source"])]), case["packets"])

    def test_am_and_fm_exclusive(self):
        with self.assertRaises(ValueError):
            dds.cmd_mode(dds.FLAG_DDS | dds.FLAG_AM | dds.FLAG_FM)

    def test_trigger(self):
        for case in CASES["trigger"]:
            self.assertEqual(hexes(dds.trigger_sequence(case["flags"])), case["packets"])

    def test_output(self):
        for case in CASES["output"]:
            self.assertEqual(hexes([dds.cmd_output(case["on"])]), case["packets"])

    def test_modulation_frequency(self):
        for case in CASES["modulation_frequency"]:
            self.assertEqual(hexes([dds.cmd_modulation_frequency(case["frequency"])]), case["packets"])

    def test_offset_correction(self):
        # 1 V asked for: the DLL's encoding of 919 mV, which measured 1.0 V at the output
        self.assertEqual(dds.offset_command_mv(1000, CAL), 919)
        self.assertEqual(dds.offset_command_mv(-3500, CAL), -3216)

    def test_carrier_limits(self):
        loud = dds.cmd_carrier(dds.Carrier(1000, 9000, offset_mv=-9000), 1.0)
        self.assertEqual(loud, dds.cmd_carrier(dds.Carrier(1000, 3500, offset_mv=-3500), 1.0))
        with self.assertRaises(ValueError):
            dds.cmd_carrier(dds.Carrier(1000, 1000, fm_index=32.0), 1.0)
        with self.assertRaises(ValueError):
            dds.cmd_carrier(dds.Carrier(-1, 1000), 1.0)


class Arbitrary(unittest.TestCase):
    def test_divider_sequence(self):
        for case in CASES["arb"]:
            with self.subTest(case["what"]):
                cmds = dds.arb_sequence([0.0, 1.0, 0.0, -1.0], case["frequency"], CAL)
                self.assertEqual(hexes(cmds[1:5]), case["packets"] + case["length"])
                self.assertEqual(sum(len(c) - 2 for c in cmds[5:]) // 2,
                                 int.from_bytes(bytes.fromhex(case["length"][0])[2:4], "little") + 1)

    def test_clock(self):
        self.assertEqual(dds.arb_clock(100), (976, 2048, 1))
        self.assertEqual(dds.arb_clock(1e6), (0, 2000, 10))
        self.assertEqual(dds.arb_clock(150e3), (0, 1333, 1))  # divider 0 below 200 kHz
        self.assertEqual(dds.arb_clock(50e6), (0, 2048, 512))

    def test_resample_periods(self):
        out = dds.resample([0.0, 1.0, 0.0, -1.0], 8, 2)
        self.assertEqual(out, [0.0, 1.0, 0.0, -1.0, 0.0, 1.0, 0.0, -1.0])
        self.assertEqual(dds.resample([0.0, 1.0], 4, 1), [0.0, 0.5, 1.0, 0.5])

    def test_samples_unsigned_with_calibration(self):
        self.assertEqual(dds.arb_samples([0, 2048, 4095], 0.5), [1024, 2048, 3071])
        self.assertEqual(dds.arb_samples([0], 1.19), [0])


class Waveforms(unittest.TestCase):
    def test_against_scope_exe(self):
        for case in CASES["waveform"]:
            name = case["shape"]
            with self.subTest(name, **{k: case[k] for k in SHAPE_FIELDS if k in case}):
                shape = dds.Shape(name, **{k: case[k] for k in SHAPE_FIELDS if k in case})
                expected = samples(case["packets"][1:])
                cmds = dds.cmd_waveform(dds.dds_samples(dds.shape_codes(shape, rng=random.Random(1))))
                self.assertEqual(cmds[0].hex(), case["packets"][0])
                self.assertEqual([c[:2].hex() for c in cmds[1:]], [p[:4] for p in case["packets"][1:]])
                if name in RANDOM_SHAPES:
                    continue
                got = samples(hexes(cmds[1:]))
                worst = max(abs(signed(a) - signed(b)) for a, b in zip(got, expected))
                self.assertLessEqual(worst, TOLERANCE)

    def test_random_shapes_span(self):
        for name in RANDOM_SHAPES:
            codes = dds.shape_codes(dds.Shape(name), rng=random.Random(2))
            self.assertLess(min(codes), 200, name)
            self.assertGreater(max(codes), 3900, name)

    def test_code_scale(self):
        self.assertEqual([dds.code(1.0), dds.code(0.0), dds.code(-1.0)], [1, 2048, 4095])

    def test_shape_checks(self):
        for shape in (dds.Shape("square", duty=1.0), dds.Shape("ramp", duty=0.0),
                      dds.Shape("trapezoid", rise=0.5, high=0.4, fall=0.2), dds.Shape("triangle")):
            with self.subTest(shape):
                with self.assertRaises(ValueError):
                    dds.shape_codes(shape)


class Sweep(unittest.TestCase):
    def test_against_scope_exe(self):
        for case in CASES["sweep"]:
            with self.subTest(case["what"]):
                freqs = dds.sweep_frequencies(case["start"], case["stop"], case["steps"], case["logarithmic"])
                words = [int.from_bytes(dds.cmd_carrier(dds.Carrier(f, 1000), 1.0)[2:8], "little") for f in freqs]
                worst = max(abs(a - b) / b for a, b in zip(words, case["frequency_words"]))
                self.assertEqual(len(words), len(case["frequency_words"]))
                self.assertLess(worst, 1e-6)


class Sequences(unittest.TestCase):
    def test_start_order(self):
        cmds = dds.start_sequence(dds.FLAG_DDS | dds.FLAG_AM, dds.shape_codes(dds.Shape()),
                                  dds.Carrier(1000, 1000), CAL, modulation_frequency=100)
        self.assertEqual([c[0] for c in cmds[:2]], [dds.CMD_MODE, dds.CMD_LENGTH])
        self.assertEqual([c[0] for c in cmds[-3:]], [dds.CMD_DIVIDER, dds.CMD_CARRIER, dds.CMD_OUTPUT])
        self.assertEqual(len(cmds), 1 + 1 + 17 + 3)


def command_records(payload: bytes) -> list:
    return [{"op": "ctrl_out", "req": REQ_COMMAND_BEGIN, "val": 0, "data": COMMAND_BEGIN_PAYLOAD.hex()},
            {"op": "ctrl_in", "req": REQ_SPEED, "val": 0, "len": 10, "data": "01"},
            {"op": "bulk_out", "data": payload.hex()}]


class DeviceAccess(unittest.TestCase):
    def test_calibration_read(self):
        records = command_records(b"")[:2] + [{"op": "ctrl_in", "req": REQ_EEPROM, "val": dds.CAL_ADDR, "len": 8,
                                                 "data": VECTORS["calibration"]["eeprom_15e0"]}]
        transport = ReplayTransport(records)
        self.assertEqual(Hantek6254(transport).dds_calibration(), CAL)
        self.assertEqual(transport.position, len(records))

    def test_send_frames_each_command(self):
        cmds = [dds.cmd_mode(dds.FLAG_DDS), dds.cmd_output(True)]
        transport = ReplayTransport([r for c in cmds for r in command_records(c)])
        Hantek6254(transport).send(cmds)
        self.assertEqual(transport.position, 6)


if __name__ == "__main__":
    unittest.main()
