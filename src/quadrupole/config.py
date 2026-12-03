import ast
import json
import logging
from pathlib import Path
from typing import Any

from quadrupole.device import (
    DEFAULT_VISA_BACKEND,
    normalize_visa_backend,
    visa_address_from_ip,
    visa_address_from_port,
    visa_address_from_usb,
)

#: Config keys that select the PyVISA backend, in priority order.
#: Canonical key is ``visa_backend``; the others are accepted aliases.
VISA_BACKEND_KEYS = ("visa_backend", "visaBackend", "pyvisa_backend", "pyvisaBackend", "backend")


def visa_backend_from_dict(data: dict[str, Any] | None) -> str | None:
    """Return the normalised PyVISA backend from a config dict, if set.

    Checks :data:`VISA_BACKEND_KEYS` in order and returns ``None``
    when none is present (so callers can fall through to the next
    precedence level). Non-string values are ignored with a warning.
    """
    if not isinstance(data, dict):
        return None
    for key in VISA_BACKEND_KEYS:
        if key in data:
            value = data[key]
            if value is None:
                return None
            if not isinstance(value, str):
                logging.warning(f"Ignoring non-string VISA backend {value!r} under key {key!r}")
                return None
            return normalize_visa_backend(value)
    return None


# Names that cannot be used for a virtual parameter: ``x`` is the input
# value in ``eval_set`` / ``eval_get`` expressions and ``Delay`` /
# ``Sweep Delay`` are the built-in editable parameters added by the
# executor.
RESERVED_VIRTUAL_NAMES = frozenset({"x", "Delay", "Sweep Delay"})

# Legacy fixed virtual parameters (``uses_a`` .. ``uses_d``).
LEGACY_VIRTUAL_NAMES = ("a", "b", "c", "d")


def referenced_names(expression: str | None) -> set[str]:
    """Return the variable names referenced by an ``eval_*`` expression.

    Uses the AST so that e.g. ``"amplitude"`` does not count as a
    reference to a virtual parameter named ``"a"`` (the old substring
    check did). Returns an empty set for ``None`` or unparseable input.
    """
    if not expression:
        return set()
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        return set()
    return {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}


def expression_depends_on(expression: str | None, names: set[str] | frozenset[str]) -> bool:
    """Return True if ``expression`` references any name in ``names``."""
    return bool(referenced_names(expression) & set(names))


# Strings that mean "repeat forever" in a ``repeat`` config value.
INFINITE_REPEAT_STRINGS = frozenset({"inf", "infinity", "infinite", "∞", "unlimited", "forever"})


def parse_repeat_count(value: Any, default: int = 1) -> int | None:
    """Normalise a ``repeat`` config value to a repeat count.

    Returns an ``int >= 1`` for a finite number of repetitions, or
    ``None`` for "repeat indefinitely" (until stopped manually).

    Accepted forms (all equivalent where applicable)::

        "repeat": 3                          # run 3 times in total
        "repeat": {"count": 3}               # same, object form
        "repeat": {"repeats": 3}             # alias keys also accepted
        "repeat": "infinity"                 # run forever
        "repeat": {"infinite": true}         # run forever
        "repeat": null                       # run forever
        "repeat": 0                          # run forever

    ``1`` (the default when the key is absent) means "run once", i.e.
    the historical behaviour. Unparseable values fall back to
    ``default`` and are logged.
    """
    # ``bool`` is a subclass of ``int``; handle it explicitly so that
    # ``true``/``false`` are not silently read as ``1``/``0``.
    if isinstance(value, bool):
        return None if value else default
    if value is None:
        return None
    if isinstance(value, int):
        return value if value >= 1 else None
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):  # NaN / ±inf
            return None
        return int(value) if value >= 1 else None
    if isinstance(value, str):
        text = value.strip().lower()
        if text in INFINITE_REPEAT_STRINGS:
            return None
        try:
            number = int(text)
        except ValueError:
            try:
                number = int(float(text))
            except ValueError:
                logging.warning(f"Invalid repeat value {value!r}; falling back to {default}")
                return default
        return number if number >= 1 else None
    if isinstance(value, dict):
        if value.get("infinite") is True or value.get("infinity") is True:
            return None
        for key in ("count", "repeats", "times", "n", "value"):
            if key in value:
                return parse_repeat_count(value[key], default=default)
        logging.warning(f"Invalid repeat value {value!r}; falling back to {default}")
        return default
    logging.warning(f"Invalid repeat value {value!r}; falling back to {default}")
    return default


