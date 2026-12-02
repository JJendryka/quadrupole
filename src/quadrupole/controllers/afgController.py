import logging

from quadrupole.config import ControllerConfig
from quadrupole.controllers.controller import Controller
from quadrupole.device import Device, list_resources


class AFGController(Controller):
    def __init__(self, config):
        self.config: ControllerConfig = config
        self.device: Device | None = None
        self.address: str | None = config.address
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
        return "afg"

    @staticmethod
    def getIsEditableDict() -> dict[str, bool]:
        return {"amplitude": True, "offset": True, "frequency": True}

    @staticmethod
    def getUnitDict() -> dict[str, str]:
        return {"amplitude": "Vpp", "offset": "V", "frequency": "Hz"}

    @staticmethod
    def getMinDict() -> dict[str, float]:
        return {"amplitude": 0.001, "offset": -4.999, "frequency": 1e-6}

    @staticmethod
    def getMaxDict() -> dict[str, float]:
        return {"amplitude": 9.999, "offset": 4.999, "frequency": 60e6}

    def parseConfig(self):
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

        if self.address is not None:
            self.device = Device(self.address)
            if not self.device.connect():
                return False
            resp = self.device.query("*IDN?")
            if "AFG1062" in resp:
                logging.info("TEK: Connected")
                self.prepare()
                return True
            logging.error(f"Unexpected device at {self.address}: {resp}")
            self.device.close()
            self.device = None
            return False

        # No address configured: fall back to scanning USB resources
        # for an AFG1062 (legacy behaviour).
        for resource in list_resources():
            if "USB" not in resource:
                continue
            logging.info(f"TEK: Connecting to: {resource}")
            device = Device(resource)
            if not device.connect():
                continue
            resp = device.query("*IDN?")
            if "AFG1062" in resp:
                logging.info("TEK: Connected")
                self.device = device
                self.prepare()
                return True
            device.close()
        return False

    def adjust(self, param: str, value: float) -> None:
        assert self.device is not None
        if param == self.amplitudeParam[0]:
            self.amplitude[0] = value
            self.device.write(f"SOURce1:VOLTage:LEVel:IMMediate:AMPLitude {int(value * 1000):.0f}mVpp")
        elif param == self.amplitudeParam[1]:
            self.amplitude[1] = value
            self.device.write(f"SOURce2:VOLTage:LEVel:IMMediate:AMPLitude {int(value * 1000):.0f}mVpp")
        elif param == self.offsetParam[0]:
            self.offset[0] = value
            self.device.write(f"SOURce1:VOLTage:LEVel:IMMediate:OFFSet {int(value * 1000):.0f}mV")
        elif param == self.offsetParam[1]:
            self.offset[1] = value
            self.device.write(f"SOURce2:VOLTage:LEVel:IMMediate:OFFSet {int(value * 1000):.0f}mV")
        elif param == self.frequencyParam[0]:
            self.frequency[0] = value
            self.device.write(f"SOURce1:FREQuency:FIXed {value:.0f}Hz")
        elif param == self.frequencyParam[1]:
            self.frequency[1] = value
            self.device.write(f"SOURce2:FREQuency:FIXed {value:.0f}Hz")

    def prepare(self) -> None:
        assert self.device is not None
        if "waveformOne" in self.config.json:
            self.device.write(f"SOURce1:FUNCtion:SHAPe {self.config.json['waveformOne']}")
        if "waveformTwo" in self.config.json:
            self.device.write(f"SOURce2:FUNCtion:SHAPe {self.config.json['waveformTwo']}")

    def enable(self, state: bool):
        assert self.device is not None
        if state:
            self.device.write("OUTPut1:STATe ON")
            self.device.write("OUTPut2:STATe ON")

        else:
            self.device.write("OUTPut1:STATe OFF")
            self.device.write("OUTPut2:STATe OFF")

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
