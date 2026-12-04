"""A transport that replays vendor SDK traffic and fails on any deviation."""

import gzip
import json
from pathlib import Path

VECTOR_DIR = Path(__file__).parent / "vectors"


def load_vector(name: str) -> dict:
    return json.loads(gzip.decompress((VECTOR_DIR / f"{name}.json.gz").read_bytes()))


def transfers(vector: dict, phase: str) -> list:
    """Transfer records between the given phase marker and the next one."""
    out, inside = [], False
    for record in vector["records"]:
        if "phase" in record:
            inside = record["phase"] == phase
        elif inside and "op" in record:
            out.append(record)
    return out


class ReplayMismatch(AssertionError):
    pass


class ReplayTransport:
    def __init__(self, records):
        self.records = list(records)
        self.position = 0

    def _next(self, op: str) -> dict:
        if self.position >= len(self.records):
            raise ReplayMismatch(f"transfer #{self.position} ({op}) beyond the recorded traffic")
        record = self.records[self.position]
        if record["op"] != op:
            raise ReplayMismatch(f"transfer #{self.position}: expected {record['op']}, got {op}")
        self.position += 1
        return record

    def _check(self, record: dict, **fields) -> None:
        for key, value in fields.items():
            if record[key] != value:
                raise ReplayMismatch(f"transfer #{self.position - 1} {record['op']}: "
                                     f"{key} expected {record[key]!r}, got {value!r}")

    def control_out(self, request: int, value: int, data: bytes) -> None:
        record = self._next("ctrl_out")
        self._check(record, req=request, val=value, data=data.hex())

    def control_in(self, request: int, value: int, length: int) -> bytes:
        record = self._next("ctrl_in")
        self._check(record, req=request, val=value, len=length)
        return bytes.fromhex(record["data"])

    def bulk_out(self, data: bytes) -> None:
        record = self._next("bulk_out")
        self._check(record, data=data.hex())

    def bulk_in(self, max_length: int) -> bytes:
        record = self._next("bulk_in")
        self._check(record, len=max_length)
        return bytes.fromhex(record["data"])
