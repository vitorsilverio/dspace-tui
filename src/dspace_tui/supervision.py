"""The groups that follow a submission before anyone reviews it. DSpace calls it supervision."""

from dspace import AsyncDSpaceClient
from dspace import DSpaceEPersonGroup
from dspace import DSpaceObject
from dspace import PolicyAction
from dspace import SupervisionOrder
from dspace import SupervisionType
from textual.binding import Binding

from dspace_tui import objects
from dspace_tui.connection import every
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Finder
from dspace_tui.dialogs import Question
from dspace_tui.manage import ManageScreen
from dspace_tui.people import find_groups
from dspace_tui.people import who
from dspace_tui.rows import FormList
from dspace_tui.rows import NameList
from dspace_tui.rows import Row

WAYS = {SupervisionType.OBSERVER: "They see it", SupervisionType.EDITOR: "They see it and change it"}


async def who_changes(client: AsyncDSpaceClient, item: DSpaceObject) -> set[str]:
    """The groups that have the permission to change an item."""
    policies = await every(client, client.get_resource_policies(item, size=100))
    groups = await together(client.get_policy_group, [one for one in policies if one.action == PolicyAction.WRITE])
    return {group.uuid for group in none_failed(groups) if group}


class SupervisionScreen(ManageScreen):
    """The groups that follow the item of a submission."""

    BINDINGS = [Binding("a", "add", "Let a group follow it")]
    NAME = "Who follows"
    LIST = NameList

    def __init__(self, obj: DSpaceObject, tab: str):
        super().__init__(obj, tab)
        self.orders: list[tuple[SupervisionOrder, DSpaceEPersonGroup]] = []
        # The groups that can change it, because an order doesn't say what it is for
        self.editors: set[str] = set()

    async def load(self) -> None:
        if (found := await self.fill(self.query_one("#form", FormList), self.find)) is not None:
            self.orders, self.editors = found
            self.show()

    async def find(self) -> tuple[list[tuple[SupervisionOrder, DSpaceEPersonGroup]], set[str]]:
        client = self.client
        orders = await every(client, client.get_item_supervision_orders(self.obj, size=100))
        groups = none_failed(await together(client.get_supervision_order_group, orders))
        return list(zip(orders, groups, strict=True)), await who_changes(client, self.obj) if orders else set()

    def show(self) -> None:
        rows = [
            Row(
                objects.one_line(group.name),
                WAYS[SupervisionType.EDITOR if group.uuid in self.editors else SupervisionType.OBSERVER],
                help="The people of this group find the submission in My DSpace, until it is sent.",
                delete=lambda order=order, group=group: self.ask_remove(order, group),
            )
            for order, group in self.orders
        ]
        self.show_rows(rows, "No group follows this submission. Press a to choose one.")

    def action_add(self) -> None:
        async def find(text: str) -> list[DSpaceObject]:
            here = {group.uuid for _, group in self.orders}
            return [group for group in await find_groups(self.client, text) if group.uuid not in here]

        def chosen(group: DSpaceObject | None) -> None:
            def follow(way: str | None) -> None:
                if way:
                    self.change(self.client.create_supervision_order, self.obj, group, SupervisionType(way))

            if group:
                self.app.push_screen(Choice(f"What can {objects.one_line(group.name)} do?", dict(WAYS)), follow)

        self.app.push_screen(Finder("Which group", "Type its name", find, who), chosen)

    def ask_remove(self, order: SupervisionOrder, group: DSpaceEPersonGroup) -> None:
        def remove(sure: bool | None) -> None:
            if sure:
                self.change(self.client.delete_supervision_order, order)

        text = f"{objects.one_line(group.name)}\n\nThe people of this group don't see the submission any more."
        self.app.push_screen(Question("Stop following", text, "Stop it"), remove)
