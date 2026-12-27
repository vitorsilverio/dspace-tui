"""What every new item of a collection starts with. DSpace calls it the item template."""

from typing import Any

from dspace import DSpaceObject
from dspace import MetadataPatch
from dspace.dspace_objects import DSpaceItemTemplate
from textual.binding import Binding
from textual.content import Content

from dspace_tui import objects
from dspace_tui.dialogs import Question
from dspace_tui.metadata import MetadataScreen
from dspace_tui.metadata import ValueEditor
from dspace_tui.rows import FormList


def nothing() -> DSpaceItemTemplate:
    """What a collection without a template has."""
    return DSpaceItemTemplate(type="itemtemplate")


class FirstValue(ValueEditor):
    """The first value of a template, which the collection only gets with it."""

    def __init__(self, collection: DSpaceObject):
        super().__init__(nothing())
        self.collection = collection

    async def send(self, patches: list[MetadataPatch]) -> DSpaceObject:
        client = self.app.client
        # Someone else can have made one just now, and a collection only has one
        found = await client.get_collection_item_template(self.collection)
        return await client.update_item_template(found or await client.create_item_template(self.collection), patches)


class TemplateScreen(MetadataScreen):
    """The metadata that new items start with."""

    BINDINGS = [Binding("x", "clear", "Clear it all")]

    def __init__(self, collection: DSpaceObject, tab: str):
        super().__init__(nothing(), tab)
        self.collection = collection

    @property
    def exists(self) -> bool:
        return bool(self.obj.uuid)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return self.exists if action == "clear" else super().check_action(action, parameters)

    def show_title(self) -> None:
        title = f"What new items of {objects.title(self.collection)} start with"
        self.query_one("#form").border_title = Content(title)

    async def load(self) -> None:
        async def find() -> list[Any]:
            return [await self.client.get_collection_item_template(self.collection)]

        if found := await self.fill(self.query_one("#form", FormList), find):
            self.obj = found[0] or nothing()
            self.show()

    def empty(self) -> str:
        return "New items start with nothing filled in. Press a to add a value that all of them will have."

    def action_add(self) -> None:
        self.write(ValueEditor(self.obj) if self.exists else FirstValue(self.collection))

    def action_clear(self) -> None:
        def clear(sure: bool | None) -> None:
            if sure:
                self.change(self.client.delete_item_template, self.obj)

        text = "New items start with nothing filled in. The ones that are there already don't change."
        self.app.push_screen(Question("Clear what new items start with", text, "Clear it", loses_something=True), clear)
