"""Build TSPL print jobs for the Nelko PM230.

The byte format here is not invented: it is replicated from an Android HCI snoop
capture of the official Nelko app, and `tests/test_tspl.py` asserts we reproduce a
real captured job byte for byte. See research/FINDINGS.md.
"""

EOL = b"\r\n"
BITMAP_MODE = 1


def build_job(*, bitmap, width_bytes, height_dots, label_width_mm,
              label_height_mm, density, x, y):
    """Return the complete byte stream for one label."""
    head = EOL.join([
        b"\x1b!?",
        f"SIZE {label_width_mm:.1f} mm,{label_height_mm:.1f} mm".encode(),
        b"DIRECTION 0,0",
        f"DENSITY {density}".encode(),
        b"CLS",
        b"PRINT 1",
        f"BITMAP {x},{y},{width_bytes},{height_dots},{BITMAP_MODE},".encode(),
    ])
    return head + bitmap + b"ALLEND" + EOL + EOL
