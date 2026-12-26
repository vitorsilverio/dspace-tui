"""Who may do what with an object, and until when."""

from collections.abc import Awaitable
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from dspace import AsyncDSpaceClient
from dspace import DSpaceObject
from dspace import DSpaceResourcePolicy
from dspace import MetadataPatch
from dspace import PatchOperation
from dspace import PolicyAction
from textual.app import ComposeResult
from textual.binding import Binding
from textual.content import Content
from textual.widgets import Input
from textual.widgets import Select

from dspace_tui import objects
from dspace_tui.connection import every
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Editor
from dspace_tui.dialogs import Finder
from dspace_tui.dialogs import Question
from dspace_tui.manage import ManageScreen
from dspace_tui.rows import FormList
from dspace_tui.rows import Row

# The names are the ones that people know from the web interface
ACTIONS = {
    "READ": "See it, and open it when it is a file",
    "WRITE": "Change it",
    "ADD": "Add something to it",
    "REMOVE": "Take something out of it",
    "DELETE": "Delete it",
    "ADMIN": "Do everything with it",
    "WITHDRAWN_READ": "See it after it was withdrawn",
    "DEFAULT_ITEM_READ": "See the items that are added to it from now on",
    "DEFAULT_BITSTREAM_READ": "Open the files that are added to it from now on",
}
# Only collections use them
FOR_COLLECTIONS = {"DEFAULT_ITEM_READ", "DEFAULT_BITSTREAM_READ"}
KINDS = {
    "TYPE_INHERITED": "from the collection",
    "TYPE_SUBMISSION": "from the submission",
    "TYPE_WORKFLOW": "from the review",
    "TYPE_CUSTOM": "",
}
# What people add, so that moving an item to another collection keeps it
CUSTOM = "TYPE_CUSTOM"


@dataclass(frozen=True)
class Permission:
    """A policy, and who it is for."""

    policy: DSpaceResourcePolicy
    who: str


@dataclass(frozen=True)
class Resource:
    """The object that some permissions are about."""

    label: str
    obj: DSpaceObject
    permissions: list[Permission]


async def who_has(client: AsyncDSpaceClient, policy: DSpaceResourcePolicy) -> str:
    if group := await client.get_policy_group(policy):
        return objects.one_line(group.name)
    person = await client.get_policy_eperson(policy)
    return (objects.one_line(person.name) or objects.one_line(person.email)) if person else "Nobody"


async def find_permissions(client: AsyncDSpaceClient, obj: DSpaceObject) -> list[Resource]:
    """The permissions of an object, and of the files when it is an item."""
    found: list[tuple[str, DSpaceObject]] = [(f"This {'file' if obj.type == 'bitstream' else obj.type}", obj)]
    if obj.type == "item":
        bundles = await every(client, client.get_item_bundles(obj, size=100))
        contents = await together(lambda one: every(client, client.get_bundle_bitstreams(one, size=100)), bundles)
        for bundle, files in zip(bundles, none_failed(contents), strict=True):
            name = objects.one_line(bundle.name)
            found.append((f"Group of files {name}", bundle))
            for file in files:
                found.append((f"{name} / {objects.one_line(file.name)}", file))

    async def permissions(one: tuple[str, DSpaceObject]) -> list[Permission]:
        policies = await every(client, client.get_resource_policies(one[1], size=100))
        return [Permission(policy, await who_has(client, policy)) for policy in policies]

    answers = none_failed(await together(permissions, found))
    return [Resource(label, one, answer) for (label, one), answer in zip(found, answers, strict=True)]


def read_day(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip()) if text.strip() else None
    except ValueError:
        raise ValueError("Write the days as 2030-01-31, or leave them empty.") from None


class PermissionEditor(Editor):
    """What someone may do, and between which days."""

    def __init__(
        self,
        who: str,
        actions: dict[str, str],
        policy: DSpaceResourcePolicy | None,
        send: Callable[[AsyncDSpaceClient, str, date | None, date | None], Awaitable[object]],
    ):
        super().__init__(who, "Without days, it is for always.")
        self.actions = actions
        self.policy = policy
        self.send = send

    def compose_fields(self) -> ComposeResult:
        policy = self.policy
        options = [(Content(f"{name}  {text}"), name) for name, text in self.actions.items()]
        action = Select(options, allow_blank=False, value=policy.action if policy else "READ", classes="box")
        action.border_title = "May"
        yield action
        for name, label, day in (
            ("start-day", "From this day on", policy and policy.startDate),
            ("end-day", "Until this day", policy and policy.endDate),
        ):
            text = str(day) if day else ""
            widget = Input(text, placeholder="Such as 2030-01-31", id=name, classes="box", select_on_focus=False)
            widget.border_title = label
            yield widget

    def on_mount(self) -> None:
        self.start = self.written

    @property
    def written(self) -> tuple[str, str, str]:
        days = [self.query_one(f"#{name}", Input).value for name in ("start-day", "end-day")]
        return (self.query_one(Select).value, *days)

    @property
    def changed(self) -> bool:
        return self.written != self.start

    async def save(self) -> None:
        action, start, end = self.written
        first, last = read_day(start), read_day(end)
        if first and last and last < first:
            raise ValueError("It would end before it starts.")
        await self.app.change(self.send, self.app.client, action, first, last)


