"""A list of names with their values, for the screens that change something."""

from collections.abc import Callable
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from textual.binding import Binding
from textual.content import Content
from textual.widgets.option_list import Option

from dspace_tui.widgets import ServerList


@dataclass(frozen=True)
class Row:
    """A line of the form."""

    label: str
    value: str = ""
    # What is wrong with it
    problem: str = ""
    help: str = ""
    # What happens with enter. Without it, the row is only to read
    open: Callable[[], None] | None = None
    delete: Callable[[], None] | None = None
    is_heading: bool = False
    mandatory: bool = False
    # What it is about, for the screens that need to know
    what: Any = None


class FormList(ServerList):
    """Names with their values, one below the other, under headings."""

    BINDINGS = [Binding("enter", "select", "Fill in")]
    LABEL = 26
    # Which part of the width they may take
    SHARE = 1 / 3

    def __init__(self, **kwargs: Any):
        super().__init__(**kwargs)
        self.rows: Sequence[Row] = []

    def show(self, rows: Sequence[Row]) -> None:
        """Draw it again, with the cursor on the same line."""
        highlighted = self.highlighted
        self.rows = rows
        self.sentence = None
        self.draw()
        if highlighted is not None:
            # What was on the line can be gone, and then the one before it is the closest
            before = [place for place in range(min(highlighted + 1, len(rows))) if not rows[place].is_heading]
            highlighted = before[-1] if before else None
        self.highlighted = self.first(lambda row: True) if highlighted is None else highlighted

    def first(self, wanted: Callable[[Row], bool]) -> int | None:
        """The first line that is not only a heading."""
        return next((place for place, row in enumerate(self.rows) if not row.is_heading and wanted(row)), None)

    @property
    def current(self) -> Row | None:
        if self.sentence or self.highlighted is None or self.highlighted >= len(self.rows):
            return None
        return self.rows[self.highlighted]

    def draw(self) -> None:
        room = self.room
        self.set_options(
            Option(self.line(row, room, first=place == 0), disabled=row.is_heading)
            for place, row in enumerate(self.rows)
        )

    def line(self, row: Row, room: int, first: bool) -> Content:
        problem = (f"✕ {row.problem}", "$text-error") if row.problem else ""
        if row.is_heading:
            return Content.assemble("" if first else "\n", (row.label, "bold $text-accent"), "  ", problem)
        width = min(self.LABEL, int(room * self.SHARE))
        star = " *" if row.mandatory else ""
        label = Content.styled(row.label, "$foreground 60%").truncate(width - len(star), ellipsis=True)
        label = Content.assemble(label, (star, "$text-accent")).pad_right(max(width - label.cell_length - len(star), 0))
        value = Content.styled(row.value or ("" if problem else "–"), "" if row.value else "$foreground 40%")
        value = Content.assemble(value, "  " if row.value and problem else "", problem)
        return Content.assemble(label, "  ", value.truncate(room - width - 2, ellipsis=True))


class NameList(FormList):
    """Names that open something, each with a few words about it."""

    BINDINGS = [Binding("enter", "select", "Open")]

    def line(self, row: Row, room: int, first: bool) -> Content:
        if row.is_heading:
            return Content.assemble(
                "" if first else "\n", (row.label, "bold $text-accent"), "  ", (row.value, "$foreground 60%")
            )
        if not row.label:
            return Content.styled(row.value, "$foreground 60%")
        value = Content.styled(row.value, "$foreground 60%").truncate(room // 2, ellipsis=True)
        label = Content.styled(row.label, "bold").truncate(room - value.cell_length - 2, ellipsis=True, pad=True)
        return Content.assemble(label, "  ", value)
