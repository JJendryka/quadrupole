import logging

from quadrupole.config import ControllerConfig
from quadrupole.controllers.controller import Controller
from quadrupole.device import Device


class SDMController(Controller):
    def __init__(self, config):
        self.config: ControllerConfig = config

        self.device: Device | None = None
        self.ip: str | None = None
        self.usb: str | None = None
        self.param: str | None = None
        self.type: str | None = None

        self.parseConfig()

    @staticmethod
    def getName():
        return "sdm"

    @staticmethod
    def getIsEditableDict() -> dict[str, bool]:
        return {
            "VDC": False,
            "VAC": False,
            "RES": False,
            "IDC": False,
            "IAC": False,
            "FREQ": False,
        }

    @staticmethod
    def getUnitDict() -> dict[str, str]:
        return {"VDC": "V", "VAC": "Vrms", "RES": "Ohm", "IDC": "A", "IAC": "Arms", "FREQ": "Hz"}

    @staticmethod
    def getMinDict() -> dict[str, float]:
        return {}

    @staticmethod
    def getMaxDict() -> dict[str, float]:
        return {}

    def parseConfig(self):
        if "ip" in self.config.json:
            self.ip = self.config.json["ip"]
        elif "usb" in self.config.json:
            self.usb = self.config.json["usb"]
        else:
            logging.error("No ip address or usb specified")
            return False

        for param in self.config.params:
            if param.type == "VDC":
                self.type = "VOLT:DC"
            elif param.type == "VAC":
                self.type = "VOLT:AC"
            elif param.type == "RES":
                self.type = "RES"
            elif param.type == "IDC":
                self.type = "CURR:DC"
            elif param.type == "IAC":
                self.type = "CURR:AC"
            elif param.type == "FREQ":
                self.type = "FREQ"
            else:
                logging.error(f"Invalid parameter name {param}")

        self.param = self.config.params[0].name

        return True

    def adjust(self, param: str, value: float) -> None:
        logging.error("No adjustable params")

    def connect(self) -> bool:
        self.device = Device(usb=self.usb, ip=self.ip)
        ret = self.device.connect()
        self.device.write(f"CONF:{self.type}")
        return ret

    def enable(self, state: bool):
        pass

    def read(self, param: str) -> float:
        if param == self.param:
            assert self.device is not None
            ret = self.device.ask("READ?")
            return float(ret)
        else:
            logging.error("Wrong param name")
            return 0.0
