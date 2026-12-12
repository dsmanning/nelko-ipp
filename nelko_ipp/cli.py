"""Local and IPP print entry point."""

import argparse
from pathlib import Path
import os
import subprocess
import sys

from PIL import Image

from .document import FORMATS, PM270_LABEL_WIDTH_MM, PM270_STOCKS, pm270_stock, render
from .output import deliver, mac_address, rfcomm_channel


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-output", action="store_true")
    parser.add_argument("--format", choices=FORMATS.split(","))
    parser.add_argument(
        "--model", choices=("pm230", "pm270"),
        default=os.environ.get("NELKO_MODEL", "pm230"),
    )
    parser.add_argument("document", nargs="?", type=Path)
    args = parser.parse_args()
    try:
        if args.check_output:
            directory = os.environ.get("NELKO_CAPTURE_DIR")
            if directory:
                if not Path(directory).is_dir() or not os.access(directory, os.W_OK):
                    raise ValueError("NELKO_CAPTURE_DIR must be a writable directory")
            else:
                mac_address(os.environ.get("NELKO_PORT", ""))
                rfcomm_channel(os.environ.get("NELKO_RFCOMM_CHANNEL", "1"))
            return 0

        if args.document is None:
            parser.error("a document is required")
        copies = int(os.environ.get("IPP_COPIES", "1"))
        if copies != 1:
            raise ValueError("only one copy per job is supported")
        stock = None
        if args.model == "pm270":
            stock = pm270_stock(os.getenv("IPP_MEDIA", ""), os.getenv("IPP_MEDIA_COL", ""))
        packets = render(
            args.document,
            args.format or os.environ.get("CONTENT_TYPE", ""),
            model=args.model, stock=stock,
        )
        expected = (PM270_LABEL_WIDTH_MM, *PM270_STOCKS[stock]) if stock else None
        deliver(packets, expected=expected)
    except (OSError, ValueError, subprocess.SubprocessError,
            Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
