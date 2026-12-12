"""Render text, QR codes and barcodes into printable PIL images."""
from PIL import Image, ImageDraw, ImageFont

PRINT_WIDTH_DOTS = 384

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "DejaVuSans.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
)


def _load_font(size):
    for path in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


LINE_SPACING = 4


def _break_token(word, font, max_width, scratch):
    """Split a token that cannot fit on a line at all (long SKUs, URLs)."""
    parts, current = [], ""
    for char in word:
        if current and scratch.textlength(current + char, font=font) > max_width:
            parts.append(current)
            current = char
        else:
            current += char
    if current:
        parts.append(current)
    return parts


def _wrap(text, font, max_width, scratch):
    """Greedy word wrap. Explicit newlines are honoured."""
    lines = []
    for paragraph in text.split("\n"):
        words = []
        for word in paragraph.split():
            if scratch.textlength(word, font=font) > max_width:
                words.extend(_break_token(word, font, max_width, scratch))
            else:
                words.append(word)
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            trial = current + " " + word
            if scratch.textlength(trial, font=font) <= max_width:
                current = trial
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


ALIGNMENTS = ("left", "center", "right")


def render_text(text, size=40, width_dots=PRINT_WIDTH_DOTS, margin=8,
                align="left"):
    """Render `text` as a black-on-white image the full print width.

    `align` positions the block against the *label*, not merely the lines
    against each other. Pillow's own `align` does the latter: ask it to centre
    a single short line and you get that line centred over a block that is
    still sitting against the left margin, which is not what anyone pressing
    "Center" is asking for. So the lines are aligned by Pillow and the block
    they form is then placed by us.
    """
    if align not in ALIGNMENTS:
        raise ValueError("align must be one of {}; got {!r}".format(
            ", ".join(ALIGNMENTS), align))

    font = _load_font(size)
    scratch = ImageDraw.Draw(Image.new("L", (1, 1)))
    body = "\n".join(_wrap(text, font, width_dots - 2 * margin, scratch))

    left, top, right, bottom = scratch.multiline_textbbox(
        (0, 0), body, font=font, spacing=LINE_SPACING, align=align)
    height = (bottom - top) + 2 * margin

    block = right - left
    if align == "center":
        x = (width_dots - block) / 2
    elif align == "right":
        x = width_dots - margin - block
    else:
        x = margin

    img = Image.new("L", (width_dots, height), 255)
    ImageDraw.Draw(img).multiline_text(
        (x - left, margin - top), body, font=font, fill=0,
        spacing=LINE_SPACING, align=align)
    return img


def render_qr(data, width_dots=PRINT_WIDTH_DOTS, margin=8):
    """Render `data` as a QR code centred on the label.

    Scaling is an integer factor with nearest-neighbour resampling, so the modules
    stay square-edged -- a smoothed QR code is a QR code that will not scan.
    """
    import qrcode

    qr = qrcode.QRCode(border=2,
                       error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(data)
    qr.make(fit=True)
    code = qr.make_image(fill_color="black", back_color="white").convert("L")

    usable = width_dots - 2 * margin
    factor = max(1, usable // code.width)
    side = code.width * factor
    code = code.resize((side, side), Image.NEAREST)

    canvas = Image.new("L", (width_dots, side + 2 * margin), 255)
    canvas.paste(code, ((width_dots - side) // 2, margin))
    return canvas


def render_barcode(data, symbology="code128", width_dots=PRINT_WIDTH_DOTS,
                   margin=8):
    """Render `data` as a barcode scaled to the full print width."""
    import barcode
    from barcode.writer import ImageWriter

    symbol = barcode.get_barcode_class(symbology)(data, writer=ImageWriter())
    img = symbol.render(writer_options={
        "module_height": 12.0,
        "font_size": 8,
        "text_distance": 3.0,
        "quiet_zone": 2.0,
    }).convert("L")

    usable = width_dots - 2 * margin
    height = max(1, round(img.height * usable / img.width))
    img = img.resize((usable, height), Image.LANCZOS)
    img = img.point(lambda v: 0 if v < 128 else 255)

    canvas = Image.new("L", (width_dots, height + 2 * margin), 255)
    canvas.paste(img, (margin, margin))
    return canvas
