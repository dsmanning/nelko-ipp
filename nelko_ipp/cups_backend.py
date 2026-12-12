"""CUPS backend: send framed PM230 packets to a paired RFCOMM device."""

import json
import os
import re
import subprocess
import sys
from urllib.parse import urlsplit

from nelko.discovery import PRINTER_NAME
from nelko.discovery.linux import parse_paired

from .cups_filter import FRAME, MAX_PACKET_BYTES
from .document import MAX_PAGES
from .output import bluetooth, mac_address, rfcomm_channel

DEVICE_URI = "DEVICE_URI"
MAC_IN_URI = re.compile(r"(?:[0-9a-f]{2}-){5}[0-9a-f]{2}", re.IGNORECASE)
END_MARKER = b"ALLEND\r\n\r\n"


def parse_device_uri(value):
    parsed = urlsplit(value)
    if (parsed.scheme != "nelko-pm230" or parsed.query or parsed.fragment
            or parsed.path not in ("", "/") or not parsed.netloc
            or not MAC_IN_URI.fullmatch(parsed.netloc)):
        raise ValueError("device URI must be nelko-pm230://AA-BB-CC-DD-EE-FF")
    return mac_address(parsed.netloc.replace("-", ":"))


def read_exact(stream, length):
    chunks = bytearray()
    while len(chunks) < length:
        chunk = stream.read(length - len(chunks))
        if not chunk:
            raise ValueError("CUPS packet stream ended before a complete label")
        chunks.extend(chunk)
    return bytes(chunks)


def read_packets(stream):
    packets = []
    while True:
        header = stream.read(FRAME.size)
        if not header:
            break
        if len(header) != FRAME.size:
            raise ValueError("CUPS packet stream has a truncated length header")
        (length,) = FRAME.unpack(header)
        if not 1 <= length <= MAX_PACKET_BYTES:
            raise ValueError("CUPS packet stream has an invalid label size")
        packet = read_exact(stream, length)
        if not packet.endswith(END_MARKER):
            raise ValueError("CUPS packet is missing its PM230 end marker")
        packets.append(packet)
        if len(packets) > MAX_PAGES:
            raise ValueError(f"job exceeds the {MAX_PAGES}-label limit")
    if not packets:
        raise ValueError("CUPS sent an empty PM230 job")
    return packets


def devices():
    try:
        result = subprocess.run(["bluetoothctl", "devices", "Paired"],
                                capture_output=True, text=True,
                                check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return
    for mac, name in parse_paired(result.stdout):
        if name == PRINTER_NAME:
            uri_mac = mac.replace(":", "-")
            print("direct {} {} {} {} {}".format(
                f"nelko-pm230://{uri_mac}",
                json.dumps("Nelko PM230"),
                json.dumps(f"Nelko PM230 ({mac})"),
                json.dumps("MFG:Nelko;MDL:PM230;"),
                json.dumps(""),
            ))


def run(arguments, stream=None):
    uri = os.environ.get(DEVICE_URI, "")
    if len(arguments) == 1 and not uri:
        devices()
        return 0
    if not uri:
        raise ValueError("CUPS did not provide DEVICE_URI")
    mac = parse_device_uri(uri)
    packets = read_packets(stream or sys.stdin.buffer)
    channel = rfcomm_channel(os.environ.get("NELKO_RFCOMM_CHANNEL", "1"))
    bluetooth(packets, mac, channel)
    return 0


def main():
    try:
        return run(sys.argv)
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
