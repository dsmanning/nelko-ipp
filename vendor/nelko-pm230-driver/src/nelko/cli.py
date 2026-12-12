"""Command line interface: nelko text|image|qr|barcode|web."""
import argparse
import sys

from . import compose as compose_module
from .job import build_image_job


def _build_parser():
    # Shared options live on a parent so they work either side of the
    # subcommand: `nelko --dry-run text hi` and `nelko text hi --dry-run`.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--density", type=int, default=10,
                        help="print darkness, 0-15 (default: 10)")
    common.add_argument("--port", help="COM port; auto-detected if omitted")
    common.add_argument("--dry-run", action="store_true",
                        help="build the job but do not print")
    common.add_argument("--save-job", metavar="FILE",
                        help="write the raw job bytes to FILE")
    common.add_argument("--preview", metavar="PNG",
                        help="write what would be printed to a PNG")

    parser = argparse.ArgumentParser(
        prog="nelko", parents=[common],
        description="Print to a Nelko PM230 over Bluetooth.")
    sub = parser.add_subparsers(dest="command", required=True)

    text = sub.add_parser("text", parents=[common], help="print a text label")
    text.add_argument("text")
    text.add_argument("--size", type=int, default=40, help="font size in dots")
    text.add_argument("--align", choices=compose_module.render.ALIGNMENTS,
                      default="left",
                      help="align the text against the label (default: left)")

    image = sub.add_parser("image", parents=[common], help="print an image file")
    image.add_argument("path")
    image.add_argument("--rotate", type=int,
                       choices=compose_module.ROTATIONS, default=0,
                       help="turn the image clockwise, in degrees (default: 0)")

    qr = sub.add_parser("qr", parents=[common], help="print a QR code")
    qr.add_argument("data")

    barcode = sub.add_parser("barcode", parents=[common], help="print a barcode")
    barcode.add_argument("data")
    barcode.add_argument("--symbology", default="code128")

    web = sub.add_parser("web", parents=[common],
                         help="serve the browser UI")
    web.add_argument("--host", default="127.0.0.1",
                     help="interface to bind (default: 127.0.0.1, this machine "
                          "only; 0.0.0.0 lets your phone reach it)")
    web.add_argument("--http-port", type=int, default=8080, dest="http_port",
                     help="TCP port for the web UI (default: 8080). Note this "
                          "is not --port, which is the printer's serial port.")
    web.add_argument("--open", action="store_true", dest="open_browser",
                     help="open a browser at the URL")

    return parser


def _spec(args):
    """The compose spec for these arguments."""
    spec = {"mode": args.command}
    if args.command == "text":
        spec["text"] = args.text
        spec["size"] = args.size
        spec["align"] = args.align
    elif args.command == "qr":
        spec["data"] = args.data
    elif args.command == "barcode":
        spec["data"] = args.data
        spec["symbology"] = args.symbology
    elif args.command == "image":
        spec["path"] = args.path
        spec["rotate"] = args.rotate
    return spec


def main(argv=None):
    args = _build_parser().parse_args(argv)

    if args.command == "web":
        from .web import server

        return server.serve(host=args.host, http_port=args.http_port,
                            open_browser=args.open_browser)

    try:
        image = compose_module.compose(_spec(args))
    except compose_module.ComposeError as error:
        raise SystemExit("nelko: {}".format(error))

    job = build_image_job(image, density=args.density)

    if args.preview:
        image.save(args.preview)
    if args.save_job:
        with open(args.save_job, "wb") as handle:
            handle.write(job)

    if args.dry_run:
        print(f"dry run: {len(job)} bytes, {image.width}x{image.height} dots")
        return 0

    from . import port as port_module
    used = port_module.send(job, port=args.port)
    print(f"printed {len(job)} bytes via {used}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
