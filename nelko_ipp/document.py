"""Convert one document into a list of complete PM230 label packets."""

from functools import partial
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import warnings

from PIL import Image, ImageOps
from nelko.job import PRINT_WIDTH_DOTS, build_image_job


FORMATS = "application/pdf,image/png,image/jpeg,image/pwg-raster"
IMAGE_FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG"}
MAX_BYTES = 20 * 1024 * 1024
MAX_PAGES = 20
# 300 mm of paper at 8 dots/mm, including the driver's 8-dot margins.
MAX_HEIGHT = 2384
# Windows' PWG Raster path can turn a pure-white page background into RGB
# values around 250. Floyd-Steinberg dithering turns that small tint into dots.
NEAR_WHITE_THRESHOLD = 248
Image.MAX_IMAGE_PIXELS = 16_000_000

# The bitmap starts 1 mm from the edge and leaves 1 mm at the other end.
PM270_LABEL_WIDTH_MM = 54
PM270_RASTER_WIDTH_DOTS = 384
# The last ~2 mm of a full row appeared at the opposite edge on hardware.
# Keep 48-byte rows but leave their final two bytes white.
PM270_CONTENT_WIDTH_DOTS = PM270_RASTER_WIDTH_DOTS - 16
PM270_BITMAP_Y = 8
PM270_STOCKS = {"54x15-gap6": (15, 6), "54x30-gap6": (30, 6)}
PM270_SUPPORTED_STOCK = "54x15-gap6"
PM230_SUPPORTED_STOCK = "54x60-continuous"


def pm270_stock(media, collection):
    """Read explicit IPP job options, ignoring the separate printer defaults."""
    names = [media] if media else []
    names.extend(re.findall(r"\bmedia-size-name=([^ }]+)", collection))
    requested = set()
    for name in names:
        for stock, (height, _) in PM270_STOCKS.items():
            if name == f"custom_label_54x{height}mm":
                requested.add(stock)
                break
        else:
            raise ValueError(f"unsupported PM270 media {name!r}")

    dimensions = dict(re.findall(r"\b([xy])-dimension=(\d+)(?=[ }])", collection))
    if dimensions or "media-size=" in collection:
        for stock, (height, _) in PM270_STOCKS.items():
            if dimensions == {"x": "5400", "y": str(height * 100)}:
                requested.add(stock)
                break
        else:
            raise ValueError("unsupported PM270 media dimensions")
    if len(requested) > 1:
        raise ValueError("conflicting PM270 media and media-col")
    return requested.pop() if requested else PM270_SUPPORTED_STOCK


