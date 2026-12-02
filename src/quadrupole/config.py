import json
import logging
from pathlib import Path
from typing import Any

from quadrupole.device import visa_address_from_ip, visa_address_from_port, visa_address_from_usb


class Config:
    def __init__(self, filename: str | Path):
        self.name: str | None = None
        self.defaults: dict[str, Any] = {}
        self.controllers: list[ControllerConfig] = []

        self.json: dict[str, Any] | None = self.load_config(filename)
        if self.json is None:
            return

        self.parse_controllers()
        if "defaults" in self.json:
            self.defaults = self.json["defaults"]

        logging.info("Parsed config")

    @staticmethod
    def load_config(filename: str | Path) -> dict[str, Any] | None:
        try:
            with open(filename) as f:
                data = json.load(f)
            logging.info("Loaded config file")
            return data
        except OSError:
            logging.critical(f"Couldn't load config file: {filename}")
            return None

    def parse_controllers(self) -> None:
        assert self.json is not None
        if "controllers" in self.json and isinstance(self.json["controllers"], list):
            for controller in self.json["controllers"]:
                if not isinstance(controller, dict):
                    logging.error(f"Omitting invalid controller entry (expected object): {controller!r}")
                    continue
                try:
                    self.controllers.append(ControllerConfig(controller, self))
                except Exception:
                    logging.exception("Failed to parse controller config; omitting it")
                    continue
        elif "controllers" not in self.json:
            logging.error('No "controllers" list in config file')
        elif not isinstance(self.json["controllers"], list):
            logging.error('"controllers" object in config file is not a list')


class ControllerConfig:
    def __init__(self, json: dict[str, Any], parent: Config):
        self.type: str | None = None
        self.address: str | None = None
        self.params: list[ParamConfig] = []

        self.json = json
        self.parent = parent

        self.parse()

        logging.info(f"Parsed config for {self.type} controller")

    def parse(self) -> None:
        if "type" in self.json:
            self.type = self.json["type"]
        else:
            logging.error("No type specified for one of the controllers")

        self.address = self._parse_address()

        if "params" in self.json and isinstance(self.json["params"], list):
            for param in self.json["params"]:
                if not isinstance(param, dict):
                    logging.error(f"Omitting invalid param entry (expected object): {param!r}")
                    continue
                try:
                    self.params.append(ParamConfig(param, self))
                except Exception:
                    logging.exception("Failed to parse param config; omitting it")
                    continue
        elif "params" not in self.json:
            logging.error(f'No "params" list in config for {self.type} controller')
        elif not isinstance(self.json["params"], list):
            logging.error(f'"params" object in config for {self.type} controller is not a list')

    def _parse_address(self) -> str | None:
        """Return the VISA resource address for this controller.

        Canonical config key is ``address`` (aliases ``visa_address``
        and ``resource`` are also accepted), e.g.
        ``TCPIP0::192.168.1.4::inst0::INSTR``,
        ``USB0::0xF4EC::0x1430::...::0::INSTR``,
        ``ASRLCOM3::INSTR`` or ``TCPIP0::169.254.100.22::502::SOCKET``.

        Legacy ``ip`` / ``usb`` / ``port`` keys are converted to the
        equivalent VISA address with a deprecation warning, so old
        local configs keep working.
        """
        for key in ("address", "visa_address", "resource"):
            if key in self.json:
                return self.json[key]
        if "ip" in self.json:
            logging.warning(
                f'Deprecated "ip" key in {self.type} controller config; '
                'use "address" with a VISA resource string instead'
            )
            if self.type == "rudi":
                # Rudi speaks Modbus TCP, reached as a raw VISA socket.
                return f"TCPIP0::{self.json['ip']}::502::SOCKET"
            return visa_address_from_ip(self.json["ip"])
        if "usb" in self.json:
            logging.warning(
                f'Deprecated "usb" key in {self.type} controller config; '
                'use "address" with a VISA resource string instead'
            )
            return visa_address_from_usb(self.json["usb"])
        if "port" in self.json:
            logging.warning(
                f'Deprecated "port" key in {self.type} controller config; '
                'use "address" with a VISA resource string instead'
            )
            return visa_address_from_port(self.json["port"])
        return None


class ParamConfig:
    def __init__(
        self,
        json: dict[str, Any] | None = None,
        parent: ControllerConfig | None = None,
    ):
        self.type: str | None = None
        self.name: str | None = None
        self.unit: str | None = None
        self.editable: bool | None = None

        self.json = json
        self.parent: ControllerConfig | None = parent

        self.default: float | None = None
        self.min: float | None = None
        self.max: float | None = None
        self.eval_set: str | None = None
        self.eval_get: str | None = None

        self.depending: bool = False

        if self.json is not None:
            self.parse()
            logging.info(f"Parsed config for {self.name} parameter")

    def parse(self) -> None:
        assert self.json is not None
        assert self.parent is not None
        if "type" in self.json:
            self.type = self.json["type"]
        else:
            logging.error(f"No type specified for one of the params in {self.parent.type} controller")

        if "name" in self.json:
            self.name = self.json["name"]
        else:
            logging.error(f"No name specified for one of the params in {self.parent.type} controller")

        self.default = self.json.get("default", 0)
        self.min = self.json.get("min", None)
        self.max = self.json.get("max", None)
        self.eval_set = self.json.get("eval_set", None)
        self.eval_get = self.json.get("eval_get", None)
        self.unit = self.json.get("unit", None)

        if self.eval_set is not None:
            if "a" in self.eval_set or "b" in self.eval_set or "c" in self.eval_set:
                self.depending = True