class Config:
    def __init__(
        self,
        filename: str | Path,
        visa_backend: str | None = None,
        backend: str | None = None,
    ):
        self.name: str | None = None
        self.defaults: dict[str, Any] = {}
        self.controllers: list[ControllerConfig] = []
        self.virtual_params: list[VirtualParamConfig] = []
        # Explicit backend override (e.g. from the ``--visa-backend``
        # CLI flag). ``None`` means "not specified": fall back to the
        # config file value, then to ``DEFAULT_VISA_BACKEND``.
        # ``backend`` is an alias for ``visa_backend``.
        override = visa_backend if visa_backend is not None else backend
        self._visa_backend_override: str | None = normalize_visa_backend(override) if override is not None else None

        self.json: dict[str, Any] | None = self.load_config(filename)
        if self.json is None:
            return

        if isinstance(self.json.get("name"), str):
            self.name = self.json["name"]

        if "defaults" in self.json and isinstance(self.json["defaults"], dict):
            self.defaults = self.json["defaults"]

        # Virtual parameters must be parsed before controllers so that
        # ParamConfig can tell whether an eval expression depends on one,
        # and before the post-pass that recomputes ``depending`` flags.
        self.parse_virtual_params()
        self.parse_controllers()
        self._drop_colliding_virtual_params()
        self._update_depending_flags()

        logging.info("Parsed config")

    @property
    def virtual_param_names(self) -> set[str]:
        return {vp.name for vp in self.virtual_params}

    @property
    def visa_backend(self) -> str:
        """PyVISA backend for all instruments (normalised).

        Precedence: explicit override (``--visa-backend`` CLI flag /
        ``Config(..., visa_backend=...)``) > top-level
        ``visa_backend`` key > ``defaults.visa_backend`` > the
        default ``"@py"`` (pyvisa-py). Per-controller
        ``visa_backend`` keys override this for that controller
        only (see :class:`ControllerConfig`).
        """
        override = getattr(self, "_visa_backend_override", None)
        if override is not None:
            return override
        for source in (self.json or {}, self.defaults):
            backend = visa_backend_from_dict(source)
            if backend is not None:
                return backend
        return DEFAULT_VISA_BACKEND

    @visa_backend.setter
    def visa_backend(self, value: str | None) -> None:
        self._visa_backend_override = normalize_visa_backend(value) if value is not None else None

    @property
    def backend(self) -> str:
        """Alias for :attr:`visa_backend`."""
        return self.visa_backend

    @property
    def repeat_count(self) -> int | None:
        """Repeat count from ``defaults.repeat`` (or top-level ``repeat``).

        ``int >= 1`` for a finite number of repetitions, ``None`` for
        infinite repetition, ``1`` when not configured. See
        :func:`parse_repeat_count` for the accepted forms.
        """
        for source in (self.defaults, self.json or {}):
            for key in ("repeat", "repeats", "repeatCount"):
                if key in source:
                    return parse_repeat_count(source[key])
        return 1

    @staticmethod
    def load_config(filename: str | Path) -> dict[str, Any] | None:
        try:
            # Explicit UTF-8: on Windows the locale default (e.g. cp1252)
            # would corrupt non-ASCII config content such as "°C".
            with open(filename, encoding="utf-8") as f:
                data = json.load(f)
            logging.info("Loaded config file")
            return data
        except OSError:
            logging.critical(f"Couldn't load config file: {filename}")
            return None
        except json.JSONDecodeError:
            logging.critical(f"Config file is not valid JSON: {filename}")
            return None

    def parse_virtual_params(self) -> None:
        """Parse the ``virtual_params`` section (plus legacy ``uses_*``).

        Canonical form is a list, one entry per virtual parameter::

            "virtual_params": [
                {"name": "freq", "default": 1000, "unit": "Hz"},
                {"name": "amp", "label": "Amplitude", "default": 1}
            ]

        Short forms are also accepted::

            "virtual_params": ["a", "b"]
            "virtual_params": {"a": 0, "b": {"default": 1, "unit": "V"}}

        ``name`` is the identifier used in ``eval_set`` / ``eval_get``
        expressions, sweep ``param`` fields and file-sweep headers, so it
        must be a valid Python identifier (and not ``x``, ``Delay`` or
        ``Sweep Delay``).
        ``label`` is an optional human-readable display name shown in
        the GUI instead of ``name``. ``default`` falls back to a numeric
        ``defaults[name]`` entry, then to ``0``. ``unit`` defaults to
        ``"-"`` and ``editable`` to ``True``.

        Legacy ``"uses_a": true`` .. ``"uses_d": true`` keys are still
        honoured (with a deprecation warning) and add the corresponding
        ``a`` .. ``d`` virtual parameter if not already present.
        """
        assert self.json is not None
        entries: list[tuple[str, dict[str, Any]]] = []

        raw = self.json.get("virtual_params")
        if raw is None:
            pass
        elif isinstance(raw, list):
            for item in raw:
                if isinstance(item, str):
                    entries.append((item, {}))
                elif isinstance(item, dict):
                    name = item.get("name") or item.get("id") or item.get("variable")
                    if not isinstance(name, str):
                        logging.error(f"Omitting virtual param without a name: {item!r}")
                        continue
                    entries.append((name, item))
                else:
                    logging.error(f"Omitting invalid virtual param entry (expected string or object): {item!r}")
        elif isinstance(raw, dict):
            for name, opts in raw.items():
                if isinstance(opts, (int, float)):
                    entries.append((name, {"default": opts}))
                elif isinstance(opts, dict):
                    entries.append((name, opts))
                elif opts is None:
                    entries.append((name, {}))
                else:
                    logging.error(f"Omitting invalid virtual param entry for {name!r}: {opts!r}")
        else:
            logging.error('"virtual_params" in config should be a list or an object')

        for letter in LEGACY_VIRTUAL_NAMES:
            if self.json.get(f"uses_{letter}", False):
                logging.warning(
                    f'Deprecated "uses_{letter}" key in config; '
                    f'use "virtual_params" with {{"name": "{letter}"}} instead'
                )
                if letter not in {name for name, _ in entries}:
                    entries.append((letter, {}))

        seen: set[str] = set()
        for name, opts in entries:
            if not isinstance(name, str) or not name.isidentifier():
                logging.error(
                    f"Omitting virtual param with invalid name {name!r} "
                    '(must be a valid Python identifier, e.g. "freq")'
                )
                continue
            if name in RESERVED_VIRTUAL_NAMES:
                logging.error(f"Omitting virtual param with reserved name {name!r}")
                continue
            if name in seen:
                logging.error(f"Omitting duplicate virtual param {name!r}")
                continue
            seen.add(name)

            default = opts.get("default")
            if default is None:
                fallback = self.defaults.get(name)
                default = fallback if isinstance(fallback, (int, float)) else 0

            self.virtual_params.append(
                VirtualParamConfig(
                    name=name,
                    label=opts.get("label") or opts.get("display_name"),
                    default=default,
                    unit=opts.get("unit", "-"),
                    min=opts.get("min"),
                    max=opts.get("max"),
                    editable=opts.get("editable", True),
                )
            )

    def _drop_colliding_virtual_params(self) -> None:
        """Drop virtual params whose name collides with a controller param."""
        controller_names = {p.name for c in self.controllers for p in c.params if p.name is not None}
        kept: list[VirtualParamConfig] = []
        for vp in self.virtual_params:
            if vp.name in controller_names:
                logging.error(f"Omitting virtual param {vp.name!r}: name collides with a controller parameter")
                continue
            kept.append(vp)
        self.virtual_params = kept

    def _update_depending_flags(self) -> None:
        """Recompute ``depending`` for every controller param.

        A param depends on the virtual parameters if its ``eval_set`` or
        ``eval_get`` expression references one of their names. Done as a
        post-pass so it works regardless of parse order.
        """
        names = self.virtual_param_names
        for controller in self.controllers:
            for param in controller.params:
                param.depending = expression_depends_on(param.eval_set, names) or expression_depends_on(
                    param.eval_get, names
                )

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


