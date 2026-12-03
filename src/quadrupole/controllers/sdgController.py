"""Siglent SDG series function/arbitrary waveform generator controller.

Covers the dual-channel SDG family (SDG1000X, SDG2000X, SDG6000X, …)
over SCPI via the shared VISA transport in
[`src/quadrupole/device.py`](src/quadrupole/device.py).

Config example (``type`` is ``"sdg"``)::

    {
        "type": "sdg",
        "address": "TCPIP0::192.168.1.10::inst0::INSTR",
        "waveformOne": "SINE",
        "waveformTwo": "SQUARE",
        "params": [
            { "type": "frequency", "channel": 1, "name": "Frequency 1" },
            { "type": "amplitude", "channel": 1, "name": "Amplitude 1" },
            { "type": "offset", "channel": 1, "name": "Offset 1" },
            { "type": "frequency", "channel": 2, "name": "Frequency 2" },
            { "type": "amplitude", "channel": 2, "name": "Amplitude 2" },
            { "type": "offset", "channel": 2, "name": "Offset 2" }
        ]
    }

Waveform is set once at connect time from the controller config
(see :meth:`SDGController.prepare`); it is not a sweepable numeric
parameter. Accepted values (case-insensitive): ``SINE``, ``SQUARE``,
``RAMP``, ``PULSE``, ``NOISE``, ``DC``, ``ARB``. ``ARB`` selects the
arbitrary-waveform mode; loading a specific arbitrary waveform file
is not handled here.

SCPI commands used (channel prefix ``C1:`` / ``C2:``)::

    C1:BSWV WVTYPE,SINE     waveform type (from config)
    C1:BSWV FRQ,<Hz>        frequency
    C1:BSWV AMP,<Vpp>       amplitude (peak-to-peak)
    C1:BSWV OFST,<V>        DC offset
    C1:OUTP ON|OFF          output enable

Default limits below span the SDG family (amplitude 2 mVpp–10 Vpp,
offset ±5 V, frequency 1 µHz–200 MHz). They are only UI defaults:
override ``min`` / ``max`` per param in the config for a specific
model (e.g. SDG1000X tops out at 20–50 MHz, SDG6000X reaches
500 MHz+). Note the hardware also enforces
``|offset| + amplitude / 2 <= 5 V`` (10 Vpp peak limit).
"""

import logging

from quadrupole.config import ControllerConfig
from quadrupole.controllers.controller import Controller
from quadrupole.device import Device

# Waveform types accepted by the SDG ``BSWV WVTYPE`` command.
VALID_WAVEFORMS = frozenset({"SINE", "SQUARE", "RAMP", "PULSE", "NOISE", "DC", "ARB"})

# Common aliases mapped to the canonical SCPI spelling.
WAVEFORM_ALIASES = {"SIN": "SINE", "SQU": "SQUARE"}


