"""Assemble a printable TSPL job from a PIL image."""
from .raster import to_raster
from .tspl import build_job

PAPER_WIDTH_MM = 54.0
PRINT_WIDTH_DOTS = 384
DOTS_PER_MM = 8


def label_height_mm(height_dots, y=8):
    """Paper consumed by a bitmap `height_dots` tall, including the y offset twice."""
    return (height_dots + 2 * y) / DOTS_PER_MM


def build_image_job(img, *, density=10, x=0, y=8, width_dots=PRINT_WIDTH_DOTS):
    """Render `img` and wrap it in a complete TSPL job."""
    bitmap, width_bytes, height_dots = to_raster(img, width_dots=width_dots)
    return build_job(
        bitmap=bitmap,
        width_bytes=width_bytes,
        height_dots=height_dots,
        label_width_mm=PAPER_WIDTH_MM,
        label_height_mm=label_height_mm(height_dots, y),
        density=density,
        x=x,
        y=y,
    )
