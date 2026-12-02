"""Shared VISA transport for all instruments.

Every instrument connection goes through this class and the
``pyvisa`` / ``pyvisa-py`` stack (``ResourceManager("@py")``), regardless
of the physical interface.  The only thing that differs between
instruments is the VISA resource address stored in the config, e.g.:

- LAN / VXI-11:  ``TCPIP0::192.168.1.4::inst0::INSTR``
- USB:           ``USB0::0xF4EC::0x1430::SPD3XIEC6R0683::0::INSTR``
- GPIB:          ``GPIB0::1::INSTR``
- Serial:        ``ASRLCOM3::INSTR`` (Windows) or
  ``ASRL/dev/ttyUSB0::INSTR`` (Linux)
- Raw TCP socket (e.g. Modbus TCP): ``TCPIP0::169.254.100.22::502::SOCKET``

``pyvisa-py`` implements all of the above (serial via ``pyserial``,
VXI-11 / socket via TCP/IP), so no other transport libraries
(``python-vxi11``, ``pyserial``, ``pyModbusTCP``, …) are needed.
"""

import logging
from typing import Any, cast

import pyvisa
import pyvisa.constants
import pyvisa.resources


def visa_address_from_ip(ip: str) -> str:
    """Legacy ``ip`` config value -> VISA LAN (VXI-11) address."""
    return f"TCPIP0::{ip}::inst0::INSTR"


def visa_address_from_port(port: str) -> str:
    """Legacy ``port`` config value -> VISA serial (ASRL) address."""
    return f"ASRL{port}::INSTR"


def visa_address_from_usb(usb: str) -> str:
    """Legacy ``usb`` config value -> VISA USB address (already a VISA string)."""
    return usb


def list_resources() -> tuple[str, ...]:
    """List VISA resources visible through the pyvisa-py backend."""
    rm = pyvisa.ResourceManager("@py")
    try:
        return rm.list_resources()
    finally:
        rm.close()


class Device:
    """Single shared connection class for every instrument.

    Wraps a ``pyvisa`` resource (``MessageBasedResource`` for
    INSTR resources, ``Socket`` for ``::SOCKET`` resources) opened
    through the ``pyvisa-py`` backend.
    """

    def __init__(
        self,
        address: str | None = None,
        *,
        timeout: int = 30000,
        baud_rate: int | None = None,
        data_bits: int | None = None,
        parity: pyvisa.constants.Parity | None = None,
        stop_bits: pyvisa.constants.StopBits | None = None,
        write_termination: str | None = "\n",
        read_termination: str | None = "\n",
        encoding: str = "ascii",
    ):
        self.address = address
        self.timeout = timeout
        self.baud_rate = baud_rate
        self.data_bits = data_bits
        self.parity = parity
        self.stop_bits = stop_bits
        self.write_termination = write_termination
        self.read_termination = read_termination
        self.encoding = encoding

        self._rm: pyvisa.ResourceManager | None = None
        # Underlying pyvisa resource; kept as ``device`` for backwards
        # compatibility with code that accessed the raw handle.
        self.device: pyvisa.resources.Resource | None = None

    @property
    def is_connected(self) -> bool:
        return self.device is not None

    def connect(self) -> bool:
        if self.device is not None:
            return True
        if self.address is None:
            logging.error("No VISA address specified for device")
            return False
        try:
            self._rm = pyvisa.ResourceManager("@py")
            resource = self._rm.open_resource(self.address)
            resource.timeout = self.timeout
            if isinstance(resource, pyvisa.resources.MessageBasedResource):
                resource.encoding = self.encoding
                if self.write_termination is not None:
                    resource.write_termination = self.write_termination
                if self.read_termination is not None:
                    resource.read_termination = self.read_termination
                # Serial (ASRL) settings; only present on serial
                # resources, hence the Any cast.
                serial_resource = cast(Any, resource)
                if self.baud_rate is not None:
                    serial_resource.baud_rate = self.baud_rate
                if self.data_bits is not None:
                    serial_resource.data_bits = self.data_bits
                if self.parity is not None:
                    serial_resource.parity = self.parity
                if self.stop_bits is not None:
                    serial_resource.stop_bits = self.stop_bits
            self.device = resource
            logging.info(f"Connected to {self.address}")
            return True
        except Exception:
            logging.exception(f"Couldn't connect to {self.address}")
            self.close()
            return False

    def close(self) -> None:
        if self.device is not None:
            try:
                self.device.close()
            except Exception:
                pass
            self.device = None
        if self._rm is not None:
            try:
                self._rm.close()
            except Exception:
                pass
            self._rm = None

    def _resource(self) -> pyvisa.resources.Resource:
        assert self.device is not None, f"Device {self.address} is not connected"
        return self.device

    def write(self, msg: str | bytes) -> None:
        logging.debug(f"Message send: {msg} to {self.address}")
        resource = self._resource()
        if isinstance(msg, bytes):
            cast(Any, resource).write_raw(msg)
        elif isinstance(resource, pyvisa.resources.MessageBasedResource):
            resource.write(msg)
        else:
            # Socket resources have no write_termination handling.
            cast(Any, resource).write_raw(msg.encode(self.encoding))

    def write_raw(self, data: bytes) -> None:
        logging.debug(f"Raw bytes send: {data!r} to {self.address}")
        cast(Any, self._resource()).write_raw(data)

    def query(self, msg: str) -> str:
        logging.debug(f"Message asked: {msg} to {self.address}")
        resource = self._resource()
        assert isinstance(resource, pyvisa.resources.MessageBasedResource), (
            f"query() is not supported for socket resource {self.address}"
        )
        ret = resource.query(msg)
        logging.debug(f"Message received: {ret.strip()} from {self.address}")
        return ret

    def ask(self, msg: str) -> str:
        """Backwards-compatible alias for :meth:`query`."""
        return self.query(msg)

    def read(self) -> str:
        logging.debug(f"Reading from {self.address}")
        resource = self._resource()
        assert isinstance(resource, pyvisa.resources.MessageBasedResource), (
            f"read() is not supported for socket resource {self.address}"
        )
        ret = resource.read()
        logging.debug(f"Message received: {ret.strip()} from {self.address}")
        return ret

    def read_raw(self) -> bytes:
        logging.debug(f"Reading raw bytes from {self.address}")
        return cast(Any, self._resource()).read_raw()