class SDGController(Controller):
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
        return "sdg"

    @staticmethod
    def getIsEditableDict() -> dict[str, bool]:
        return {"amplitude": True, "offset": True, "frequency": True}

    @staticmethod
    def getUnitDict() -> dict[str, str]:
        return {"amplitude": "Vpp", "offset": "V", "frequency": "Hz"}

    @staticmethod
    def getMinDict() -> dict[str, float]:
        return {"amplitude": 0.002, "offset": -5, "frequency": 1e-6}

    @staticmethod
    def getMaxDict() -> dict[str, float]:
        return {"amplitude": 10, "offset": 5, "frequency": 200e6}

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
                    logging.error(f"Invalid parameter type {param.type} for param {param.name}")
            else:
                logging.error(f"Not specified or invalid channel (should be 1 or 2) for param {param.name}")

        self._parseWaveforms()

        return True

    def _parseWaveforms(self) -> None:
        """Read waveform selection(s) from the controller config.

        Primary (AFG-compatible) keys are ``waveformOne`` / ``waveformTwo``.
        Also accepted, in increasing order of precedence:
        ``waveform`` (channel 1 shorthand), ``waveforms`` as a list
        ``[ch1, ch2]`` or dict keyed by ``"1"``/``"2"``/``"C1"``/``"C2"``,
        and ``waveform1`` / ``waveform2``.
        """
        cfg = self.config.json

        if "waveform" in cfg:
            self._setWaveform(0, cfg["waveform"])

        if "waveforms" in cfg:
            waveforms = cfg["waveforms"]
            if isinstance(waveforms, list):
                for channel, value in enumerate(waveforms[:2]):
                    self._setWaveform(channel, value)
            elif isinstance(waveforms, dict):
                for key, value in waveforms.items():
                    channel = self._waveformChannel(key)
                    if channel is not None:
                        self._setWaveform(channel, value)
                    else:
                        logging.error(f"Invalid waveform channel key {key!r} in sdg config")
            else:
                logging.error('"waveforms" in sdg config should be a list or dict')

        if "waveform1" in cfg:
            self._setWaveform(0, cfg["waveform1"])
        if "waveform2" in cfg:
            self._setWaveform(1, cfg["waveform2"])

        if "waveformOne" in cfg:
            self._setWaveform(0, cfg["waveformOne"])
        if "waveformTwo" in cfg:
            self._setWaveform(1, cfg["waveformTwo"])

    @staticmethod
    def _waveformChannel(key: object) -> int | None:
        """Map a ``waveforms`` dict key to a 0-based channel index."""
        if isinstance(key, int) and key in (1, 2):
            return key - 1
        if isinstance(key, str):
            normalized = key.strip().upper().removeprefix("CHANNEL").removeprefix("C")
            if normalized in ("1", "2"):
                return int(normalized) - 1
        return None

    def _setWaveform(self, channel: int, value: object) -> None:
        """Validate/normalize one waveform entry into ``self.waveform``."""
        if not isinstance(value, str):
            logging.error(f"Invalid waveform {value!r} for sdg channel {channel + 1} (should be a string)")
            return
        waveform = WAVEFORM_ALIASES.get(value.strip().upper(), value.strip().upper())
        if waveform not in VALID_WAVEFORMS:
            logging.error(
                f"Invalid waveform {value!r} for sdg channel {channel + 1} "
                f"(should be one of {', '.join(sorted(VALID_WAVEFORMS))})"
            )
            return
        self.waveform[channel] = waveform

    def connect(self) -> bool:
        if self.device is not None and self.device.is_connected:
            return True

        if self.address is None:
            logging.error('No VISA "address" specified')
            return False

        self.device = Device(self.address, backend=self.visa_backend)
        if not self.device.connect():
            return False
        resp = self.device.query("*IDN?")
        if "SDG" in resp:
            logging.info("SDG: Connected")
            self.prepare()
            return True
        logging.error(f"Unexpected device at {self.address}: {resp}")
        self.device.close()
        self.device = None
        return False

    def adjust(self, param: str, value: float) -> None:
        assert self.device is not None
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
        else:
            logging.error(f"Invalid param name {param}")

    def set_frequency(self, frequency: float, channel: int) -> None:
        assert self.device is not None
        self.device.write(f"C{channel}:BSWV FRQ,{frequency:.10g}")

    def set_amplitude(self, amplitude: float, channel: int) -> None:
        assert self.device is not None
        self.device.write(f"C{channel}:BSWV AMP,{amplitude:.10g}")

    def set_offset(self, offset: float, channel: int) -> None:
        assert self.device is not None
        self.device.write(f"C{channel}:BSWV OFST,{offset:.10g}")

    def set_waveform(self, waveform: str, channel: int) -> None:
        assert self.device is not None
        self.device.write(f"C{channel}:BSWV WVTYPE,{waveform}")

    def prepare(self) -> None:
        """Apply the waveform(s) selected in the config, if any."""
        assert self.device is not None
        for channel, waveform in enumerate(self.waveform, start=1):
            if waveform is not None:
                self.set_waveform(waveform, channel)

    def enable(self, state: bool):
        assert self.device is not None
        self.device.write(f"C1:OUTP {'ON' if state else 'OFF'}")
        self.device.write(f"C2:OUTP {'ON' if state else 'OFF'}")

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