class VirtualParamConfig:
    """A virtual (software-only) parameter such as the former ``a``/``b``/``c``/``d``.

    Virtual parameters have no hardware behind them; they exist so that
    sweeps can drive them and ``eval_set`` / ``eval_get`` expressions of
    real parameters can reference them by name.
    """

    def __init__(
        self,
        name: str,
        label: str | None = None,
        default: float = 0,
        unit: str | None = "-",
        min: float | None = None,
        max: float | None = None,
        editable: bool = True,
    ):
        self.name = name
        self.label = label
        self.default = default
        self.unit = unit
        self.min = min
        self.max = max
        self.editable = editable

    @property
    def display_name(self) -> str:
        return self.label or self.name

    def to_param_config(self) -> "ParamConfig":
        param = ParamConfig()
        param.type = "virtual"
        param.name = self.name
        param.label = self.label
        param.unit = self.unit
        param.editable = self.editable
        param.default = self.default
        param.min = self.min
        param.max = self.max
        return param


class ControllerConfig:
    def __init__(self, json: dict[str, Any], parent: Config):
        self.type: str | None = None
        self.address: str | None = None
        #: PyVISA backend for this controller (normalised). A
        #: per-controller ``visa_backend`` key wins over the
        #: top-level / CLI selection in the parent :class:`Config`.
        self.visa_backend: str = DEFAULT_VISA_BACKEND
        self.params: list[ParamConfig] = []

        self.json = json
        self.parent = parent

        self.parse()

        logging.info(f"Parsed config for {self.type} controller")

    @property
    def backend(self) -> str:
        """Alias for :attr:`visa_backend`."""
        return self.visa_backend

    def _parse_visa_backend(self) -> str:
        """Return the PyVISA backend for this controller.

        Precedence: explicit CLI override (``--visa-backend``) >
        per-controller ``visa_backend`` (aliases ``visaBackend``,
        ``backend``, …) > parent config's selection (top-level >
        ``defaults`` > ``"@py"``).
        """
        override = getattr(self.parent, "_visa_backend_override", None)
        if override is not None:
            return override
        backend = visa_backend_from_dict(self.json)
        if backend is not None:
            return backend
        parent_backend = getattr(self.parent, "visa_backend", None)
        if isinstance(parent_backend, str):
            return normalize_visa_backend(parent_backend)
        return DEFAULT_VISA_BACKEND

    def parse(self) -> None:
        if "type" in self.json:
            self.type = self.json["type"]
        else:
            logging.error("No type specified for one of the controllers")

        self.address = self._parse_address()
        self.visa_backend = self._parse_visa_backend()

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
        self.label: str | None = None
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

    @property
    def display_name(self) -> str:
        return self.label or self.name or ""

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

        self.label = self.json.get("label") or self.json.get("display_name")
        self.default = self.json.get("default", 0)
        self.min = self.json.get("min", None)
        self.max = self.json.get("max", None)
        self.eval_set = self.json.get("eval_set", None)
        self.eval_get = self.json.get("eval_get", None)
        self.unit = self.json.get("unit", None)

        # Provisional ``depending`` flag; Config recomputes it in a
        # post-pass once all virtual parameter names are known. Fall
        # back to the legacy a-d names if they are not (yet) available.
        virtual_names: set[str] = set()
        config = getattr(self.parent, "parent", None)
        if config is not None and getattr(config, "virtual_params", None):
            virtual_names = config.virtual_param_names
        else:
            virtual_names = set(LEGACY_VIRTUAL_NAMES)
        self.depending = expression_depends_on(self.eval_set, virtual_names) or expression_depends_on(
            self.eval_get, virtual_names
        )
