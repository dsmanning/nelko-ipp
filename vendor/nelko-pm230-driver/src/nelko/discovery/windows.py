"""Find the printer on Windows, through the Bluetooth PnP tree.

Matching is on the MAC, not the COM number: Windows reassigns COM numbers when
a device is re-paired, and the MAC is stable.
"""
import re

from . import Candidate, PRINTER_NAME, open_serial

open_link = open_serial

_COM_IN_NAME = re.compile(r"\((COM\d+)\)")


def find_port(devices, mac):
    """Return the COM port whose PnP DeviceID carries `mac`, or None.

    `devices` is an iterable of (friendly_name, device_id) pairs. Matching on the
    MAC rather than the COM number matters: Windows reassigns COM numbers when
    devices are re-paired, but the MAC is stable.
    """
    needle = re.sub(r"[^0-9A-F]", "", mac.upper())
    if not needle:
        return None
    # The MAC sits in the DeviceID as one contiguous token (..&0&2A6E212AB110_C..).
    # Hex boundaries stop digits that merely line up across '&' from matching.
    pattern = re.compile(r"(?<![0-9A-F])" + re.escape(needle) + r"(?![0-9A-F])")
    for name, device_id in devices:
        if pattern.search(device_id.upper()):
            match = re.search(r"\((COM\d+)\)", name)
            if match:
                return match.group(1)
    return None


def parse_mac(instance_id):
    """Pull the MAC out of a Bluetooth PnP InstanceId, or return None.

    e.g. BTHENUM\\DEV_2A6E212AB110\\7&... -> "2A6E212AB110"
    """
    match = re.search(r"DEV_([0-9A-Fa-f]{12})", instance_id)
    return match.group(1).upper() if match else None


# --- Windows-only I/O below; the logic above is pure and tested everywhere. ---

_POWERSHELL = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command"]


def _query(script):
    """Run a PowerShell query that ends in ConvertTo-Csv and return dict rows."""
    import csv
    import io
    import subprocess

    result = subprocess.run(_POWERSHELL + [script], capture_output=True,
                            text=True, timeout=90)
    if result.returncode != 0:
        raise RuntimeError(f"PowerShell query failed: {result.stderr.strip()}")
    return list(csv.DictReader(io.StringIO(result.stdout)))


def list_serial_devices():
    """Every COM port Windows knows about, as (friendly_name, device_id)."""
    rows = _query(
        "Get-CimInstance Win32_PnPEntity | "
        "Where-Object { $_.Name -match 'COM\\d+' } | "
        "Select-Object Name,DeviceID | ConvertTo-Csv -NoTypeInformation")
    return [(r["Name"], r["DeviceID"]) for r in rows
            if r.get("Name") and r.get("DeviceID")]


def discover_mac(name=PRINTER_NAME):
    """MAC of the paired printer, or None if it is not paired."""
    rows = _query(
        "Get-PnpDevice -Class Bluetooth | "
        f"Where-Object {{ $_.FriendlyName -eq '{name}' }} | "
        "Select-Object InstanceId | ConvertTo-Csv -NoTypeInformation")
    for row in rows:
        mac = parse_mac(row.get("InstanceId") or "")
        if mac:
            return mac
    return None


def candidates():
    """Every COM port Windows knows about, the printer first if we found it."""
    devices = list_serial_devices()
    mac = discover_mac()
    printer_port = find_port(devices, mac) if mac else None

    found = []
    for name, _device_id in devices:
        match = _COM_IN_NAME.search(name)
        if not match:
            continue
        com = match.group(1)
        if com == printer_port:
            found.insert(0, Candidate(com, "{} ({})".format(PRINTER_NAME, com),
                                      "serial", "printer"))
        else:
            found.append(Candidate(com, name, "serial", "maybe"))
    return found


def not_found_message():
    """Which of the two Windows setup steps is missing."""
    mac = discover_mac()
    if not mac:
        return ("No paired Bluetooth device named {!r}. Pair the printer in "
                "Windows Settings > Bluetooth & devices first.".format(PRINTER_NAME))
    return ("{} is paired (MAC {}) but has no outgoing serial port. In Windows: "
            "Bluetooth & devices > Devices > More Bluetooth settings > COM Ports "
            "> Add > Outgoing, and pick the printer.".format(PRINTER_NAME, mac))
