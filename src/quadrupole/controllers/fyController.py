import logging

import pyvisa.constants

from quadrupole.config import ControllerConfig
from quadrupole.controllers.controller import Controller
from quadrupole.device import Device

EOL = "\x0a"


class FYController(Controller):
    def __init__(self, config):
        self.config: ControllerConfig = config
        self.device: Device | None = None
        self.address: str | None = config.address
        self.visa_backend: str | None = getattr(config, "visa_backend", None)
        self.amplitudeParam: list[str | None] = [None, None]
        self.offsetParam: list[str | None] = [None, None]
        self.frequencyParam: list[str | None] = [None, None]

        self.amplitude: list[float] = [0, 0]
        self.offset: list[float] = [0, 0]
        self.frequency: list[float] = [0, 0]

        self.waveform: list[str | None] = [None, None]

        self.parseConfig()

    @staticmethod
    def getName():
        return "fy"

    @staticmethod
    def getIsEditableDict() -> dict[str, bool]:
        return {"amplitude": True, "offset": True, "frequency": True}

    @staticmethod
    def getUnitDict() -> dict[str, str]:
        return {"amplitude": "Vpp", "offset": "V", "frequency": "Hz"}

    @staticmethod
    def getMinDict() -> dict[str, float]:
        return {"amplitude": 0, "offset": -12, "frequency": 0}

    @staticmethod
    def getMaxDict() -> dict[str, float]:
        return {"amplitude": 24, "offset": 12, "frequency": 60e6}

    def parseConfig(self):
        if self.address is None:
            logging.error('No VISA "address" specified')
            return False
        for param in self.config.params:
            assert param.json is not None
            if param.json.get("channel", 0) == 1 or param.json.get("channel", 0) == 2:
                if param.type == "amplitude":
                    self.amplitudeParam[param.json["channel"] - 1] = param.name
                elif param.type == "offset":
                    self.offsetParam[param.json["channel"] - 1] = param.name
                elif param.type == "frequency":
                    self.frequencyParam[param.json["channel"] - 1] = param.name
                else:
                    logging.error(f"Invalid parameter name {param}")
            else:
                logging.error(f"Not specified or invalid channel (should be 1 or 2) for param {param.name}")

        return True

    def connect(self) -> bool:
        if self.device is not None and self.device.is_connected:
            return True
        self.device = Device(
            self.address,
            backend=self.visa_backend,
            timeout=5000,
            baud_rate=115200,
            data_bits=8,
            parity=pyvisa.constants.Parity.none,
            stop_bits=pyvisa.constants.StopBits.one,
            write_termination=EOL,
            read_termination=EOL,
        )
        return self.device.connect()

    def adjust(self, param: str, value: float) -> None:
        if param == self.amplitudeParam[0]:
            self.amplitude[0] = value
            self.set_amplitude(value, 1)
        elif param == self.amplitudeParam[1]:
            self.amplitude[1] = value
            self.set_amplitude(value, 2)
        elif param == self.offsetParam[0]:
            self.offset[0] = value
            self.set_offset(value, 1)
        elif param == self.offsetParam[1]:
            self.offset[1] = value
            self.set_offset(value, 2)
        elif param == self.frequencyParam[0]:
            self.frequency[0] = value
            self.set_frequency(value, 1)
        elif param == self.frequencyParam[1]:
            self.frequency[1] = value
            self.set_frequency(value, 2)

    def send_command(self, command, channel):
        channel = "M" if channel == 1 else "F"
        cmd = "W" + channel + command
        logging.debug(f"Command send: {cmd}")
        assert self.device is not None
        self.device.write(cmd)

    def set_frequency(self, frequency, channel):
        self.send_command("F%014u" % (int(frequency * 1e6) / 1e6), channel)  # noqa: UP031 - instrument protocol format

    def set_amplitude(self, amplitude, channel):
        self.send_command("A%.2f" % amplitude, channel)  # noqa: UP031 - instrument protocol format

    def set_offset(self, offset, channel):
        self.send_command("O%.2f" % offset, channel)  # noqa: UP031 - instrument protocol format

    def enable(self, state: bool):
        if state:
            self.send_command("N1", 1)
            self.send_command("N1", 2)
        else:
            self.send_command("N0", 1)
            self.send_command("N0", 2)

    def read(self, param: str) -> float:
        if param == self.amplitudeParam[0]:
            return self.amplitude[0]
        elif param == self.amplitudeParam[1]:
            return self.amplitude[1]
        elif param == self.offsetParam[0]:
            return self.offset[0]
        elif param == self.offsetParam[1]:
            return self.offset[1]
        elif param == self.frequencyParam[0]:
            return self.frequency[0]
        elif param == self.frequencyParam[1]:
            return self.frequency[1]
        else:
            logging.error(f"Invalid param name {param}")
            return 0.0
