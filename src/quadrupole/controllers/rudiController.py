import logging
import math
import struct

from quadrupole.config import ControllerConfig
from quadrupole.controllers.controller import Controller
from quadrupole.device import Device

# Modbus TCP function codes used by the Rudi PSU.
_FC_WRITE_SINGLE_REGISTER = 0x06
_FC_WRITE_MULTIPLE_REGISTERS = 0x10


class RudiController(Controller):
    """Rudi 4-channel PSU.

    The device speaks Modbus TCP (port 502).  It is reached as a raw
    VISA socket resource (``TCPIP0::<ip>::502::SOCKET``) through the
    shared :class:`quadrupole.device.Device` transport, so no separate
    Modbus library is needed; Modbus TCP frames are built and parsed
    directly over ``write_raw`` / ``read_raw``.
    """

    def __init__(self, config):
        self.config: ControllerConfig = config
        self.device: Device | None = None
        self.address: str | None = config.address
        self.visa_backend: str | None = getattr(config, "visa_backend", None)
        self.voltageParam: list[str | None] = [None, None, None, None]
        self.voltage: list[float] = [0, 0, 0, 0]
        self._transaction_id = 0

        self.parseConfig()

    @staticmethod
    def getName():
        return "rudi"

    @staticmethod
    def getIsEditableDict() -> dict[str, bool]:
        return {"voltage": True}

    @staticmethod
    def getUnitDict() -> dict[str, str]:
        return {"voltage": "V"}

    @staticmethod
    def getMinDict() -> dict[str, float]:
        return {"voltage": -1500}

    @staticmethod
    def getMaxDict() -> dict[str, float]:
        return {"voltage": 1500}

    def parseConfig(self):

        if self.address is None:
            logging.error('No VISA "address" specified')
            return False

        for param in self.config.params:
            assert param.json is not None
            if param.json.get("channel", 0) in [1, 2, 3, 4]:
                if param.type == "voltage":
                    self.voltageParam[param.json["channel"] - 1] = param.name
                else:
                    logging.error(f"Invalid parameter name {param}")
            else:
                logging.error(f"Not specified or invalid channel (should be 1, 2, 3, or 4) for param {param.name}")

        return True

    def adjust(self, param: str, value: float) -> None:
        if param == self.voltageParam[0]:
            self.setOutput(1, value)
            self.voltage[0] = value
        elif param == self.voltageParam[1]:
            self.setOutput(2, value)
            self.voltage[0] = value
        elif param == self.voltageParam[2]:
            self.setOutput(3, value)
            self.voltage[0] = value
        elif param == self.voltageParam[3]:
            self.setOutput(4, value)
            self.voltage[0] = value
        else:
            logging.error(f"Invalid param name: {param}")

    def connect(self) -> bool:
        logging.debug(f"Connecting to: {self.address}")
        self.device = Device(self.address, backend=self.visa_backend)
        ret = self.device.connect()
        if ret:
            logging.debug("Connected")
        return ret

    # -- Modbus TCP over the VISA socket ---------------------------------

    def _modbus_request(self, unit_id: int, function_code: int, data: bytes) -> bytes:
        """Send one Modbus TCP request and return the response PDU data."""
        assert self.device is not None
        self._transaction_id = (self._transaction_id + 1) & 0xFFFF
        # MBAP header: transaction id, protocol id (0), length, unit id.
        length = 1 + 1 + len(data)
        header = struct.pack(">HHHB", self._transaction_id, 0, length, unit_id)
        frame = header + bytes([function_code]) + data
        logging.debug(f"Modbus frame to unit {unit_id}: {frame.hex()}")
        self.device.write_raw(frame)

        # Response: 6-byte MBAP header (tid, protocol, length) followed
        # by `length` bytes (unit id + PDU).
        response = self._read_exactly(6)
        _tid, _protocol, resp_length = struct.unpack(">HHH", response)
        body = self._read_exactly(resp_length)
        resp_function = body[1]
        if resp_function == (function_code | 0x80):
            raise RuntimeError(f"Modbus exception {body[2]} from unit {unit_id}")
        if resp_function != function_code:
            raise RuntimeError(f"Unexpected Modbus function {resp_function} from unit {unit_id}")
        return body[2:]

    def _read_exactly(self, count: int) -> bytes:
        assert self.device is not None
        data = b""
        while len(data) < count:
            chunk = self.device.read_raw()
            if not chunk:
                raise RuntimeError("No data received from Rudi device")
            data += chunk
        return data[:count]

    def _write_single_register(self, unit_id: int, address: int, value: int) -> None:
        self._modbus_request(unit_id, _FC_WRITE_SINGLE_REGISTER, struct.pack(">HH", address, value))

    def _write_multiple_registers(self, unit_id: int, address: int, values: list[int]) -> None:
        data = struct.pack(">HHB", address, len(values), len(values) * 2)
        data += b"".join(struct.pack(">H", value) for value in values)
        self._modbus_request(unit_id, _FC_WRITE_MULTIPLE_REGISTERS, data)

    # -- Rudi protocol ----------------------------------------------------

    def changeMode(self, value):
        for unit_id in (1, 2, 3, 4):
            self._write_single_register(unit_id, 5, value)

    def enableOutputs(self):
        self.setOutput(1, self.voltage[0])
        self.setOutput(2, self.voltage[1])
        self.setOutput(3, self.voltage[2])
        self.setOutput(4, self.voltage[3])

    def setOutput(self, channel, value):
        self.voltage[channel - 1] = value

        mode = 7
        if value >= 0:
            if value < 1500:
                mode = 5
            else:
                mode = 3
        else:
            if value > -1500:
                mode = 6
            else:
                mode = 4
        self._write_single_register(channel, 5, mode)

        voltage_millivolts = int(math.fabs(value) * 1000) & 0xFFFFFFFF
        # uint32 as two big-endian 16-bit registers (high word first),
        # matching pyModbusTCP's long_list_to_word(..., big_endian=True).
        words = [(voltage_millivolts >> 16) & 0xFFFF, voltage_millivolts & 0xFFFF]
        self._write_multiple_registers(channel, 2, words)

    def enable(self, state: bool):
        if state:
            self.enableOutputs()
        else:
            self.changeMode(7)

    def read(self, param: str) -> float:
        if param == self.voltageParam[0]:
            return self.voltage[0]
        elif param == self.voltageParam[1]:
            return self.voltage[1]
        elif param == self.voltageParam[2]:
            return self.voltage[2]
        elif param == self.voltageParam[3]:
            return self.voltage[3]
        else:
            logging.error(f"Invalid param name: {param}")
            return 0.0
