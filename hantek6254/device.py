"""Hantek 6254BD protocol, following the request order of Hantek's Android SDK.

Every transfer sequence here is reproduced from the vendor SDK and checked
against its recorded traffic in tests/vectors; the generator commands
(dds.py) follow the traffic of the vendor's Scope.exe. Nothing outside
those sequences is sent to the device; in particular there is no EEPROM
write.
"""

import time
from dataclasses import dataclass, field

import dds
import protocol
from protocol import Settings

REQ_CHECK = 0xEA
REQ_COMMAND_BEGIN = 0xB3
REQ_SPEED = 0xB2
REQ_EEPROM = 0xA2
REQ_ID = 0xE3

CHECK_PAYLOAD = bytes(10)
COMMAND_BEGIN_PAYLOAD = bytes([0x0F, 0x03, 0x03, 0x03]) + bytes(6)
SPEED_REPLY_LEN = 10
HIGH_SPEED_PACKET = 512
FULL_SPEED_PACKET = 64

CMD_FPGA_VERSION = 0x0C
FPGA_VERSION_REPEATS = 3  # the SDK sends the request three times before reading

INFO_ADDR, INFO_LEN = 0x1580, 71
ID_ADDR, ID_LEN = 0x15F0, 4
CAL_OFFSET_ADDR = 0x1600
CAL_GAIN_ADDR = 0x1B00
PCB_VERSION = slice(14, 19)
PCB_VERSION_FIELD = slice(14, 20)
SERIAL = slice(34, 42)

# ADC start-up register writes and the pause (ms) the SDK keeps before each.
INIT_REGISTERS = [
    (0, bytes([0x08, 0, 0, 0x77, 0x47, 0x12, 0x04, 0])),
    (2, bytes([0x08, 0, 0, 0x03, 0x00, 0x33, 0x04, 0])),
    (2, bytes([0x08, 0, 0, 0x65, 0x00, 0x30, 0x02, 0])),
    (2, bytes([0x08, 0, 0, 0x28, 0xF1, 0x0F, 0x02, 0])),
    (15, bytes([0x08, 0, 0, 0x12, 0x38, 0x01, 0x02, 0])),
]
ADC_SETUP_PAUSE_MS = 3
FRONTEND_PAUSE_MS = 4
FRONTEND_SETTLE_MS = 50


@dataclass
class Capture:
    triggered: bool
    sample_rate: float
    channels: dict = field(default_factory=dict)  # channel index -> list of 0..255 codes


@dataclass
class DeviceInfo:
    fpga_version: int
    pcb_version: str
    serial: str
    driver_date: str


def _pause(ms: int) -> None:
    time.sleep(ms / 1000)


