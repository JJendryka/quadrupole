import logging

from quadrupole.config import ControllerConfig
from quadrupole.controllers.controller import Controller
from quadrupole.device import Device, list_resources


class KeithleyController(Controller):
    def __init__(self, config):
        self.config: ControllerConfig = config

        self.device: Device | None = None
        self.address: str | None = config.address
        self.is_cc = False

        self.current = 0
        self.voltage = 0

        self.currentParam: str | None = None
        self.voltageParam: str | None = None

        ret = self.parseConfig()
        if ret is None:
            return None

    @staticmethod
    def getName():
        return "keithley"

    def getIsEditableDict(self) -> dict[str, bool]:
        if self.is_cc:
            return {
                "current": True,
                "voltage": False,
            }
        else:
            return {
                "current": False,
                "voltage": True,
            }

    @staticmethod
    def getUnitDict() -> dict[str, str]:
        return {
            "current": "A",
            "voltage": "V",
        }

    @staticmethod
    def getMinDict() -> dict[str, float]:
        return {}

    @staticmethod
    def getMaxDict() -> dict[str, float]:
        return {}

    def parseConfig(self):
        if "is_cc" in self.config.json:
            self.is_cc = self.config.json["is_cc"]
        else:
            logging.error('No "is_cc" parameter in keithley config')
            return None

        for param in self.config.params:
            if param.type == "current":
                self.currentParam = param.name
            elif param.type == "voltage":
                self.voltageParam = param.name

    def adjust(self, param: str, value: float) -> None:
        assert self.device is not None
        if param == self.currentParam and self.is_cc:
            self.current = value
            self.device.write(f"B{value:.2E},0,0X")
            self.device.write("H0X")
        elif param == self.voltageParam and not self.is_cc:
            self.voltage = value
            self.device.write(f"B{value:.2E},0,0X")
            self.device.write("H0X")
        else:
            logging.error("Wrong param name")

    def _setup(self) -> None:
        assert self.device is not None
        self.device.write("J0X")  # Restore default settings
        self.device.write("N0X")  # Standby mode
        self.device.write("G4,2,0X")  # Setup communication format
        self.device.write("S3")  # Linecycle integration

        if self.is_cc:
            self.device.write("F1,0X")  # Setup DC I Bias
            self.device.write("L1100,0X")  # Setup auto range
        else:
            self.device.write("F0,0X")  # Setup DC V Bias
            self.device.write("L1,0X")  # Setup auto range

    def connect(self) -> bool:
        if self.device is not None and self.device.is_connected:
            return True

        if self.address is not None:
            logging.info(f"Connecting to {self.address}")
            self.device = Device(self.address)
            if not self.device.connect():
                return False
            try:
                self._setup()
                return True
            except Exception:
                logging.exception(f"Failed to set up Keithley at {self.address}")
                return False

        # No address configured: fall back to scanning GPIB resources
        # (legacy behaviour).
        for resource in list_resources():
            if "GPIB" not in resource:
                continue
            logging.info(f"Connecting to {resource}")
            device = Device(resource)
            if not device.connect():
                continue
            try:
                self.device = device
                self._setup()
                return True
            except Exception:
                device.close()
                self.device = None
                return False
        return False

    def enable(self, state: bool):
        assert self.device is not None
        if state:
            self.device.write("N1X")
            self.device.write("H0X")
        else:
            self.device.write("N0X")
            self.device.write("H0X")

    def read(self, param: str) -> float:
        assert self.device is not None
        if param == self.voltageParam and self.is_cc:
            val = float(self.device.read().strip())
            return val
        elif param == self.voltageParam and not self.is_cc:
            return self.voltage

        elif param == self.currentParam and self.is_cc:
            return self.current
        elif param == self.currentParam and not self.is_cc:
            val = float(self.device.read().strip())
            return val
        return 0.0
