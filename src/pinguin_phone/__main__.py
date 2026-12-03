"""CLI & GUI entrypoint for PinguinPhone."""

from __future__ import annotations

import argparse
from typing import List, Optional

from . import APP_ID, APP_NAME, __version__
from .i18n import set_language


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pinguin-phone",
        description="Mirror and control your Android phone via USB and transfer files easily.",
    )
    parser.add_argument(
        "--lang",
        help="Override UI language code (e.g. 'de' or 'en').",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{APP_NAME} {__version__}",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.lang:
        set_language(args.lang)

    from gi.repository import GLib
    from .ui.app import PinguinPhoneApp

    GLib.set_prgname(APP_ID)
    GLib.set_application_name(APP_NAME)

    app = PinguinPhoneApp()
    # Pass APP_ID as argv[0] so Wayland/GTK4 sets prgname & app_id cleanly.
    return app.run([APP_ID])


if __name__ == "__main__":
    raise SystemExit(main())
