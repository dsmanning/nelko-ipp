"""Find the printer, and open a link to it, on whichever OS this is.

port.py owns talking to the printer; this package owns finding it, because
finding it is where the three operating systems actually differ. One module per
platform, each exposing the same three functions:

    candidates()                                   -> list of Candidate
    open_link(device, baudrate, read_timeout, write_timeout)
    not_found_message()                            -> str

Set NELKO_DISCOVERY to an import path to substitute your own without forking.
"""
import importlib
import os
import sys
from dataclasses import dataclass

PRINTER_NAME = "PM230"

BACKENDS = {
    "win32": "nelko.discovery.windows",
    "darwin": "nelko.discovery.darwin",
    "linux": "nelko.discovery.linux",
}

OVERRIDE_ENV = "NELKO_DISCOVERY"
PORT_ENV = "NELKO_PORT"


@dataclass(frozen=True)
class Candidate:
    """One device we might be able to print to.

    `confidence` is "printer" when the name or MAC matched, and "maybe" for a
    serial device we can see but cannot attribute.
    """
    device: str
    label: str
    kind: str
    confidence: str


class NoPrinter(RuntimeError):
    """No printer found. The message says what to do about it."""


def backend(platform=None):
    """The module handling this platform. NELKO_DISCOVERY overrides it."""
    override = os.environ.get(OVERRIDE_ENV, "").strip()
    if override:
        return importlib.import_module(override)

    module_path = BACKENDS.get(platform or sys.platform)
    if not module_path:
        raise NoPrinter(
            "No discovery backend for platform {!r}. Write one -- see the "
            "backend contract in the README -- and point {} at it, or name the "
            "device directly with --port.".format(platform or sys.platform,
                                                  OVERRIDE_ENV))
    return importlib.import_module(module_path)


def scan(platform=None):
    """Return (candidates, message). `message` is None when a printer was found."""
    module = backend(platform)
    candidates = list(module.candidates())
    if any(c.confidence == "printer" for c in candidates):
        return candidates, None
    return candidates, module.not_found_message()


def resolve(platform=None):
    """The device to print to, or raise NoPrinter saying what to do about it.

    NELKO_PORT short-circuits discovery completely. That is deliberate: the
    override must work on a platform whose backend is wrong, or absent.
    """
    override = os.environ.get(PORT_ENV, "").strip()
    if override:
        return override

    candidates, message = scan(platform)
    for candidate in candidates:
        if candidate.confidence == "printer":
            return candidate.device
    raise NoPrinter(message)


def open_link(device, baudrate, read_timeout, write_timeout, platform=None):
    """Open `device`, returning a link usable as a context manager."""
    return backend(platform).open_link(device, baudrate, read_timeout,
                                       write_timeout)


def open_serial(device, baudrate, read_timeout, write_timeout):
    """A pyserial link. Windows and macOS both hand us a serial device node.

    Imported here rather than at module scope so that listing candidates, and
    the contract test, work on a machine with no pyserial installed.
    """
    import serial

    return serial.Serial(device, baudrate, timeout=read_timeout,
                         write_timeout=write_timeout)
