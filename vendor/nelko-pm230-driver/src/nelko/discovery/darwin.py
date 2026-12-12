"""Find the printer on macOS.

Pairing the printer and enabling its serial-port service creates a callout
device, /dev/cu.PM230-*. We use cu.* rather than tty.*: opening a tty.* device
blocks waiting for carrier detect, which a Bluetooth SPP link never asserts.
"""
import glob
import json
import subprocess

from . import Candidate, PRINTER_NAME, open_serial

open_link = open_serial

CALLOUT_GLOB = "/dev/cu.*"


def parse_paired_names(profiler_json):
    """Device names macOS lists, from `system_profiler SPBluetoothDataType -json`.

    Every key starting with device_ holds a list of one-key dicts, keyed by the
    device's name -- device_connected and device_not_connected today, and the
    prefix match means a future device_something does not need a code change.
    """
    data = json.loads(profiler_json)
    names = []
    for section in data.get("SPBluetoothDataType", []):
        for key, value in section.items():
            if not key.startswith("device_"):
                continue
            for entry in value if isinstance(value, list) else [value]:
                if isinstance(entry, dict):
                    names.extend(entry.keys())
    return names


def match_callout(paths, name=PRINTER_NAME):
    """The callout device belonging to `name`, or None.

    macOS builds the node from the advertised name, so PM230 pairs as
    /dev/cu.PM230-SerialPort and a second unit would be PM230-2-SerialPort.
    """
    prefix = "/dev/cu.{}".format(name)
    for path in sorted(paths):
        if path.startswith(prefix):
            return path
    return None


def candidates():
    """Every callout device, the printer's first if we can identify it."""
    paths = sorted(glob.glob(CALLOUT_GLOB))
    printer = match_callout(paths)

    found = []
    for path in paths:
        if path == printer:
            found.insert(0, Candidate(path, "{} ({})".format(PRINTER_NAME, path),
                                      "serial", "printer"))
        else:
            found.append(Candidate(path, path, "serial", "maybe"))
    return found


def _paired_names():
    """Names macOS considers paired, or [] if we cannot ask."""
    try:
        result = subprocess.run(
            ["system_profiler", "SPBluetoothDataType", "-json"],
            capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    try:
        return parse_paired_names(result.stdout)
    except ValueError:
        return []


def not_found_message():
    """Which of the two failures this is -- one is fixable, one is not."""
    if PRINTER_NAME not in _paired_names():
        return ("No paired Bluetooth device named {!r}. Pair the printer in "
                "System Settings > Bluetooth first.".format(PRINTER_NAME))
    return ("{name} is paired but exposes no serial port: there is no "
            "/dev/cu.{name}* device. macOS only creates one for a device "
            "advertising the SPP service, and if it never appears then this "
            "printer cannot be driven over SPP from macOS. Pass --port "
            "explicitly if you know the device path.".format(name=PRINTER_NAME))