def image_packet(path, image_format, *, fill_width=False):
    """Normalize orientation and opacity before invoking the upstream encoder."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(path, formats=[image_format]) as source:
            image = ImageOps.exif_transpose(source)

    width = PRINT_WIDTH_DOTS if fill_width else min(image.width, PRINT_WIDTH_DOTS)
    height = max(1, round(image.height * width / image.width))
    if height > MAX_HEIGHT:
        raise ValueError("label exceeds the 300 mm length limit")

    rgba = image.convert("RGBA")
    background = Image.new("RGBA", rgba.size, "white")
    background.alpha_composite(rgba)
    gray = background.convert("L").resize((width, height), Image.Resampling.LANCZOS)
    # Normalize near-white page backgrounds only when the resized page looks
    # like black-and-white artwork. Grayscale photos keep their highlight detail.
    if is_black_and_white_artwork(gray):
        gray = gray.point(lambda value: 255 if value >= NEAR_WHITE_THRESHOLD else value)
    return build_image_job(gray)


def pm270_image_packet(path, image_format, *, stock):
    """Fit one page into the full PM270 raster."""
    label_height, gap = PM270_STOCKS[stock]
    raster_height = label_height * 8 - 2 * PM270_BITMAP_Y
    content_width = PM270_CONTENT_WIDTH_DOTS
    content_height = raster_height
    if label_height == 30:
        # The 45 mm trial still left 1 mm more white on the left.
        # Trim 8 more dots on the right to move the center left 4 dots.
        content_width -= 16
        content_height -= 12
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(path, formats=[image_format]) as source:
            image = ImageOps.exif_transpose(source)

    rgba = image.convert("RGBA")
    background = Image.new("RGBA", rgba.size, "white")
    background.alpha_composite(rgba)
    gray = background.convert("L")

    scale = min(
        1.0,
        content_width / gray.width,
        content_height / gray.height,
    )
    width = max(1, round(gray.width * scale))
    height = max(1, round(gray.height * scale))
    if (width, height) != gray.size:
        gray = gray.resize((width, height), Image.Resampling.LANCZOS)

    if is_black_and_white_artwork(gray):
        gray = gray.point(
            lambda value: 255 if value >= NEAR_WHITE_THRESHOLD else value
        )

    raster = Image.new(
        "L", (PM270_RASTER_WIDTH_DOTS, raster_height), 255
    )
    left = (content_width - width) // 2
    top = (content_height - height) // 2
    raster.paste(gray, (left, top))

    packet = build_image_job(
        raster,
        density=10,
        x=0,
        y=PM270_BITMAP_Y,
        width_dots=PM270_RASTER_WIDTH_DOTS,
    )
    size_command = (
        f"SIZE {PM270_LABEL_WIDTH_MM:.1f} mm,"
        f"{label_height:.1f} mm\r\n"
    ).encode()
    if size_command not in packet:
        raise ValueError("PM270 renderer produced an unexpected media size")
    return packet.replace(
        size_command,
        size_command + f"GAP {gap:g} mm,0 mm\r\n".encode(),
        1,
    )


def is_black_and_white_artwork(gray):
    """Recognize mostly white pages with dark marks and few midtones."""
    histogram = gray.histogram()
    pixels = gray.width * gray.height
    near_white = sum(histogram[248:])
    dark = sum(histogram[:32])
    midtones = sum(histogram[32:248])
    return (near_white >= pixels * 0.70 and dark >= pixels * 0.005
            and midtones <= pixels * 0.20)


def render(path, content_type, *, model="pm230", stock=None):
    """Return packets in page order, or raise before any packet is delivered."""
    if model == "pm230":
        if stock not in (None, PM230_SUPPORTED_STOCK):
            raise ValueError(f"unsupported PM230 stock {stock!r}")
        packet_for = image_packet
    elif model == "pm270":
        if stock is None:
            stock = PM270_SUPPORTED_STOCK
        if stock not in PM270_STOCKS:
            raise ValueError(f"unsupported PM270 stock {stock!r}")
        packet_for = partial(pm270_image_packet, stock=stock)
    else:
        raise ValueError(f"unsupported printer model {model!r}")

    path = Path(path).resolve()
    if not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError("document must be between 1 byte and 20 MiB")
    if content_type == "application/octet-stream":
        with path.open("rb") as document:
            signature = document.read(8)
        if signature == b"RaS2PwgR":
            content_type = "image/pwg-raster"
        elif signature.startswith(b"%PDF-"):
            content_type = "application/pdf"
        elif signature == b"\x89PNG\r\n\x1a\n":
            content_type = "image/png"
        elif signature.startswith(b"\xff\xd8\xff"):
            content_type = "image/jpeg"
    if content_type in IMAGE_FORMATS:
        return [packet_for(path, IMAGE_FORMATS[content_type])]
    if content_type not in ("application/pdf", "image/pwg-raster"):
        raise ValueError(f"unsupported document type {content_type!r}")

    with TemporaryDirectory(prefix="nelko-pdf-") as directory:
        prefix = Path(directory) / "page"
        if content_type == "application/pdf":
            command = ["pdftoppm", "-l", str(MAX_PAGES + 1), "-scale-to",
                       "2400", "-png", str(path), str(prefix)]
            pattern, image_format = "page-*.png", "PNG"
        else:
            command = ["/usr/local/bin/pwg-to-pnm", str(path), directory]
            pattern, image_format = "page-*.pnm", "PPM"
        subprocess.run(command, stdout=subprocess.DEVNULL, check=True, timeout=45)
        pages = sorted(Path(directory).glob(pattern),
                       key=lambda page: int(page.stem.split("-")[-1]))
        if not 1 <= len(pages) <= MAX_PAGES:
            raise ValueError(f"PDF must have between 1 and {MAX_PAGES} pages")
        if model == "pm270":
            return [packet_for(page, image_format) for page in pages]
        return [packet_for(page, image_format, fill_width=True) for page in pages]
