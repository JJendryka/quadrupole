import logging

import pyvisa.constants

from quadrupole.controllers.controller import Controller
from quadrupole.device import Device


class PressureController(Controller):
    def __init__(self, config):
        self.device: Device | None = None
        self.address: str | None = config.address
        self.visa_backend: str | None = getattr(config, "visa_backend", None)
        self.name: str | None = None
        self.config = config
        self.parseConfig()

    def parseConfig(self):
        for param in self.config.params:
            if param.type == "pressure":
                self.name = param.name
        if self.address is None:
            logging.error('No VISA "address" specified')
            return False
        return True

    @staticmethod
    def getName():
        return "pressure"

    @staticmethod
    def getIsEditableDict() -> dict[str, bool]:
        return {
            "pressure": False,
        }

    @staticmethod
    def getUnitDict() -> dict[str, str]:
        return {
            "pressure": "mbar",
        }

    @staticmethod
    def getMinDict() -> dict[str, float]:
        return {}

    @staticmethod
    def getMaxDict() -> dict[str, float]:
        return {}

    def read(self, param: str) -> float:
        if param == self.name:
            logging.debug(f"Reading from pressure gauge. {self.address} {self.name}")
            assert self.device is not None
            self.device.write("PRI?")
            ret = self.device.read()
            logging.debug(ret)
            if ">" in ret:
                ret = float(ret.split(">")[1][:-6])
            else:
                ret = float(ret.split(" ")[1][:-6])
            return ret
        return 0.0

    def adjust(self, param: str, value: float) -> None:
        if param == self.name:
            if value > 2e-2:
                value = 2e-2
            assert self.device is not None
            self.device.write(f"PRS={value:.2E}")

    def connect(self) -> bool:
        self.device = Device(
            self.address,
            backend=self.visa_backend,
            timeout=1000,
            baud_rate=9600,
            data_bits=8,
            parity=pyvisa.constants.Parity.none,
            stop_bits=pyvisa.constants.StopBits.one,
            write_termination="\r\n",
            read_termination="\n",
        )
        return self.device.connect()
