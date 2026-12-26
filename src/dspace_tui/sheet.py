"""Files for a spreadsheet."""

import csv
from collections.abc import Iterable
from collections.abc import Sequence
from pathlib import Path

from dspace_tui.item import downloads_folder
from dspace_tui.item import free_path


def plain(text: str) -> str:
    """A title that starts like a formula would be one in a spreadsheet."""
    return f"'{text}" if text.startswith(("=", "+", "-", "@")) else text


def write_sheet(name: str, columns: Sequence[str], rows: Iterable[Sequence[str]]) -> Path:
    """Write a CSV file in the folder of the downloads."""
    path = free_path(downloads_folder(), name)
    # With the mark that Excel needs to read the accents
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(columns)
        writer.writerows([plain(cell) for cell in row] for row in rows)
    return path
