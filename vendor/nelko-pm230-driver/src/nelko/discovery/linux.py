"""Find the printer on Linux, and talk to it over an RFCOMM socket.

CPython ships AF_BLUETOOTH/BTPROTO_RFCOMM on Linux, so we connect straight to
(MAC, channel). That avoids `rfcomm bind`, which needs root and leaves a device
node behind; a /dev/rfcomm* path passed by hand still works through pyserial.

UNTESTED ON HARDWARE. The parsing below is covered by fixtures, the socket is
not. If it misbehaves this is the only file you need to change -- see the
backend contract in the README.
"""
import re
import socket
import struct
import subprocess

from . import Candidate, PRINTER_NAME, open_serial

SPP_UUID = "1101"
DEFAULT_CHANNEL = 1

_PAIRED_LINE = re.compile(
    r"^Device\s+((?:[0-9A-F]{2}:){5}[0-9A-F]{2})\s+(\S.*)$",
    re.IGNORECASE | re.MULTILINE)
_CHANNEL = re.compile(r"Channel:\s*(\d+)")


def parse_paired(text):
    """[(mac, name)] from `bluetoothctl devices Paired` output."""
    return [(match.group(1).upper(), match.group(2).strip())
            for match in _PAIRED_LINE.finditer(text)]


def parse_channel(text, default=DEFAULT_CHANNEL):
    """The RFCOMM channel from `sdptool browse --uuid 1101` output."""
    match = _CHANNEL.search(text)
    return int(match.group(1)) if match else default


def _run(command):
    """Command output, or None if the tool is not installed or it failed."""
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def _paired():
    """[(mac, name)] paired with this machine, or None if bluetoothctl is absent."""
    output = _run(["bluetoothctl", "devices", "Paired"])
    return None if output is None else parse_paired(output)


def channel_for(mac):
    """The printer's RFCOMM channel, falling back to the SPP convention."""
    output = _run(["sdptool", "browse", "--uuid", SPP_UUID, mac])
    return DEFAULT_CHANNEL if output is None else parse_channel(output)


def candidates():
    """Paired Bluetooth devices, the printer first if it is among them."""
    found = []
    for mac, name in _paired() or []:
        if name == PRINTER_NAME:
            found.insert(0, Candidate(mac, "{} ({})".format(name, mac),
                                      "rfcomm", "printer"))
        else:
            found.append(Candidate(mac, "{} ({})".format(name, mac),
                                   "rfcomm", "maybe"))
    return found


def not_found_message():
    """Which of the three failures this is; they need different actions."""
    paired = _paired()
    if paired is None:
        return ("bluetoothctl is not installed, so paired devices cannot be "
                "listed. Install bluez, or name the printer's MAC with --port.")
    if not paired:
        return ("No paired Bluetooth devices. Pair the printer: run "
                "`bluetoothctl`, then `scan on`, `pair <MAC>`, `trust <MAC>`.")
    names = ", ".join(name for _mac, name in paired)
    return ("No paired device named {!r}. Paired devices are: {}. Pair the "
            "printer, or name its MAC with --port.".format(PRINTER_NAME, names))


def open_link(device, baudrate, read_timeout, write_timeout):
    """Open `device`: a MAC goes over RFCOMM, a path goes through pyserial."""
    if device.startswith("/dev/"):
        return open_serial(device, baudrate, read_timeout, write_timeout)
    return RfcommLink(device, channel_for(device), read_timeout, write_timeout)


class RfcommLink:
    """A pyserial-shaped wrapper around an RFCOMM socket.

    port.send() drains out_waiting and then holds the link open, because closing
    a serial port early truncates the job and the printer silently prints
    nothing. A socket has the same hazard for a different reason: close() may
    discard whatever the kernel has buffered. SO_LINGER makes close() block
    until the peer has taken the data, which is this transport's drain.
    """

    LINGER_SECONDS = 10

    # Generous on purpose: this bounds a cold RFCOMM handshake, not a data
    # transfer. port.send() closes the link after every job, so the next job
    # always pays for a fresh ACL connection, and Bluetooth Classic setup
    # routinely takes well over the caller's 0.5s read_timeout.
    CONNECT_SECONDS = 20

    # A socket does not expose its send-buffer depth, so port.send()'s drain
    # loop has nothing to watch and exits at once; the settle hold does the work.
    out_waiting = 0

    def __init__(self, mac, channel, read_timeout, write_timeout):
        self._read_timeout = read_timeout
        self._write_timeout = write_timeout
        self._socket = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM,
                                     socket.BTPROTO_RFCOMM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                                struct.pack("ii", 1, self.LINGER_SECONDS))
        self._socket.settimeout(self.CONNECT_SECONDS)
        try:
            self._socket.connect((mac, channel))
        except OSError:
            # Do not leak the fd to the garbage collector on a failed connect.
            self._socket.close()
            raise

    def write(self, data):
        # The caller's write_timeout, not the connect bound above -- a socket
        # has only one timeout, set fresh before each operation that needs it.
        self._socket.settimeout(self._write_timeout)
        self._socket.sendall(data)
        return len(data)

    def flush(self):
        """Nothing to do: sendall has already handed the bytes to the kernel."""

    def read(self, size):
        # Short and unchanged from read_timeout: port._settle() polls read()
        # in a loop to hold the link open, and a long timeout here would turn
        # every poll into a multi-second stall instead of a quick check.
        self._socket.settimeout(self._read_timeout)
        try:
            return self._socket.recv(size)
        except socket.timeout:
            return b""

    def close(self):
        self._socket.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()
