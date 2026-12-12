"""Turn a decoded request into a decoded response.

Nothing here touches a socket. The server hands in the parsed body and, for
printing, the sender -- so every handler is testable without a printer, a
browser, or a bound port.
"""
import base64
import dataclasses
import io
import threading

from .. import compose, discovery, job as job_module, raster

DEFAULT_DENSITY = 10
MAX_DENSITY = 15

# Past this, printing is almost certainly a mistake, so a request has to say
# allow_long to get it. compose.MAX_HEIGHT_DOTS is the memory guard; this is
# the paper guard, and only /api/print enforces it.
MAX_LABEL_MM = 300

# Fields a request may carry that are not part of the compose spec: the
# printing options this module consumes itself. Everything else has to be
# named by the mode's web_fields allowlist in compose.MODES.
REQUEST_FIELDS = frozenset(("mode", "density", "port", "allow_long"))


class ApiError(Exception):
    """A failure the browser should see as prose rather than a stack trace."""

    def __init__(self, status, error, hint=""):
        super().__init__(error)
        self.status = status
        self.error = error
        self.hint = hint

    def as_response(self):
        return self.status, {"error": self.error, "hint": self.hint}


def _density(body):
    value = body.get("density", DEFAULT_DENSITY)
    # bool is an int subclass, and True would otherwise sail through as 1.
    if isinstance(value, bool) or not isinstance(value, int) \
            or not 0 <= value <= MAX_DENSITY:
        raise ApiError(400,
                       "density must be a whole number from 0 to {}".format(MAX_DENSITY),
                       "got {!r}".format(value))
    return value


def _spec(body):
    # json.loads happily returns a number, a list or a string, and every field
    # lookup below would then be an AttributeError rather than a 400.
    if not isinstance(body, dict):
        raise ApiError(400, "the request body must be a JSON object",
                       "got {}; send an object with a mode".format(
                           type(body).__name__))

    mode = body.get("mode")
    if mode not in compose.MODES:
        raise ApiError(400, "unknown mode {!r}".format(mode),
                       "expected one of " + ", ".join(sorted(compose.MODES)))

    missing = [field for field in compose.MODES[mode]["required"]
               if not body.get(field)]
    if missing:
        raise ApiError(400, "{} needs {}".format(mode, ", ".join(missing)),
                       "fill it in and try again")

    # An allowlist, taken from the mode itself. compose.compose() accepts
    # fields no HTTP caller may set -- image's `path` opens a file on this
    # machine -- so the spec is built from what this mode declares, and a body
    # carrying anything else is refused rather than quietly trimmed. Refusing
    # is the loud direction: a page sending a field the API does not know about
    # is a bug in one of them, and a silent drop hides it.
    allowed = frozenset(compose.MODES[mode]["web_fields"])
    unknown = sorted(set(body) - allowed - REQUEST_FIELDS)
    if unknown:
        raise ApiError(
            400, "{} does not take {}".format(mode, ", ".join(unknown)),
            "send only {}".format(", ".join(sorted(allowed | REQUEST_FIELDS))))

    spec = {"mode": mode}
    spec.update((field, body[field]) for field in allowed if field in body)
    return spec


def build(body):
    """(image, job bytes, label mm) for a request body -- the whole pipeline.

    preview() and print_label() both call this, which is what makes the preview
    the artifact rather than a lookalike of it.
    """
    spec = _spec(body)
    density = _density(body)

    try:
        image = compose.compose(spec)
    except compose.ComposeError as error:
        raise ApiError(400, str(error), "check the input and try again") from error

    job = job_module.build_image_job(image, density=density)
    height = compose.projected_height(image.width, image.height)
    return image, job, job_module.label_height_mm(height)


def preview(body):
    """Render without printing. Never refuses on length -- it reports it."""
    image, job, label_mm = build(body)

    # The bitmap is what actually prints: 384 dots wide, 1-bit, Floyd-Steinberg dithered.
    bitmap = raster.to_bitmap(image)
    width_dots, height_dots = bitmap.size

    buffer = io.BytesIO()
    bitmap.save(buffer, format="PNG")

    label_mm = job_module.label_height_mm(height_dots)

    return 200, {
        "png": "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode(),
        "width_dots": width_dots,
        "height_dots": height_dots,
        "label_mm": round(label_mm, 1),
        "job_bytes": len(job),
        "too_long": label_mm > MAX_LABEL_MM,
    }


# One printer, one link, one caller at a time. Two tabs -- or one double-tapped
# button -- would otherwise interleave two jobs' bytes into the same port and
# print rubbish. send() holds the link about five seconds, so this is a real
# race rather than a theoretical one. check() takes it too: its probe opens the
# same link, and doing that mid-job is the very collision guarded against here.
_print_lock = threading.Lock()

_status_cache = None


def _default_sender(job, port=None):
    from .. import port as port_module

    return port_module.send(job, port=port)


def print_label(body, sender=None):
    """Render and send. `sender` is the hardware seam; the default is port.send."""
    send = sender or _default_sender
    _image, job, label_mm = build(body)

    if label_mm > MAX_LABEL_MM and not body.get("allow_long"):
        raise ApiError(
            400, "that label is {:.0f} mm of paper".format(label_mm),
            "the limit is {} mm -- tick 'print it anyway' if you meant "
            "it".format(MAX_LABEL_MM))

    if not _print_lock.acquire(False):
        raise ApiError(409, "the printer is busy with another job",
                       "wait for it to finish and try again")
    try:
        used = send(job, port=body.get("port") or None)
    except discovery.NoPrinter as error:
        # The backend's message is already the instruction, so it is the hint.
        raise ApiError(503, "no printer found", str(error)) from error
    except OSError as error:
        raise ApiError(502, "the printer did not accept the job: {}".format(error),
                       "check it is on, in range, and not mid-job") from error
    finally:
        _print_lock.release()

    return 200, {"ok": True, "port": used, "job_bytes": len(job)}


def _default_prober(port=None):
    from .. import port as port_module

    return port_module.probe(port=port)


def check(body=None, prober=None):
    """Is the printer reachable? Opens the link, closes it, and says so.

    `prober` is the hardware seam, as `sender` is for print_label. `body` is
    accepted so this routes like every other POST handler and ignored because
    there is nothing to configure: the device is whatever discovery resolves,
    and naming one by hand is --port or NELKO_PORT, not a field the browser
    sends.
    """
    probe = prober or _default_prober

    if not _print_lock.acquire(False):
        raise ApiError(409, "the printer is busy with another job",
                       "wait for it to finish and try again")
    try:
        used = probe(port=None)
    except discovery.NoPrinter as error:
        raise ApiError(503, "no printer found", str(error)) from error
    except OSError as error:
        raise ApiError(502, "could not reach the printer: {}".format(error),
                       "check it is on, in range, and not mid-job") from error
    finally:
        _print_lock.release()

    return 200, {"ok": True, "port": used}


def reset_status_cache():
    """Forget the cached scan. For tests, and for --refresh."""
    global _status_cache
    _status_cache = None


def status(refresh=False, scanner=None):
    """Candidates, selection and a human message. Cached: scanning is slow."""
    global _status_cache

    if refresh or _status_cache is None:
        scan = scanner or discovery.scan
        try:
            candidates, message = scan()
        except discovery.NoPrinter as error:
            candidates, message = [], str(error)

        selected = next((c.device for c in candidates
                         if c.confidence == "printer"), None)
        _status_cache = {
            "candidates": [dataclasses.asdict(c) for c in candidates],
            "selected": selected,
            "found": selected is not None,
            "message": message or "printer on {}".format(selected),
        }

    return 200, _status_cache
