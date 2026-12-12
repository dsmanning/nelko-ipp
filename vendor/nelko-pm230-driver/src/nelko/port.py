"""Send a job to the printer.

Finding the printer lives in nelko.discovery, because that is where the
operating systems differ. This module is only the link: open, write, drain,
hold it open, close.
"""
import time

from . import discovery

PRINTER_NAME = discovery.PRINTER_NAME


def resolve_port():
    """The device the printer is on, or raise discovery.NoPrinter."""
    return discovery.resolve()


def _drain(link, timeout, sleep):
    """Block until the OS has actually handed every byte to the Bluetooth stack."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if getattr(link, "out_waiting", 0) == 0:
            return
        sleep(0.05)


def _settle(link, settle, sleep):
    """Hold the link open while the printer works, extending on any chatter."""
    if settle <= 0:
        return
    deadline = time.monotonic() + settle
    while time.monotonic() < deadline:
        if link.read(256):
            deadline = time.monotonic() + settle
        else:
            sleep(0.05)


def send(payload, port=None, baudrate=115200, timeout=30, chunk_size=1024,
         settle=5.0, open_port=None, sleep=time.sleep):
    """Write a job to the printer and return the port used.

    The port is deliberately NOT closed as soon as write() returns. Bluetooth SPP
    transmits asynchronously behind flush(), and closing early truncates the job --
    the printer then accepts the bytes and silently prints nothing. Observed on
    real hardware; `settle` keeps the link open while it works.
    """
    port = port or discovery.resolve()
    opener = open_port or discovery.open_link

    with opener(port, baudrate, 0.5, timeout) as link:
        for start in range(0, len(payload), chunk_size):
            link.write(payload[start:start + chunk_size])
        link.flush()
        _drain(link, timeout, sleep)
        _settle(link, settle, sleep)
    return port


def probe(port=None, baudrate=115200, timeout=30, open_port=None):
    """Open the printer's link, close it again, and return the port used.

    Deliberately writes nothing. `CONFIG?` and `BATTERY?` do get replies, but
    their grammar is only partly decoded (research/FINDINGS.md) and the link
    has been seen to answer a query with nothing at all -- so a probe that asks
    a question reports a perfectly live printer as dead. A link that opens has
    already proved the printer is powered, paired, in range, and not held by
    somebody else, which is the whole of what "reachable" means here.

    The connect is the same one a print pays for, so it is as slow: opening a
    cold RFCOMM socket to an absent printer takes RfcommLink.CONNECT_SECONDS
    to fail. That bound is the honest answer, not something to cut short.
    """
    port = port or discovery.resolve()
    opener = open_port or discovery.open_link

    with opener(port, baudrate, 0.5, timeout):
        pass
    return port
