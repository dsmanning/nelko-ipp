"""Turn a label spec into an image, for whichever front end asked.

The CLI and the web API both come through here, so a change to how a QR code is
drawn changes both or neither. MODES is the one list of what can be printed; the
web API validates against it rather than keeping a second copy that drifts.
"""
import base64
import binascii
import io

from . import render

PRINT_WIDTH_DOTS = 384

# A 384-dot-wide label this tall is two metres of paper. The ceiling is here to
# stop a pathological input exhausting memory during rasterising; the friendlier
# limit, which refuses to *print* an over-long label, lives in the web API.
MAX_HEIGHT_DOTS = 16000


class ComposeError(ValueError):
    """The spec cannot be turned into an image."""


def _text(spec):
    align = spec.get("align") or "left"
    if align not in render.ALIGNMENTS:
        raise ComposeError("align must be one of {}; got {!r}".format(
            ", ".join(render.ALIGNMENTS), spec.get("align")))
    return render.render_text(spec["text"], size=spec.get("size", 40),
                              align=align)


def _qr(spec):
    return render.render_qr(spec["data"])


def _barcode(spec):
    return render.render_barcode(spec["data"],
                                 symbology=spec.get("symbology", "code128"))


ROTATIONS = (0, 90, 180, 270)


def _rotation(spec):
    """The requested clockwise rotation, in degrees, validated."""
    value = spec.get("rotate") or 0
    # bool is an int subclass; True would otherwise be compared as 1.
    if isinstance(value, bool) or value not in ROTATIONS:
        raise ComposeError("rotate must be one of {}; got {!r}".format(
            ", ".join(str(step) for step in ROTATIONS), spec.get("rotate")))
    return value


def _transposition(rotate):
    """The Pillow transposition that turns the image `rotate` degrees clockwise.

    Pillow names its transpositions anticlockwise, so this mapping reads
    inverted on purpose: ROTATE_270 is what turns a picture a quarter turn to
    the right, which is what someone pressing a rotate button means.
    """
    from PIL import Image

    return {90: Image.Transpose.ROTATE_270,
            180: Image.Transpose.ROTATE_180,
            270: Image.Transpose.ROTATE_90}[rotate]


def _image(spec):
    from PIL import Image

    rotate = _rotation(spec)

    if spec.get("path"):
        source = spec["path"]
    elif spec.get("image_b64"):
        try:
            source = io.BytesIO(base64.b64decode(spec["image_b64"], validate=True))
        except (binascii.Error, ValueError) as error:
            raise ComposeError("image_b64 is not valid base64") from error
    else:
        raise ComposeError("an image needs either path or image_b64")

    try:
        image = Image.open(source)
    except OSError as error:
        raise ComposeError("that file is not an image we can read") from error

    # Rotating decodes the pixels, so the ceiling has to be checked first --
    # on the rotated dimensions, which is a swap of two numbers off the
    # header rather than anything that touches the image data. compose()
    # checks again afterwards; this is the check that has to happen here.
    width, height = image.size
    if rotate in (90, 270):
        width, height = height, width
    guard_height(width, height)

    if rotate:
        image = image.transpose(_transposition(rotate))
    return image


# "required" is what a caller must supply. Image is the exception: it takes
# either of two fields, so _image does its own checking and this stays empty.
#
# "web_fields" is the allowlist of spec fields an HTTP request may set for this
# mode -- the whole spec, not the difference from some list of things to strip,
# because a denylist silently admits whatever a later mode adds. Note what is
# absent from image: `path` is CLI-only. It reads a file off this machine, so a
# request that could set it would turn the server into a file-exfiltration
# oracle and let any peer print any local image. A new mode's new field is
# unreachable from the web until it is named here, which is the intended
# direction to fail in.
MODES = {
    "text": {"build": _text, "required": ("text",),
             "web_fields": ("text", "size", "align")},
    "image": {"build": _image, "required": (),
              "web_fields": ("image_b64", "rotate")},
    "qr": {"build": _qr, "required": ("data",),
           "web_fields": ("data",)},
    "barcode": {"build": _barcode, "required": ("data",),
                "web_fields": ("data", "symbology")},
}


def projected_height(width, height):
    """Height in dots once raster.to_raster has fitted the image to the printer.

    to_raster only scales images *wider* than the print width; narrower ones
    keep their height and are padded with white.
    """
    if width > PRINT_WIDTH_DOTS:
        return max(1, round(height * PRINT_WIDTH_DOTS / width))
    return height


def guard_height(width, height):
    """Refuse a label taller than the memory ceiling, from dimensions alone.

    Separate from compose() because _image has to apply it before rotating,
    which is the step that would decode the pixels this is protecting against.
    """
    projected = projected_height(width, height)
    if projected > MAX_HEIGHT_DOTS:
        raise ComposeError(
            "that label would be {} dots tall; the limit is {} "
            "({} mm of paper)".format(projected, MAX_HEIGHT_DOTS,
                                      MAX_HEIGHT_DOTS // 8))
    return projected


def compose(spec):
    """Return the image for `spec`. Pure: no hardware, no network, no files written.

    Image.open is lazy, so the size check below runs before any pixels are
    decoded -- which is the point of having it.
    """
    mode = spec.get("mode")
    if mode not in MODES:
        raise ComposeError(
            "unknown mode {!r}; expected one of {}".format(
                mode, ", ".join(sorted(MODES))))

    image = MODES[mode]["build"](spec)

    guard_height(image.width, image.height)
    return image
