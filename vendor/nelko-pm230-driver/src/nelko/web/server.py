"""The HTTP layer: routing, static files, and the guards that make binding a
port safe. All the thinking is in api.py; this is plumbing.
"""
import ipaddress
import json
import os
import socket
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import api

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
MAX_BODY_BYTES = 16 * 1024 * 1024

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "nelko"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # --- guards ---

    def _cross_site(self):
        """True if this request did not come from our own page.

        A server on localhost is reachable from any page the browser has open,
        so without this a website could POST a print job to 127.0.0.1 while you
        read it. Browsers label their own requests: a same-origin fetch carries
        either no Origin or ours, and Sec-Fetch-Site says where it came from.
        """
        # get() returns the first of a repeated header, so a benign value sent
        # in front of a hostile one would hide it. Every value has to pass.
        for site in self.headers.get_all("Sec-Fetch-Site") or []:
            if site not in ("same-origin", "none"):
                return True

        host = self.headers.get("Host")
        for origin in self.headers.get_all("Origin") or []:
            parts = urlparse(origin)
            # We never serve TLS, so an https origin is somebody else's.
            if parts.scheme != "http" or parts.netloc != host:
                return True
        return False

    def _rebound_host(self):
        """True if we were reached by a name rather than an address.

        DNS rebinding needs a hostname the attacker controls, pointed at
        127.0.0.1; an IP literal cannot be rebound. Refusing names costs
        nothing here, because nobody bookmarks a label printer by domain.
        """
        host = self.headers.get("Host", "")
        if host.startswith("["):
            # A bracketed IPv6 literal is all colons, so the port -- when there
            # is one -- is what follows the bracket, not the last colon.
            name = host.partition("]")[0][1:]
        else:
            name = host.rsplit(":", 1)[0] if host else ""
        if name in ("localhost", ""):
            return False
        try:
            ipaddress.ip_address(name)
        except ValueError:
            return True
        return False

    # --- plumbing ---

    def _send_json(self, status, body):
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _send_error(self, status, error, hint=""):
        self._send_json(status, {"error": error, "hint": hint})

    def _read_body(self):
        declared = self.headers.get("Content-Length") or "0"
        try:
            length = int(declared)
        except ValueError:
            self.close_connection = True
            raise api.ApiError(400, "the Content-Length header is not a number",
                               "got {!r}".format(declared))

        # Both ends of the range matter: rfile.read(-1) would read to EOF and
        # hold the connection open, so a negative length must not reach it.
        if not 0 <= length <= MAX_BODY_BYTES:
            self.close_connection = True
            if length < 0:
                raise api.ApiError(400, "the Content-Length header is negative",
                                   "got {!r}".format(declared))
            raise api.ApiError(
                413, "that request is too large",
                "the limit is {} MB".format(MAX_BODY_BYTES // (1024 * 1024)))
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except ValueError as error:
            raise api.ApiError(400, "the request body is not valid JSON",
                               str(error))

    def _serve_static(self, name):
        path = os.path.realpath(os.path.join(STATIC, name.lstrip("/")))
        root = os.path.realpath(STATIC)
        if not path.startswith(root + os.sep) or not os.path.isfile(path):
            self._send_error(404, "no such file", "")
            return

        with open(path, "rb") as handle:
            payload = handle.read()
        content_type = CONTENT_TYPES.get(os.path.splitext(path)[1],
                                         "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _respond(self, call):
        """Answer with whatever the api call produces, including a crash.

        ApiError is caught before the catch-all, or every 400, 409 and 413
        would collapse into a 500. Dropping the connection without a response
        is never an answer, so the catch-all keeps the traceback on the
        terminal and still says something to the browser.
        """
        try:
            status, body = call()
        except api.ApiError as error:
            status, body = error.as_response()
        except Exception:
            traceback.print_exc()
            status, body = 500, {
                "error": "something went wrong handling that request",
                "hint": "the terminal running nelko has the traceback"}
        self._send_json(status, body)

    # --- routes ---

    def _guarded(self):
        """False if the request was refused and the response already sent.

        A refusal lands before the body is read, so the connection is closed
        rather than left mid-message for the next keep-alive request to trip on.
        """
        if self._rebound_host():
            self.close_connection = True
            self._send_error(403, "reach this server by address, not by name",
                             "use the URL nelko printed at startup")
            return False
        if self._cross_site():
            self.close_connection = True
            self._send_error(403, "cross-site requests are refused",
                             "open the page nelko is serving and use that")
            return False
        return True

    def do_GET(self):
        if not self._guarded():
            return

        route = urlparse(self.path)
        if route.path == "/":
            self._serve_static("index.html")
        elif route.path.startswith("/static/"):
            self._serve_static(route.path[len("/static/"):])
        elif route.path == "/api/status":
            refresh = "1" in parse_qs(route.query).get("refresh", [])
            self._respond(lambda: api.status(refresh=refresh))
        else:
            self.close_connection = True
            self._send_error(404, "no such path", "")

    def do_POST(self):
        if not self._guarded():
            return

        route = urlparse(self.path)
        handlers = {"/api/preview": api.preview,
                    "/api/print": api.print_label,
                    "/api/check": api.check}
        handler = handlers.get(route.path)
        if not handler:
            # The body is still unread, and on keep-alive an unread body is
            # parsed as the next request on this connection.
            self.close_connection = True
            self._send_error(404, "no such path", "")
            return

        self._respond(lambda: handler(self._read_body()))

    def log_message(self, fmt, *args):
        """One line per request is noise for a single-user tool."""


def lan_address():
    """The address other machines on the network can reach this one on.

    Connecting a UDP socket assigns a local address without sending anything,
    which is how you ask the routing table which interface it would use.
    """
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))   # TEST-NET-1: routable, never answers
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


def _bracketed(host):
    """Bracket an IPv6 literal for use as a URL authority.

    "http://::1:8080" is ambiguous -- is the port 8080, or is that the last
    group of the address? RFC 3986 resolves it by requiring brackets around a
    literal IPv6 address wherever a host is followed by a port. Hostnames and
    IPv4 addresses never contain a colon, so this only ever fires for IPv6.
    """
    return "[{}]".format(host) if ":" in host else host


class _ThreadingHTTPServer6(ThreadingHTTPServer):
    """AF_INET6 is what makes an IPv6 literal bindable at all.

    socketserver.TCPServer.address_family defaults to AF_INET, so binding
    "::1" or "::" through the plain ThreadingHTTPServer fails outright with a
    gaierror before a single line of serve() below gets to run.
    """
    address_family = socket.AF_INET6


def _server_class(host):
    """ThreadingHTTPServer, or its AF_INET6 sibling for an IPv6 literal.

    ipaddress gives an honest reading of what host actually is, rather than
    guessing from its shape. A host that is not a literal IP at all (a bare
    hostname) falls through to the AF_INET default and lets the socket layer
    resolve it, exactly as before this function existed.
    """
    try:
        is_ipv6 = ipaddress.ip_address(host).version == 6
    except ValueError:
        is_ipv6 = False
    return _ThreadingHTTPServer6 if is_ipv6 else ThreadingHTTPServer


def serve(host="127.0.0.1", http_port=8080, open_browser=False):
    """Run until interrupted. Returns an exit code."""
    try:
        httpd = _server_class(host)((host, http_port), Handler)
    except OSError as error:
        # An unbindable --host is a one-line user mistake (bad address, a
        # system with no IPv6, a port already taken), not a stack trace --
        # the message has to say which flag and which value caused it.
        raise SystemExit(
            "nelko: cannot bind --host {!r} on port {}: {}".format(
                host, http_port, error))
    bound = httpd.server_address[1]
    reachable = host if host not in ("0.0.0.0", "::") else lan_address()
    url = "http://{}:{}".format(_bracketed(reachable), bound)

    print("nelko web on {}".format(url))
    if host not in ("127.0.0.1", "localhost", "::1"):
        print("anyone on this network can print; stop the server when you are done.")
        _print_qr(url)
    if open_browser:
        import webbrowser

        webbrowser.open(url)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("")
    finally:
        httpd.server_close()
    return 0


def _print_qr(url):
    """The URL as a QR code, so a phone can join without typing an IP."""
    import qrcode

    code = qrcode.QRCode(border=1)
    code.add_data(url)
    code.print_ascii(invert=True)