class PermissionsScreen(ManageScreen):
    """The permissions of an object. The ones of an item include the ones of its files."""

    BINDINGS = [Binding("a", "add", "Add")]
    NAME = "Permissions"

    def __init__(self, obj: DSpaceObject, tab: str):
        super().__init__(obj, tab)
        self.resources: list[Resource] = []
        # What each line is about
        self.places: list[Resource] = []

    async def load(self) -> None:
        found = await self.fill(self.query_one("#form", FormList), find_permissions, self.client, self.obj)
        if found is not None:
            self.resources = found
            self.show()

    def show(self) -> None:
        rows, self.places = [], []
        for resource in self.resources:
            rows.append(Row(resource.label, is_heading=True))
            rows += [self.row(resource, permission) for permission in resource.permissions]
            rows += [] if resource.permissions else [Row("Nobody", "Only administrators")]
            self.places += [resource] * (len(rows) - len(self.places))
        self.show_rows(rows)

    def row(self, resource: Resource, permission: Permission) -> Row:
        policy = permission.policy
        action = objects.one_line(policy.action)
        kind = KINDS.get(policy.policyType or "", objects.readable(policy.policyType or ""))
        days = [
            f"from {policy.startDate}" if policy.startDate else "",
            f"until {policy.endDate}" if policy.endDate else "",
        ]
        about = [f"{permission.who} may:", ACTIONS.get(action, action)]
        about += [objects.clean(text) for text in (policy.name, policy.description) if text]
        return Row(
            permission.who,
            " · ".join(part for part in (action, *days, kind) if part),
            help="\n\n".join(about),
            open=lambda: self.edit(resource, permission),
            delete=lambda: self.ask_remove(resource, permission),
        )

    def actions_for(self, resource: Resource, current: str | None = None) -> dict[str, str]:
        found = {name: ACTIONS[name] for name in PolicyAction if name in ACTIONS}
        if resource.obj.type != "collection":
            found = {name: text for name, text in found.items() if name not in FOR_COLLECTIONS or name == current}
        return found if current is None or current in found else {**found, current: ""}

    def edit(self, resource: Resource, permission: Permission) -> None:
        policy = permission.policy

        async def send(client: AsyncDSpaceClient, action: str, first: date | None, last: date | None) -> None:
            patches = []
            wanted = {"action": action, "startDate": first, "endDate": last}
            for name, new in wanted.items():
                old = getattr(policy, name)
                if new == old:
                    continue
                if new is None:
                    patches.append(MetadataPatch(op=PatchOperation.REMOVE, path=f"/{name}"))
                else:
                    operation = PatchOperation.REPLACE if old else PatchOperation.ADD
                    patches.append(MetadataPatch(op=operation, path=f"/{name}", value=str(new)))
            if patches:
                await client.update_resource_policy(policy, patches)

        actions = self.actions_for(resource, policy.action)
        self.app.push_screen(PermissionEditor(permission.who, actions, policy, send), self.reload_after)

    def ask_remove(self, resource: Resource, permission: Permission) -> None:
        def remove(sure: bool | None) -> None:
            if sure:
                self.change(self.client.delete_resource_policy, permission.policy)

        text = f"{resource.label}\n\n{permission.who}: {permission.policy.action}"
        self.app.push_screen(Question("Remove this permission", text, "Remove it", loses_something=True), remove)

    def action_add(self) -> None:
        place = self.query_one("#form", FormList).highlighted
        if place is None or place >= len(self.places):
            return
        resource = self.places[place]

        def find(kind: str | None) -> None:
            if kind == "group":
                self.app.push_screen(Finder("Which group", "Type its name", self.find_groups, name_of), chosen)
            elif kind:
                self.app.push_screen(Finder("Who", "Type a name or an email", self.find_people, name_of), chosen)

        def chosen(who: DSpaceObject | None) -> None:
            if who:
                self.give(resource, who)

        choices = {"group": "A group of people, or everyone", "person": "One person"}
        self.app.push_screen(Choice(f"New permission: {resource.label}", choices), find)

    async def find_groups(self, text: str) -> list[DSpaceObject]:
        # Without a text it finds all. The administrators of a collection can search the groups, but not list them
        return (await self.client.find_eperson_groups(text, size=50)).objects

    async def find_people(self, text: str) -> list[DSpaceObject]:
        return (await self.client.find_epeople(text, size=50)).objects

    def give(self, resource: Resource, who: DSpaceObject) -> None:
        async def send(client: AsyncDSpaceClient, action: str, first: date | None, last: date | None) -> None:
            await client.create_resource_policy(
                resource.obj,
                PolicyAction(action),
                **{"group" if who.type == "group" else "eperson": who},
                policy_type=CUSTOM,
                start_date=first,
                end_date=last,
            )

        name = objects.one_line(who.name)
        self.app.push_screen(PermissionEditor(name, self.actions_for(resource), None, send), self.reload_after)


def name_of(who: DSpaceObject) -> Content:
    email = objects.one_line(getattr(who, "email", None))
    return Content.assemble(objects.one_line(who.name), (f"  {email}" if email else "", "$foreground 60%"))
