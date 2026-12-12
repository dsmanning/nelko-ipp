"""Turn PIL images into the packed 1-bit rows the TSPL BITMAP command expects.

Bit 0 = black dot (standard TSPL), MSB first within each byte. Rows therefore
start all-ones (white) and black pixels clear bits.
"""
from PIL import Image

WHITE = 255          # mode "1" reads back as 255 for white and 0 for black


def to_bitmap(img, width_dots=384):
    """Return the bitmap that prints: `width_dots` wide, one bit per dot.

    Images wider than the print head are scaled down; narrower ones are
    left-aligned on white. The padding is the point: the head lays down a full
    `width_dots` row whatever the source width, so a bitmap only as wide as a
    small image is not what the printer emits -- and the preview, which is this
    image, would be showing something else stretched to the panel.

    Greyscale is Floyd-Steinberg dithered, so photographs survive the trip to
    one bit per dot.
    """
    img = img.convert("L")
    width, height = img.size

    if width > width_dots:
        height = max(1, round(height * width_dots / width))
        img = img.resize((width_dots, height), Image.LANCZOS)
        width = width_dots

    bw = img.convert("1")                       # Floyd-Steinberg by default
    if width >= width_dots:
        return bw

    # Dither first, pad second. Padding the greyscale image beforehand would
    # let the last column's diffused error spill into the margin, changing
    # every byte a narrow source produces -- to_raster's own padding, which
    # this replaces, could not do that.
    padded = Image.new("1", (width_dots, height), WHITE)
    padded.paste(bw, (0, 0))
    return padded


def to_raster(img, width_dots=384):
    """Return (packed_bytes, width_bytes, height_dots).

    Packs to_bitmap's output. The bitmap is already the full width, so the row
    initialiser below only ever covers the sub-byte tail of a width_dots that
    is not a multiple of eight.
    """
    bw = to_bitmap(img, width_dots=width_dots)
    width, height = bw.size
    width_bytes = (width_dots + 7) // 8
    px = bw.load()

    out = bytearray()
    for y in range(height):
        row = bytearray(b"\xff" * width_bytes)      # unwritten area stays white
        for x in range(width):
            if px[x, y] == 0:                       # mode "1": 0 is black
                row[x >> 3] &= ~(0x80 >> (x & 7)) & 0xFF
        out.extend(row)
    return bytes(out), width_bytes, height
