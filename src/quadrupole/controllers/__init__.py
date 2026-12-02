"""Instrument controllers.

Controllers are discovered automatically from this package's directory:
every module in ``quadrupole.controllers`` is imported and every
:class:`~quadrupole.controllers.controller.Controller` subclass it defines
is registered under its ``getName()``. No manual registration is needed;
adding a new ``*Controller.py`` file is enough.

Modules or classes that fail to import / register (syntax errors,
missing dependencies, a broken ``getName()``, duplicate names, ...) are
logged and omitted, so one broken driver cannot take down the others.
"""

import importlib
import inspect
import logging
import pkgutil

from quadrupole.controllers.controller import Controller


def discover_controllers() -> dict[str, type[Controller]]:
    """Discover all controllers in this package, keyed by ``getName()``.

    Modules and classes that fail to import or register are logged and
    omitted; the remaining controllers are returned.
    """
    templates: dict[str, type[Controller]] = {}

    module_names = sorted(
        module_info.name for module_info in pkgutil.iter_modules(__path__) if not module_info.name.startswith("_")
    )

    for module_name in module_names:
        full_name = f"{__name__}.{module_name}"
        try:
            module = importlib.import_module(full_name)
        except Exception:
            logging.exception(f"Failed to import controller module {full_name}; omitting it")
            continue

        for _, cls in inspect.getmembers(module, inspect.isclass):
            if not (issubclass(cls, Controller) and cls is not Controller):
                continue
            # Only register classes actually defined in this module, not
            # ones merely imported into it.
            if cls.__module__ != module.__name__:
                continue
            try:
                name = cls.getName()
            except Exception:
                logging.exception(f"Failed to get name of controller {cls.__name__}; omitting it")
                continue
            if not isinstance(name, str) or not name:
                logging.error(f"Controller {cls.__name__} returned invalid name {name!r}; omitting it")
                continue
            if name in templates:
                logging.warning(
                    f"Duplicate controller name {name!r} from {cls.__name__}; keeping {templates[name].__name__}"
                )
                continue
            templates[name] = cls

    return templates
