"""The groups with a role in a community or a collection."""

from dataclasses import dataclass

from dspace import AsyncDSpaceClient
from dspace import DSpaceEPersonGroup
from dspace import DSpaceObject
from dspace import EndpointGroup

from dspace_tui import objects
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.dialogs import Question
from dspace_tui.manage import ManageScreen
from dspace_tui.manage import attempt
from dspace_tui.people import ROLES
from dspace_tui.people import GroupScreen
from dspace_tui.rows import FormList
from dspace_tui.rows import Row

# The feature that each one needs, its name, and what it is for
KINDS = {
    EndpointGroup.ADMIN: ("canManageAdminGroup", "Administrators", "They change the collection and all its items."),
    EndpointGroup.SUBMITTERS: ("canManageSubmitterGroup", "Submitters", "They may submit items to the collection."),
    EndpointGroup.ITEMREAD: (
        "canManagePolicies",
        "Readers of new items",
        "They see the items that come in from now on. The ones that are there keep their permissions.",
    ),
    EndpointGroup.BITSTREAMREAD: (
        "canManagePolicies",
        "Readers of new files",
        "They open the files that come in from now on. The ones that are there keep their permissions.",
    ),
}
REVIEW = "They decide on the submissions of the collection. A step without a group is left out of the review."
# One of these is enough to have something in the screen
FEATURES = ("canManageAdminGroup", "canManageSubmitterGroup", "canManageWorkflowGroup", "canManagePolicies")


@dataclass(frozen=True)
class Role:
    """What a group may be for."""

    # Where the server has it. For a community there is only one
    endpoint: str
    label: str
    about: str


@dataclass(frozen=True)
class Holder:
    """A role, and who has it."""

    role: Role
    group: DSpaceEPersonGroup | None
    count: int = 0

    @property
    def is_everyone(self) -> bool:
        return self.group is not None and bool(self.group.permanent)


def roles_of(obj: DSpaceObject, may: frozenset[str]) -> list[Role]:
    """The roles that a community or collection has, and that the user may give."""
    if obj.type == "community":
        about = "They change the community, with all the communities, collections and items in it."
        return [Role("", "Administrators", about)] if "canManagePolicies" in may else []
    found = [Role(endpoint, label, about) for endpoint, (feature, label, about) in KINDS.items() if feature in may]
    if "canManageWorkflowGroup" in may:
        # The steps of the review depend on how the server is set up
        for link in (obj.links or {}).get("workflowGroups", []):
            name = link.href.rpartition("/")[2]
            found.append(Role(f"workflowGroups/{name}", ROLES.get(name) or objects.readable(name), REVIEW))
    return found


async def find_holders(client: AsyncDSpaceClient, obj: DSpaceObject, roles: list[Role]) -> list[Holder]:
    async def holder(role: Role) -> Holder:
        if obj.type == "community":
            group = await client.get_community_admin_group(obj)
        else:
            group = await client.get_collection_role(obj, role.endpoint)
        if group is None or group.permanent:
            return Holder(role, group)
        people = await client.get_group_members(group, size=1)
        groups = await client.get_subgroups(group, size=1)
        return Holder(role, group, people.page.totalElements + groups.page.totalElements)

    return none_failed(await together(holder, roles))


class RolesScreen(ManageScreen):
    """Who has each role in a community or a collection."""

    NAME = "Roles"

    def __init__(self, obj: DSpaceObject, tab: str, may: frozenset[str]):
        super().__init__(obj, tab)
        self.roles = roles_of(obj, may)

    async def load(self) -> None:
        found = await self.fill(self.query_one("#form", FormList), find_holders, self.client, self.obj, self.roles)
        if found is not None:
            self.show_rows([self.row(holder) for holder in found], "There is no role here that you may give.")

    def row(self, holder: Holder) -> Row:
        role, group = holder.role, holder.group
        if group is None:
            return Row(
                role.label,
                "Nobody",
                help=f"{role.about}\n\nPress enter to give it to someone.",
                open=lambda: self.ask_create(role, f"{role.about}\n\nIt gets a group, where you add people."),
            )
        if holder.is_everyone:
            name = "Everyone" if group.name == "Anonymous" else objects.one_line(group.name)
            text = f"{role.about}\n\nNow it is {name.lower()}. It gets a group, and only who you add to it."
            return Row(
                role.label,
                name,
                help=f"{role.about}\n\nPress enter to limit it to some people.",
                open=lambda: self.ask_create(role, text),
            )
        count = "Nobody yet" if not holder.count else f"{holder.count:,} in the group"
        return Row(
            role.label,
            count,
            help=f"{role.about}\n\nPress enter to see who has it, and del to take it from all of them.",
            open=lambda: self.open(group),
            delete=lambda: self.ask_remove(role),
        )

    def open(self, group: DSpaceEPersonGroup) -> None:
        self.app.push_screen(GroupScreen(group, self.tab), lambda _: self.action_reload())

    def ask_create(self, role: Role, text: str) -> None:
        def answer(yes: bool | None) -> None:
            if yes:
                self.run_worker(self.create(role), group="change")

        self.app.push_screen(Question(role.label, text, "Create the group"), answer)

    async def create(self, role: Role) -> None:
        client, created = self.client, []

        async def send() -> None:
            if self.obj.type == "community":
                created.append(await client.create_community_admin_group(self.obj))
            else:
                created.append(await client.create_collection_role(self.obj, role.endpoint))

        if await attempt(self, send):
            self.open(created[0])
        else:
            self.action_reload()

    def ask_remove(self, role: Role) -> None:
        def answer(yes: bool | None) -> None:
            if not yes:
                return
            if self.obj.type == "community":
                self.change(self.client.delete_community_admin_group, self.obj)
            else:
                self.change(self.client.delete_group, self.obj, role.endpoint)

        text = f"{role.label} of {objects.title(self.obj)}\n\nEveryone in the group loses the role. The people stay."
        self.app.push_screen(Question("Delete this group", text, "Delete it", loses_something=True), answer)
