"""What an item, a collection or a community says about itself."""

from dspace import DSpaceObject
from rich.table import Table
from rich.text import Text
from textual.containers import VerticalScroll
from textual.content import Content
from textual.widgets import Static

from dspace_tui import objects


class Details(VerticalScroll):
    """The metadata that people read, or all of it."""

    def compose(self):
        yield Static(markup=False)

    def show(self, obj: DSpaceObject | None, everything: bool = False) -> None:
        text = self.query_one(Static)
        self.scroll_home(animate=False)
        if obj is None:
            text.update("")
        elif everything:
            text.update(all_metadata(obj))
        else:
            text.update(summary(obj))


def summary(obj: DSpaceObject) -> Content:
    """The same fields, in the same order, as the page of an item in the web interface."""
    parts: list[Content | str | tuple[str, str]] = [(objects.title(obj), "bold $text-accent")]
    if names := objects.authors(obj):
        parts += ["\n", ("; ".join(names), "$text-secondary")]
    facts = [objects.first(obj, name) for name in ("dc.date.issued", "dc.type", "dc.publisher")]
    if facts := [fact for fact in facts if fact]:
        parts += ["\n", (" · ".join(facts), "$foreground 60%")]
    if about := objects.abstract(obj):
        parts += ["\n\n", about]
    if subjects := objects.values(obj, "dc.subject"):
        parts += ["\n\n", Content(" ").join(Content.styled(f" {subject} ", "on $panel") for subject in subjects)]
    for label, names in {
        "Citation": ["dc.identifier.citation"],
        "DOI": ["dc.identifier.doi"],
        "Address": ["dc.identifier.uri"],
        "Rights": ["dc.rights", "dc.rights.uri"],
    }.items():
        if found := objects.values(obj, *names):
            parts += ["\n\n", (f"{label}  ", "$foreground 60%"), "\n".join(found)]
    return Content.assemble(*parts)


def all_metadata(obj: DSpaceObject) -> Table:
    """Every field with its values."""
    table = Table.grid(padding=(0, 2), expand=True)
    table.add_column(no_wrap=True)
    table.add_column(ratio=1)
    for name, found in sorted((obj.metadata or {}).items()):
        for index, value in enumerate(found):
            language = f"  [{objects.one_line(value.language)}]" if value.language else ""
            table.add_row(
                Text("" if index else objects.one_line(name), style="bold"),
                Text.assemble(objects.clean(value.value), (language, "dim")),
            )
    return table