class Hantek6254:
    def __init__(self, transport, pause=_pause, full_gain_calibration=True):
        self.t = transport
        self._pause = pause
        self.full_gain_calibration = full_gain_calibration
        self.info = None
        self.fpga = None
        self.pcb = None
        self.cal_offsets = None
        self.stored_offsets = None
        self.cal_gains = None
        self.offsets_calibrated = False

    def _command(self, payload: bytes) -> None:
        self.t.control_out(REQ_COMMAND_BEGIN, 0, COMMAND_BEGIN_PAYLOAD)
        self.t.control_in(REQ_SPEED, 0, SPEED_REPLY_LEN)
        self.t.bulk_out(payload)

    def _packet_size(self) -> int:
        reply = self.t.control_in(REQ_SPEED, 0, SPEED_REPLY_LEN)
        if not reply:
            raise OSError("empty USB speed reply")
        high_speed = reply[0] > 0
        return HIGH_SPEED_PACKET if high_speed else FULL_SPEED_PACKET

    def _reply(self) -> bytes:
        return self.t.bulk_in(self._packet_size())

    def _read_exact(self, request: int, address: int, length: int) -> bytes:
        data = self.t.control_in(request, address, length)
        if len(data) != length:
            raise OSError(f"request 0x{request:02x} @0x{address:04x}: got {len(data)} bytes, expected {length}")
        return data

    def check_connection(self) -> bool:
        # The 6254BD firmware stalls this request; the SDK sends it and ignores the result.
        try:
            self.t.control_out(REQ_CHECK, 0, CHECK_PAYLOAD)
        except BrokenPipeError:
            return False
        return True

    def fpga_version(self) -> int:
        for _ in range(FPGA_VERSION_REPEATS):
            self._command(bytes([CMD_FPGA_VERSION, 0]))
        reply = self._reply()
        if len(reply) < 2:
            raise OSError(f"FPGA version reply too short: {reply.hex()}")
        return int.from_bytes(reply[:2], "little")

    def _read_calibration(self, address: int, count: int) -> bytes:
        self.t.control_out(REQ_COMMAND_BEGIN, 0, COMMAND_BEGIN_PAYLOAD)
        self.t.control_in(REQ_SPEED, 0, SPEED_REPLY_LEN)
        return self._read_exact(REQ_EEPROM, address, count * 2)

    def open(self) -> DeviceInfo:
        """Start-up sequence of the SDK (q.open): versions, ADC init, calibration."""
        self.check_connection()
        self.fpga = self.fpga_version()
        info = self._read_exact(REQ_EEPROM, INFO_ADDR, INFO_LEN)
        id_bytes = self._read_exact(REQ_ID, ID_ADDR, ID_LEN)
        for pause_ms, payload in INIT_REGISTERS:
            self._pause(pause_ms)
            self._command(payload)
        offsets = self._read_calibration(CAL_OFFSET_ADDR, protocol.CAL_OFFSET_LEN)
        raw_offsets = [int.from_bytes(offsets[2 * i:2 * i + 2], "little") for i in range(protocol.CAL_OFFSET_LEN)]
        self.stored_offsets = raw_offsets
        self.offsets_calibrated = raw_offsets[-1] == protocol.CAL_OFFSET_VALID
        self.cal_offsets = protocol.sanitize_offsets(raw_offsets)
        gains = self._read_calibration(CAL_GAIN_ADDR, protocol.CAL_GAIN_LEN)
        decode = protocol.decode_gains if self.full_gain_calibration else protocol.decode_gains_like_sdk
        self.cal_gains = protocol.sanitize_gains(decode(gains))
        self.pcb = protocol.pcb_number(info[PCB_VERSION_FIELD])
        self.info = DeviceInfo(self.fpga, _ascii(info[PCB_VERSION]), _ascii(info[SERIAL]), id_bytes.hex())
        return self.info

    def _adc_setup(self, s: Settings) -> None:
        for i, payload in enumerate(protocol.cmd_adc_setup(s, protocol.effective_timebase(s))):
            if i:
                self._pause(ADC_SETUP_PAUSE_MS)
            self._command(payload)

    def configure(self, s: Settings) -> int:
        """Apply settings and arm a capture (q.d); returns the sampling mode."""
        protocol.check_depth(s)
        mode = protocol.sampling_mode(s.mask, protocol.effective_timebase(s))
        self._command(protocol.cmd_mode(self.fpga))
        self._command(protocol.cmd_adc_trim(self.pcb, mode))
        self._command(protocol.cmd_window(s, self.fpga, mode))
        self._adc_setup(s)
        self._command(protocol.cmd_divider(s))
        self._command(protocol.cmd_window(s, self.fpga, mode))
        first, second = protocol.cmd_frontend(s)
        self._command(first)
        self._pause(FRONTEND_PAUSE_MS)
        self._command(second)
        self._pause(FRONTEND_SETTLE_MS)
        self._adc_setup(s)
        self._command(protocol.cmd_channel_select(s, mode))
        for ch in range(protocol.CHANNELS):
            self._command(protocol.cmd_channel_offset(self.cal_offsets, s, ch, mode))
        self._command(protocol.cmd_gain_calibration(self.cal_gains, s))
        self._command(protocol.cmd_trigger_level(s.trigger_level))
        if s.pulse_width_ns:
            # Byte 3 is 1 for a positive pulse (Scope.exe passes polarity == 0).
            self._command(protocol.cmd_trigger_mode(protocol.TRIGGER_PULSE, int(s.pulse_positive)))
            self._command(protocol.cmd_pulse_width(s.pulse_width_ns, s.pulse_condition))
        else:
            self._command(protocol.cmd_trigger_edge(s.slope))
        self._command(protocol.cmd_start(s.auto_sweep, s.roll))
        return mode

    def _read_pointer(self) -> int:
        self._command(protocol.cmd_pointer())
        reply = self._reply()
        if len(reply) < 5:
            raise OSError(f"pointer reply too short: {reply.hex()}")
        return protocol.parse_pointer(reply)

    def _read_block(self, n: int, samples: int) -> list:
        length = n * samples
        self._command(protocol.cmd_read(length))
        packet_size = self._packet_size()
        packets, received = [], 0
        for _ in range(-(-length // packet_size)):
            packet = self.t.bulk_in(packet_size)
            if not packet:
                break
            packets.append(packet)
            received += len(packet)
        if received < length:
            raise OSError(f"read: received {received} bytes, expected {length}")
        return protocol.deinterleave(packets, n, samples)

    def _by_channel(self, s: Settings, order: list, data: list, samples: int) -> dict:
        channels = {}
        for slot, ch in enumerate(order):
            if not s.enabled[ch]:
                continue
            codes = data[slot]
            if s.coupling[ch] == protocol.COUPLINGS.index("GND"):
                codes = [s.level[ch]] * samples
            channels[ch] = codes
        return channels

    def roll_read(self, s: Settings, state: "protocol.RollState") -> dict:
        """Fetch the samples written since the previous roll read (empty dict if none)."""
        plan = protocol.roll_step(state, self._read_pointer(), s.mask)
        if plan is None:
            return {}
        address, count, n = plan
        if count <= 0:
            return {}
        self._command(protocol.cmd_read_address(address))
        order, _ = protocol.read_layout(s.mask)
        return self._by_channel(s, order, self._read_block(n, count), count)

    def set_offset_dac(self, ch: int, dac: int) -> None:
        self._command(protocol.cmd_offset_dac(ch, dac))

    def rearm(self, s: Settings) -> None:
        self._command(protocol.cmd_start(s.auto_sweep))

    def read_status(self) -> int:
        self._command(protocol.cmd_status())
        reply = self._reply()
        if len(reply) < 2:
            raise OSError(f"status reply too short: {reply.hex()}")
        return reply[0] | reply[1] << 8

    def read_capture(self, s: Settings, status: int) -> Capture:
        """Fetch the buffer after the status reported it ready."""
        pointer = self._read_pointer()
        order, n = protocol.read_layout(s.mask)
        self._command(protocol.cmd_read_address(protocol.start_address(s, pointer, self.fpga)))
        channels = self._by_channel(s, order, self._read_block(n, s.depth), s.depth)
        return Capture(bool(status & protocol.STATUS_TRIGGERED), protocol.capture_rate(s), channels)

    def dds_calibration(self) -> float:
        return dds.calibration(self._read_calibration(dds.CAL_ADDR, dds.CAL_WORDS))

    def send(self, cmds: list) -> None:
        for cmd in cmds:
            self._command(cmd)

    def read_info(self) -> DeviceInfo:
        self.check_connection()
        version = self.fpga_version()
        info = self._read_exact(REQ_EEPROM, INFO_ADDR, INFO_LEN)
        id_bytes = self._read_exact(REQ_ID, ID_ADDR, ID_LEN)
        return DeviceInfo(
            fpga_version=version,
            pcb_version=_ascii(info[PCB_VERSION]),
            serial=_ascii(info[SERIAL]),
            driver_date=id_bytes.hex(),  # BCD, e.g. 20160531
        )


def _ascii(raw: bytes) -> str:
    return bytes(b for b in raw if b != 0xFF).decode("ascii", errors="replace")
