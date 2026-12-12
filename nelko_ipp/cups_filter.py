"""CUPS filter: render a supported document to framed PM230 label packets."""

import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

from PIL import Image

from .document import MAX_BYTES, MAX_PAGES, render

FRAME = struct.Struct(">I")
MAX_PACKET_BYTES = 2 * 1024 * 1024
CUPS_FORMATS = {"application/pdf", "image/png", "image/jpeg"}


def _input_path(arguments, directory):
    if len(arguments) > 6 and arguments[6] not in ("", "-"):
        return Path(arguments[6])

    path = Path(directory) / "job.input"
    size = 0
    with path.open("wb") as document:
        while True:
            chunk = sys.stdin.buffer.read(65536)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError("document exceeds the 20 MiB limit")
            document.write(chunk)
    return path


def packet_stream(packets):
    """Encode packet boundaries so the backend can preserve page ordering."""
    if not 1 <= len(packets) <= MAX_PAGES:
        raise ValueError(f"job must contain between 1 and {MAX_PAGES} labels")
    output = bytearray()
    for packet in packets:
        if not packet or len(packet) > MAX_PACKET_BYTES:
            raise ValueError("PM230 label packet has an invalid size")
        output.extend(FRAME.pack(len(packet)))
        output.extend(packet)
    return bytes(output)


def run(arguments):
    if len(arguments) < 6:
        raise ValueError("CUPS filter requires the standard job arguments")
    try:
        copies = int(arguments[4])
    except ValueError as error:
        raise ValueError("CUPS supplied an invalid copy count") from error
    if copies != 1:
        raise ValueError("the PM230 driver supports one copy per job")

    content_type = os.environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
    if content_type not in CUPS_FORMATS and content_type != "application/octet-stream":
        raise ValueError(f"unsupported CUPS document type {content_type!r}; "
                         f"supported types: {', '.join(sorted(CUPS_FORMATS))}")

    with TemporaryDirectory(prefix="nelko-cups-") as directory:
        path = _input_path(arguments, directory)
        packets = render(path, content_type)
    return packet_stream(packets)


def main():
    try:
        result = run(sys.argv)
        sys.stdout.buffer.write(result)
        sys.stdout.buffer.flush()
    except (OSError, ValueError, subprocess.SubprocessError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("INFO: Rendered PM230 print data", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
