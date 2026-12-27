"""The fields of a submission whose values can be other items, such as the people who wrote a publication."""

from dspace import AsyncDSpaceClient
from dspace import DSpaceObject
from dspace import FormField
from dspace import Metadata
from textual.binding import Binding
from textual.widgets import TextArea

from dspace_tui import objects
from dspace_tui.checks import is_virtual
from dspace_tui.connection import ServerProblem
from dspace_tui.dialogs import Finder
from dspace_tui.entities import VIRTUAL
from dspace_tui.fields import Save
from dspace_tui.fields import TextEditor
from dspace_tui.fields import Values
from dspace_tui.relating import find_relationship
from dspace_tui.relating import item_line
from dspace_tui.relating import relate
from dspace_tui.relating import ways_of

# What the authority of a value starts with until the item is related to the submission
CHOSEN = "chosen::"


def relationship_of(value: Metadata) -> str:
    """The id of the relationship that a value comes from."""
    found = VIRTUAL.fullmatch(value.authority or "")
    return found[1] if found else ""


class LinkEditor(TextEditor):
    """The values as text, one in each line, where a line can also be an item."""

    BINDINGS = [Binding("ctrl+l", "choose", "Choose an item", priority=True)]

    def __init__(self, field: FormField, values: Values, save: Save, kind: str):
        super().__init__(field, values, save)
        self.kind = kind
        self.hint = f"{self.hint}\nPress ctrl+l to choose one that is in the repository.".strip()
        # Two people can have the same name
        found = [value for of_field in values.values() for value in of_field]
        lines, self.lines, self.known = self.lines, [], {}
        for line, value in zip(lines, found, strict=True):
            self.lines.append(self.remember(objects.one_line(line), value))

    def remember(self, text: str, value: Metadata) -> str:
        """The text that stands for a value here."""
        name, number = text, 1
        while name in self.known and self.known[name].authority != value.authority:
            number += 1
            name = f"{text} [{number}]"
        self.known[name] = value
        return name

    def action_choose(self) -> None:
        relationship = self.field.selectableRelationship

        async def find(text: str) -> list[DSpaceObject]:
            client = self.app.client
            kinds = {way.kind for way in await ways_of(client, self.kind) if way.name == relationship.relationshipType}
            if not kinds:
                raise ServerProblem("The repository has no items for this field.")
            words = f"search.entitytype:({' OR '.join(sorted(kinds))})" + (f" AND ({text})" if text else "")
            found = await client.search(
                query=words, dso_type="item", configuration=relationship.searchConfiguration, size=30
            )
            return [hit.object for hit in found.hits]

        def chosen(item: DSpaceObject | None) -> None:
            if item:
                title = objects.title(item)
                self.put(self.remember(title, Metadata(value=title, authority=f"{CHOSEN}{item.uuid}")))

        self.app.push_screen(Finder(self.title_text, "Type to find it", find, item_line), chosen)

    def put(self, text: str) -> None:
        """Write a line of its own, or in the place of the only value."""
        area = self.query(TextArea)
        if not area:
            self.query_one("Input").value = text
            return
        lines = [line for line in area.first().text.split("\n") if line.strip()]
        area.first().text = "\n".join([*lines, text])
        area.first().move_cursor(area.first().document.end)


async def link(
    client: AsyncDSpaceClient, item: DSpaceObject, field: FormField, before: list[Metadata], wanted: list[Metadata]
) -> list[Metadata]:
    """Relate the chosen items to the one of a submission, and take out the ones that are not wanted any more.

    The answer has the values as the server knows them, in the same order.
    """
    stay = {value.authority for value in wanted}
    for value in before:
        if is_virtual(value) and value.authority not in stay:
            await client.delete_relationship(relationship_of(value))
    values = []
    ways = []
    for value in wanted:
        if (value.authority or "").startswith(CHOSEN):
            other = await client.get_item(value.authority.removeprefix(CHOSEN))
            ways = ways or await ways_of(client, objects.kind(item))
            name = field.selectableRelationship.relationshipType
            way = next(way for way in ways if way.name == name and way.kind == objects.kind(other))
            # Something can have stopped after this one the last time
            made = await find_relationship(client, item, way, other) or await relate(client, item, way, other)
            value = Metadata(value=value.value, authority=f"virtual::{made.id}")
        values.append(value)
    return values
