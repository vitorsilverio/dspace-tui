"""Items that appear in more collections than the one that they belong to. DSpace calls it mapping."""

from collections.abc import Sequence

from dspace import DSpaceObject
from dspace.content import CollectionAction
from textual.binding import Binding
from textual.content import Content

from dspace_tui import objects
from dspace_tui.connection import every
from dspace_tui.dialogs import Finder
from dspace_tui.dialogs import Question
from dspace_tui.manage import ManageScreen
from dspace_tui.rows import FormList
from dspace_tui.rows import NameList
from dspace_tui.rows import Row

# The screen has no pages, and a collection can have thousands
MOST = 100


class MappedInScreen(ManageScreen):
    """The collections where an item appears."""

    BINDINGS = [Binding("a", "add", "Show it in another")]
    NAME = "Collections"
    LIST = NameList

    def __init__(self, obj: DSpaceObject, tab: str):
        super().__init__(obj, tab)
        self.owner: DSpaceObject | None = None
        self.others: Sequence[DSpaceObject] = ()

    async def load(self) -> None:
        found = await self.fill(self.query_one("#form", FormList), self.find)
        if found is not None:
            self.owner, self.others = found
            self.show()

    async def find(self) -> tuple[DSpaceObject | None, list[DSpaceObject]]:
        client = self.client
        owner = await client.get_item_owning_collection(self.obj)
        return owner, await every(client, client.get_item_mapped_collections(self.obj, size=100))

    def show(self) -> None:
        rows = []
        if self.owner:
            text = "The item belongs to this collection. To change that, move the item to another one."
            rows += [
                Row("Where it belongs", is_heading=True),
                Row(objects.title(self.owner), help=text),
            ]
        rows.append(Row("Where it appears too", is_heading=True))
        rows += [
            Row(
                objects.title(one),
                help="The item appears in this collection too. It is the same item, with the same address.",
                delete=lambda one=one: self.ask_remove(one),
            )
            for one in self.others
        ]
        self.show_rows(rows, "Press a to show it in another collection.")

    def action_add(self) -> None:
        async def find(text: str) -> list[DSpaceObject]:
            here = {one.uuid for one in (self.owner, *self.others) if one}
            page = await self.client.find_authorized_collections(CollectionAction.SUBMIT, query=text or None, size=50)
            return [one for one in page.objects if one.uuid not in here]

        def chosen(collection: DSpaceObject | None) -> None:
            if collection:
                self.change(self.client.map_item, self.obj, collection)

        label = lambda one: Content(objects.title(one))  # noqa: E731
        self.app.push_screen(Finder("Show it in", "Type to find a collection", find, label), chosen)

    def ask_remove(self, collection: DSpaceObject) -> None:
        def remove(sure: bool | None) -> None:
            if sure:
                self.change(self.client.unmap_item, self.obj, collection)

        text = f"{objects.title(collection)}\n\nThe item stays in the collection that it belongs to."
        self.app.push_screen(Question("Stop showing it in this collection", text, "Stop showing it", True), remove)


class MappedItemsScreen(ManageScreen):
    """The items of other collections that appear in this one."""

    BINDINGS = [Binding("a", "add", "Show another item")]
    NAME = "Items of other collections"
    LIST = NameList

    def __init__(self, obj: DSpaceObject, tab: str):
        super().__init__(obj, tab)
        self.items: Sequence[DSpaceObject] = ()

    async def load(self) -> None:
        found = await self.fill(
            self.query_one("#form", FormList), self.client.get_collection_mapped_items, self.obj, size=MOST
        )
        if found is None:
            return
        self.items, total = found.objects, found.page.totalElements
        rows = [
            Row(
                objects.title(one),
                objects.about(one),
                help=f"{objects.title(one)}\n\nIt belongs to another collection, and appears in this one too.",
                open=lambda one=one: self.app.open_item(one),
                delete=lambda one=one: self.ask_remove(one),
            )
            for one in self.items
        ]
        if total > len(rows):
            rows.insert(0, Row(f"The first {len(rows):,} of {total:,}", is_heading=True))
        self.show_rows(rows, "No items of other collections appear in this one. Press a to show one.")

    def action_add(self) -> None:
        async def find(text: str) -> list[DSpaceObject]:
            found = await self.client.search(query=text or None, dso_type="item", size=30)
            here = {one.uuid for one in self.items}
            return [hit.object for hit in found.hits if hit.object.uuid not in here]

        def chosen(item: DSpaceObject | None) -> None:
            if item:
                self.change(self.client.map_item, item, self.obj)

        label = lambda one: Content.assemble(  # noqa: E731
            objects.title(one), "  ", (objects.about(one), "$foreground 60%")
        )
        self.app.push_screen(
            Finder(f"Show it in {objects.title(self.obj)}", "Type to find an item", find, label), chosen
        )

    def ask_remove(self, item: DSpaceObject) -> None:
        def remove(sure: bool | None) -> None:
            if sure:
                self.change(self.client.unmap_item, item, self.obj)

        text = f"{objects.title(item)}\n\nIt stays in the collection that it belongs to."
        self.app.push_screen(Question("Stop showing this item here", text, "Stop showing it", True), remove)
