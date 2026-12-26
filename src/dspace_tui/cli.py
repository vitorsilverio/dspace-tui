"""The ``dspace-tui`` command."""

import argparse
from collections.abc import Sequence
from importlib.metadata import version

from dspace_tui.app import DSpaceTui


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="dspace-tui", description="Explore and manage any DSpace repository from the terminal."
    )
    parser.add_argument("server", help="address of the REST API, such as https://demo.dspace.org/server")
    parser.add_argument("--version", action="version", version=f"dspace-tui {version('dspace-tui')}")
    arguments = parser.parse_args(argv)
    DSpaceTui(arguments.server).run()
