"""Run the SDK harness for every scenario and store each run as a JSON vector."""

import gzip
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HARNESS_DIR = Path(__file__).resolve().parent
CLASSPATH = f"{HARNESS_DIR / 'build'}:{HARNESS_DIR / 'vendor' / 'classes.jar'}"
EEPROM_DIR = HARNESS_DIR.parent / "backup" / "data-factory-2016"
FPGA_VERSION = 0xD001  # read from the device with `hantek6254.py info`

# Timebases below Tdiv500ms; the SDK switches to roll mode from Tdiv500ms on.
TIMEBASES = ["Tdiv2ns", "Tdiv5ns", "Tdiv10ns", "Tdiv20ns", "Tdiv50ns", "Tdiv100ns", "Tdiv200ns",
             "Tdiv500ns", "Tdiv1us", "Tdiv2us", "Tdiv5us", "Tdiv10us", "Tdiv20us", "Tdiv50us",
             "Tdiv100us", "Tdiv200us", "Tdiv500us", "Tdiv1ms", "Tdiv2ms", "Tdiv5ms", "Tdiv10ms",
             "Tdiv20ms", "Tdiv50ms", "Tdiv100ms", "Tdiv200ms"]
VDIVS = ["Vdiv2mV", "Vdiv5mV", "Vdiv10mV", "Vdiv20mV", "Vdiv50mV", "Vdiv100mV", "Vdiv200mV",
         "Vdiv500mV", "Vdiv1V", "Vdiv2V", "Vdiv5V", "Vdiv10V"]
CHANNEL_SETS = {"1ch_a": "1,0,0,0", "1ch_c": "0,0,1,0", "2ch_ab": "1,1,0,0", "2ch_ad": "1,0,0,1",
                "3ch": "1,1,1,0", "4ch": "1,1,1,1"}


def scenarios():
    for set_name, en in CHANNEL_SETS.items():
        for tb in TIMEBASES:
            yield f"tb_{set_name}_{tb}", {"en": en, "tb": tb}
    for vdiv in VDIVS:
        yield f"vdiv_{vdiv}", {"vdiv": ",".join([vdiv, "Vdiv1V", "Vdiv1V", "Vdiv1V"])}
    yield "vdiv_mixed_4ch", {"en": "1,1,1,1", "vdiv": "Vdiv2mV,Vdiv200mV,Vdiv1V,Vdiv10V"}
    for cpl in ["DC", "AC", "GND"]:
        yield f"cpl_{cpl}", {"cpl": ",".join([cpl, "DC", "DC", "DC"])}
    yield "cpl_mixed_4ch", {"en": "1,1,1,1", "cpl": "DC,AC,GND,AC"}
    for level in ["0,160,96,64", "128,160,96,64", "255,160,96,64"]:
        yield f"level_{level.split(',')[0]}", {"level": level}
    for sweep in ["Auto", "Normal", "Single"]:
        for slope in ["Rising", "Falling"]:
            yield f"trig_{sweep}_{slope}", {"sweep": sweep, "slope": slope}
    for src in range(4):
        yield f"trig_src{src}_4ch", {"en": "1,1,1,1", "src": str(src)}
    for tlevel in [0, 64, 128, 255]:
        yield f"trig_level_{tlevel}", {"tlevel": str(tlevel)}
    for hpos in [0, 10, 50, 90, 100]:
        for set_name in ["1ch_a", "4ch"]:
            yield f"hpos_{hpos}_{set_name}", {"hpos": str(hpos), "en": CHANNEL_SETS[set_name]}
    for status in [3, 2, 0x0303]:
        yield f"status_{status}", {"status": str(status)}
    # Roll mode: successive pointer replies; first read only latches the position,
    # gaps above 4096 samples per channel are capped, the write position wraps at 64K.
    # The sequences cover an odd one-channel gap (1600 -> 1603) and a capped read
    # that runs past the end of the buffer (63000 -> 10000).
    roll_sequences = {"a": [1000, 1600, 1601, 1603, 5000, 30000, 200, 4300],
                      "b": [60000, 63000, 10000, 12000, 12001]}
    for set_name in ["1ch_a", "1ch_c", "2ch_ab", "3ch", "4ch"]:
        for tb in ["Tdiv500ms", "Tdiv1s"]:
            for seq_name, pointers in roll_sequences.items():
                yield (f"roll_{set_name}_{tb}_{seq_name}",
                       {"en": CHANNEL_SETS[set_name], "tb": tb, "roll": "1",
                        "ptrs": ",".join(str(p << 16) for p in pointers)})
    # The SDK uses bits 16..31 (write position) and 32..47 (phase) of the pointer reply.
    for ptr in [100 << 16, 4000 << 16, 65535 << 16, (5 << 32) | (2000 << 16)]:
        for set_name in ["1ch_a", "2ch_ab", "4ch"]:
            yield f"ptr_{ptr}_{set_name}", {"ptr": str(ptr), "en": CHANNEL_SETS[set_name]}


def run(name, args):
    cmd = ["java", "-cp", CLASSPATH, "com.hantek.ht6000api.VectorHarness", str(EEPROM_DIR)]
    args = {"fpga": str(FPGA_VERSION), **args}
    cmd += [f"{k}={v}" for k, v in args.items()]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"{name}: harness exited {proc.returncode}: {proc.stderr.strip()}")
    records = [json.loads(line) for line in proc.stdout.splitlines()]
    if not records or not ("result" in records[-2] or "roll" in records[-2]):
        raise RuntimeError(f"{name}: harness output has no result record")
    return name, {"name": name, "args": args, "records": records}


def main():
    out_dir = Path(sys.argv[1])
    out_dir.mkdir(parents=True, exist_ok=False)
    with ThreadPoolExecutor(max_workers=8) as pool:
        for name, vector in pool.map(lambda s: run(*s), scenarios()):
            payload = (json.dumps(vector, separators=(",", ":")) + "\n").encode()
            # mtime=0 keeps the archives byte-identical between runs.
            (out_dir / f"{name}.json.gz").write_bytes(gzip.compress(payload, mtime=0))
    print(f"{len(list(out_dir.iterdir()))} vectors written to {out_dir}")


if __name__ == "__main__":
    main()
