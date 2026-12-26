"""What an item, a collection or a community says about itself."""

from collections.abc import Container

from dspace import DSpaceObject
from dspace import Metadata
from rich.style import Style
from rich.table import Table
from rich.text import Text
from textual.containers import VerticalScroll
from textual.content import Content
from textual.style import Style as ContentStyle
from textual.widgets import Static

from dspace_tui import objects
from dspace_tui.entities import UUID
from dspace_tui.entities import VIRTUAL

# What DSpace 9 and 10 write when the item that a value should come from doesn't have it
NOTHING = "#PLACEHOLDER_PARENT_METADATA_VALUE#"
# The short ones, for each kind of item
FACTS = (
    "dc.date.issued",
    "dc.type",
    "dc.publisher",
    "person.jobTitle",
    "person.affiliation.name",
    "organization.address.addressLocality",
    "organization.address.addressCountry",
)


class Details(VerticalScroll):
    """The metadata that people read, or all of it."""

    def compose(self):
        yield Static(markup=False)

    def show(self, obj: DSpaceObject | None, everything: bool = False, linked: Container[str] = ()) -> None:
        """Show an object. The values that have one of the linked ids lead to another item."""
        text = self.query_one(Static)
        self.scroll_home(animate=False)
        if obj is None:
            text.update("")
        elif everything:
            text.update(all_metadata(obj, linked))
        else:
            text.update(summary(obj, linked))


def link_of(value: Metadata, obj: DSpaceObject, linked: Container[str]) -> str:
    """What a click on a value does, when it leads to another item."""
    # DSpace also keeps the ids of the items that some values came from, in dspace.virtualsource
    authority = value.authority or value.value or ""
    leads = VIRTUAL.fullmatch(authority) or (UUID.fullmatch(authority) and authority in linked)
    # Nothing else of what the server says gets here, because it becomes a command
    return f"app.follow('{authority}', '{obj.uuid}')" if leads and UUID.fullmatch(obj.uuid or "") else ""


def own(obj: DSpaceObject, name: str) -> str:
    """What the item says about itself. A publication also has the ORCID of its authors, for example."""
    found = (obj.metadata or {}).get(name, [])
    return next((objects.one_line(value.value) for value in found if not VIRTUAL.fullmatch(value.authority or "")), "")


def linked_authors(obj: DSpaceObject, linked: Container[str]) -> Content:
    """The authors, with a line under the ones that are items too."""
    parts = []
    for value in objects.author_values(obj):
        action = link_of(value, obj, linked)
        style = ContentStyle(underline=True) + ContentStyle.from_meta({"@click": action}) if action else ""
        parts.append(Content.styled(objects.one_line(value.value), style))
    return Content("; ").join(parts).stylize_before("$text-secondary")


def summary(obj: DSpaceObject, linked: Container[str] = ()) -> Content:
    """The same fields, in the same order, as the page of an item in the web interface."""
    parts: list[Content | str | tuple[str, str]] = []
    if kind := objects.kind(obj):
        parts += [(f" {objects.kind_name(kind)} ", "on $panel"), "\n"]
    parts.append((objects.title(obj), "bold $text-accent"))
    if objects.author_values(obj):
        parts += ["\n", linked_authors(obj, linked)]
    facts = [own(obj, name) for name in FACTS]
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
    if orcid := own(obj, "person.identifier.orcid"):
        parts += ["\n\n", ("ORCID  ", "$foreground 60%"), orcid]
    return Content.assemble(*parts)


def all_metadata(obj: DSpaceObject, linked: Container[str] = ()) -> Table:
    """Every field with its values."""
    table = Table.grid(padding=(0, 2), expand=True)
    table.add_column(no_wrap=True)
    table.add_column(ratio=1)
    for name, found in sorted((obj.metadata or {}).items()):
        for index, value in enumerate(found):
            language = f"  [{objects.one_line(value.language)}]" if value.language else ""
            action = link_of(value, obj, linked)
            style = Style(underline=True, meta={"@click": action}) if action else ""
            table.add_row(
                Text("" if index else objects.one_line(name), style="bold"),
                Text.assemble((objects.clean(value.value).replace(NOTHING, "–"), style), (language, "dim")),
            )
    return table
