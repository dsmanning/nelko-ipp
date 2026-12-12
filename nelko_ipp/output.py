"""Deliver complete packets to one configured printer or a capture directory."""

import errno
import fcntl
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import mkdtemp
import time
from uuid import uuid4

from nelko.discovery.linux import RfcommLink


# Give the PM230 time to consume the raster before closing the RFCOMM link.
POST_SEND_SETTLE_SECONDS = 30
MAX_POST_SEND_SETTLE_SECONDS = 90


def read_stock(link):
    """Check PM270 dimensions on the print connection before sending artwork."""
    link.write(bytes.fromhex("1b 21 6f 0d 0a"))
    link.flush()
    reply = bytearray()
    deadline = time.monotonic() + 5
    while len(reply) < 16 and time.monotonic() < deadline:
        chunk = link.read(16 - len(reply))
        if chunk:
            reply.extend(chunk)
        else:
            time.sleep(0.05)
    if len(reply) != 16 or not reply.startswith(b"\x00\x0c"):
        raise OSError("could not verify PM270 cartridge; no artwork sent")
    return reply[13], reply[11], reply[8]


def verify_stock(link, expected):
    loaded = read_stock(link)
    if loaded != expected:
        raise OSError(
            f"loaded {loaded[0]}x{loaded[1]} mm gap {loaded[2]} mm, "
            f"requested {expected[0]}x{expected[1]} mm gap {expected[2]} mm; "
            "no artwork sent"
        )


def send(packet, link, expected=None):
    """Send a label, then keep its RFCOMM connection open while it prints."""
    with link:
        if expected is not None:
            verify_stock(link, expected)
        for start in range(0, len(packet), 1024):
            link.write(packet[start:start + 1024])
        link.flush()

        start = time.monotonic()
        deadline = start + MAX_POST_SEND_SETTLE_SECONDS
        quiet_until = start + POST_SEND_SETTLE_SECONDS
        while True:
            now = time.monotonic()
            if now >= deadline:
                raise TimeoutError("printer did not settle after sending the label")
            if now >= quiet_until:
                return
            if link.read(256):
                quiet_until = time.monotonic() + POST_SEND_SETTLE_SECONDS
            else:
                time.sleep(0.05)


def mac_address(value):
    if not re.fullmatch(r"[0-9a-f]{2}(?::[0-9a-f]{2}){5}", value, re.IGNORECASE):
        raise ValueError("set NELKO_PORT to the paired printer's Bluetooth MAC")
    return value.upper()


def rfcomm_channel(value):
    channel = int(value)
    if not 1 <= channel <= 30:
        raise ValueError("NELKO_RFCOMM_CHANNEL must be between 1 and 30")
    return channel


def capture(packets, directory):
    """Publish one directory per job after all of its packets have been saved."""
    root = Path(directory)
    staging = Path(mkdtemp(prefix=".job-", dir=root))
    try:
        for number, packet in enumerate(packets, 1):
            (staging / f"label-{number:02d}.tspl").write_bytes(packet)
        destination = root / f"job-{uuid4().hex}"
        staging.rename(destination)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    print(f"INFO: Captured {len(packets)} label(s) in {destination}", file=sys.stderr)


def keepalive():
    """Poll a powered PM270 between print jobs. The caller limits runtime to 10s."""
    if os.getenv("NELKO_MODEL") != "pm270" or os.getenv("NELKO_CAPTURE_DIR"):
        return
    mac = mac_address(os.environ["NELKO_PORT"])
    channel = rfcomm_channel(os.getenv("NELKO_RFCOMM_CHANNEL", "1"))
    with Path("/tmp", f"nelko-{mac.replace(':', '')}.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        with RfcommLink(mac, channel, read_timeout=0.5, write_timeout=3) as link:
            width, height, gap = read_stock(link)
            print(f"PM270 idle check {width}x{height} mm gap {gap} mm", flush=True)


def connect_label(mac, channel, *, pm270):
    """Retry only a transient PM270 link failure before any write."""
    try:
        return RfcommLink(mac, channel, read_timeout=0.5, write_timeout=30)
    except OSError as error:
        if not pm270 or error.errno != errno.EHOSTDOWN:
            raise
        time.sleep(0.5)
        return RfcommLink(mac, channel, read_timeout=0.5, write_timeout=30)


def bluetooth(packets, mac, channel, lock_directory="/tmp", *, expected=None):
    """Serialize a job across processes, opening one upstream link per label."""
    lock_path = Path(lock_directory) / f"nelko-{mac.replace(':', '')}.lock"
    with lock_path.open("a") as lock:
        # A PM270 job can arrive during the bounded idle check.
        deadline = time.monotonic() + 11 if expected else None
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as error:
                if deadline is None or time.monotonic() >= deadline:
                    raise OSError(f"printer {mac} is already processing another job") from error
                time.sleep(0.1)

        for number, packet in enumerate(packets, 1):
            try:
                link = connect_label(mac, channel, pm270=expected is not None)
            except OSError as error:
                recovery = " Earlier labels may have printed." if number > 1 else ""
                raise OSError(
                    f"label {number}/{len(packets)}: could not connect to {mac} "
                    f"on RFCOMM channel {channel}. Turn on the printer and check "
                    f"that it is free.{recovery} ({error})"
                ) from error

            try:
                send(packet, link, expected)
            except OSError as error:
                raise OSError(
                    f"label {number}/{len(packets)}: transfer interrupted; check "
                    f"the printed output before resubmitting. ({error})"
                ) from error
            print(f"INFO: Sent label {number}/{len(packets)} to {mac}", file=sys.stderr)


def deliver(packets, *, expected=None):
    directory = os.environ.get("NELKO_CAPTURE_DIR")
    if directory:
        capture(packets, directory)
        return
    bluetooth(packets, mac_address(os.environ.get("NELKO_PORT", "")),
              rfcomm_channel(os.environ.get("NELKO_RFCOMM_CHANNEL", "1")), expected=expected)
