"""One user or one group, with who belongs to what."""

import asyncio
import re
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Iterable
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceEPerson
from dspace import DSpaceEPersonGroup
from dspace import DSpaceObject
from dspace import Metadata
from dspace import MetadataPatch
from dspace import PatchOperation
from textual.app import App
from textual.binding import Binding
from textual.content import Content

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.connection import together
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Finder
from dspace_tui.dialogs import Form
from dspace_tui.dialogs import Question
from dspace_tui.manage import ManageList
from dspace_tui.manage import ManageScreen
from dspace_tui.manage import attempt
from dspace_tui.manage import values_in
from dspace_tui.rows import FormList
from dspace_tui.rows import Row

# A group can have thousands of people, and nobody reads so many
MOST = 500
# The names of the web interface for the roles of a group
ROLES = {
    "ADMIN": "Administrators",
    "SUBMIT": "Submitters",
    "ITEM_DEFAULT_READ": "Readers of new items",
    "BITSTREAM_DEFAULT_READ": "Readers of new files",
    "reviewer": "Reviewers",
    "editor": "Editors",
    "finaleditor": "Final editors",
    "reviewmanagers": "Review managers",
    "scorereviewers": "Reviewers with scores",
}


def who(found: DSpaceObject) -> Content:
    """A user or a group, for a list to choose from."""
    email = objects.one_line(getattr(found, "email", None))
    return Content.assemble(objects.one_line(found.name), (f"  {email}" if email else "", "$foreground 60%"))


def role_of(group: DSpaceObject) -> str:
    """What the group may do in a community or a collection, from the name that DSpace gives to these groups."""
    found = re.fullmatch(r"(?:COMMUNITY|COLLECTION)_[0-9a-f-]{36}_(.+)", group.name or "")
    if not found:
        return ""
    role = found[1].removeprefix("WORKFLOW_ROLE_")
    return ROLES.get(role) or objects.readable(role)


def name_in(group: DSpaceObject, place: DSpaceObject | None) -> str:
    """A name that says where the group has its role."""
    role = role_of(group)
    return f"{role} of {objects.title(place)}" if role and place else objects.one_line(group.name)


async def with_names(
    client: AsyncDSpaceClient, groups: Iterable[DSpaceEPersonGroup]
) -> list[tuple[DSpaceEPersonGroup, str]]:
    """The groups with names for people."""
    groups = list(groups)

    async def place(group: DSpaceEPersonGroup) -> DSpaceObject | None:
        # Only the ones with a role need another request
        return await client.get_group_object(group) if role_of(group) else None

    places = await together(place, groups)
    return [
        (group, name_in(group, None if isinstance(place, Exception) else place))
        for group, place in zip(groups, places, strict=True)
    ]


async def find_people(
    client: AsyncDSpaceClient, text: str, page: int = 0, size: int = 50, not_in: DSpaceObject | None = None
) -> tuple[list[DSpaceEPerson], int]:
    """A page of the people with a text in their name or email, and how many there are."""
    found = await client.find_epeople(text, not_in_group=not_in, page=page, size=size)
    words = text.lower().split()
    if found.page.totalElements or len(words) < 2:
        return found.objects, found.page.totalElements
    # The server looks for the text in the first name or in the last name, so it finds nobody by a whole name
    alike = await every(client, client.find_epeople(max(words, key=len), not_in_group=not_in, size=100))
    people = [one for one in alike if all(word in f"{one.name} {one.email}".lower() for word in words)]
    return people[page * size : (page + 1) * size], len(people)


async def find_groups(
    client: AsyncDSpaceClient, text: str, not_in: DSpaceObject | None = None
) -> list[DSpaceEPersonGroup]:
    """The groups to choose from, already with the names for people."""
    # Without a text it finds all. The administrators of a collection can search the groups, but not list them
    found = (await client.find_eperson_groups(text, not_in_group=not_in, size=50)).objects
    return [group.model_copy(update={"name": name}) for group, name in await with_names(client, found)]


def person_boxes(person: DSpaceEPerson | None = None) -> dict[str, Box]:
    first, last = (objects.first(person, f"eperson.{name}") if person else "" for name in ("firstname", "lastname"))
    return {
        "first": Box("First name", first, required=True),
        "last": Box("Last name", last, required=True),
        "email": Box("Email, which is also the login", objects.one_line(person.email) if person else "", required=True),
        "login": Box("Can log in", person.canLogIn if person else True),
        "certificate": Box("Has to use a certificate", person.requireCertificate if person else False),
    }


def set_text(obj: DSpaceObject, field: str, text: str) -> list[MetadataPatch]:
    """What to tell the server so that a field has this text. The values in other languages stay."""
    old = values_in(obj, field)
    if len(old) > 1:
        value = Metadata(value=text, language=old[0].language)
        change = {"op": PatchOperation.REPLACE, "value": value} if text else {"op": PatchOperation.REMOVE}
        return [MetadataPatch(path=f"/metadata/{field}/0", **change)]
    if not text:
        return [MetadataPatch(op=PatchOperation.REMOVE, path=f"/metadata/{field}")] if values_in(obj, field) else []
    return [MetadataPatch(op=PatchOperation.ADD, path=f"/metadata/{field}", value=[Metadata(value=text)])]


async def save_person(client: AsyncDSpaceClient, person: DSpaceEPerson, new: dict[str, Any]) -> DSpaceEPerson:
    """Send only what changed, because each part is another request."""
    old = {name: box.value for name, box in person_boxes(person).items()}
    changed = {name: value for name, value in new.items() if value != old[name]}
    fields = {"first": "eperson.firstname", "last": "eperson.lastname"}
    patches = []
    for name in fields.keys() & changed.keys():
        patches += set_text(person, fields[name], new[name])
    if patches:
        await client.update_eperson_metadata(person, patches)
    if "email" in changed:
        await client.set_eperson_email(person, new["email"])
    if "login" in changed:
        await client.set_eperson_can_log_in(person, new["login"])
    if "certificate" in changed:
        await client.set_eperson_require_certificate(person, new["certificate"])
    return await client.get_eperson(person)


def group_boxes(group: DSpaceEPersonGroup | None = None) -> dict[str, Box]:
    return {
        "name": Box("Name", objects.one_line(group.name) if group else "", required=True),
        "description": Box("Description", objects.first(group, "dc.description") if group else ""),
    }


async def save_group(client: AsyncDSpaceClient, group: DSpaceEPersonGroup, new: dict[str, str]) -> DSpaceEPersonGroup:
    if new["description"] != objects.first(group, "dc.description"):
        await client.update_eperson_group_metadata(group, set_text(group, "dc.description", new["description"]))
    if new["name"] != objects.one_line(group.name):
        await client.rename_eperson_group(group, new["name"])
    return await client.get_group(group)


class MemberList(ManageList):
    """The names of groups with a role are long."""

    LABEL = 44
    SHARE = 0.55


def act_as(app: App, person: DSpaceObject) -> None:
    """Ask before using everything as someone else."""
    name = objects.one_line(person.name)

    async def start() -> None:
        try:
            await app.act_as(person)
        except ServerProblem as problem:
            app.notify(str(problem), title="Not done", severity="error", markup=False)

    def answer(yes: bool | None) -> None:
        if yes:
            app.run_worker(start(), group="acting", exclusive=True)

    text = (
        f"You see and do everything as {name}, until you press ctrl+b. It is not a rehearsal: what you submit, review, "
        "change or delete is saved in the repository as done by them."
    )
    app.push_screen(Question(f"Act as {name}", text, "Act as them"), answer)


def choose_person(app: App) -> None:
    """Act as someone, when it doesn't start in the page of the person."""

    async def find(text: str) -> list[DSpaceObject]:
        people, _ = await find_people(app.client, text)
        return [one for one in people if one.uuid != app.session.user]

    def chosen(person: DSpaceObject | None) -> None:
        if person:
            act_as(app, person)

    app.push_screen(Finder("Act as", "Type a name or an email", find, who), chosen)


class PersonScreen(ManageScreen):
    """A user, and the groups that they are in."""

    BINDINGS = [
        Binding("a", "add", "Add to a group"),
        Binding("p", "password", "New password"),
        Binding("o", "act_as", "Act as them"),
    ]
    NAME = "Person"
    LIST = MemberList

    def __init__(self, person: DSpaceEPerson, tab: str):
        super().__init__(person, tab)
        self.groups: list[tuple[DSpaceEPersonGroup, str]] = []

    async def load(self) -> None:
        client = self.client

        async def find() -> tuple[DSpaceEPerson, list[tuple[DSpaceEPersonGroup, str]]]:
            person, groups = await asyncio.gather(
                client.get_eperson(self.obj), every(client, client.get_eperson_memberships(self.obj, size=100))
            )
            return person, await with_names(client, groups)

        if found := await self.fill(self.query_one("#form", FormList), find):
            self.obj, self.groups = found
            self.show()

    def show(self) -> None:
        person = self.obj
        boxes = person_boxes(person)
        rows = [Row("This person", is_heading=True)]
        for name in ("first", "last", "email"):
            label = "Email" if name == "email" else boxes[name].label
            rows.append(Row(label, boxes[name].value, help="Press enter to change it.", open=self.edit))
        rows.append(Row("Can log in", "Yes" if person.canLogIn else "No", open=self.edit))
        if person.requireCertificate:
            rows.append(Row("Certificate", "Needs one to log in", open=self.edit))
        if person.netid:
            rows.append(Row("NetID", objects.one_line(person.netid), help="From the login of another system."))
        rows.append(Row("Last active", str(person.lastActive.date()) if person.lastActive else "Never"))
        rows.append(Row("Groups", is_heading=True))
        rows += [
            Row(
                name,
                objects.first(group, "dc.description") or " ",
                help=f"{name}\n\nPress enter to open the group, and del to take the person out of it.",
                open=lambda group=group: self.app.push_screen(GroupScreen(group, self.tab), self.reload_later),
                delete=lambda group=group, name=name: self.leave(group, name),
            )
            for group, name in self.groups
        ]
        self.show_rows(rows)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "act_as":
            session = self.app.session
            return "loginOnBehalfOf" in session.may and session.user != self.obj.uuid if session else False
        return super().check_action(action, parameters)

    def action_act_as(self) -> None:
        act_as(self.app, self.obj)

    def reload_later(self, _: Any) -> None:
        self.action_reload()

    def edit(self) -> None:
        form = Form("Edit this person", person_boxes(self.obj), lambda new: save_person(self.client, self.obj, new))
        self.app.push_screen(form, self.reload_after)

    def leave(self, group: DSpaceEPersonGroup, name: str) -> None:
        def answer(yes: bool | None) -> None:
            if yes:
                self.change(self.client.remove_group_member, group, self.obj)

        text = f"{objects.one_line(self.obj.name)} loses what the group {name} may do."
        self.app.push_screen(Question("Take out of the group", text, "Take out", loses_something=True), answer)

    def action_add(self) -> None:
        async def find(text: str) -> list[DSpaceObject]:
            already = {group.uuid for group, _ in self.groups}
            # Everyone is in Anonymous
            return [
                group
                for group in await find_groups(self.client, text)
                if group.uuid not in already and group.name != "Anonymous"
            ]

        def chosen(group: DSpaceObject | None) -> None:
            if group:
                self.change(self.client.add_group_member, group, self.obj)

        self.app.push_screen(Finder("Add to a group", "Type its name", find, who), chosen)

    def action_password(self) -> None:
        email = objects.one_line(self.obj.email)

        async def send() -> None:
            await attempt(self, self.client.request_password_reset, email, done=f"The email is on its way to {email}")

        def answer(yes: bool | None) -> None:
            if yes:
                self.run_worker(send(), group="change")

        text = f"The repository sends an email to {email}, with a link to choose a new password."
        self.app.push_screen(Question("New password", text, "Send it"), answer)


class GroupScreen(ManageScreen):
    """A group, with the people and the other groups in it."""

    BINDINGS = [Binding("a", "add", "Add")]
    NAME = "Group"
    LIST = MemberList

    def __init__(self, group: DSpaceEPersonGroup, tab: str):
        super().__init__(group, tab)
        self.people: list[DSpaceEPerson] = []
        self.groups: list[tuple[DSpaceEPersonGroup, str]] = []
        # Where the group has a role
        self.place: DSpaceObject | None = None
        self.total = 0

    async def load(self) -> None:
        client = self.client

        async def members() -> tuple[list[DSpaceEPerson], int]:
            first = await client.get_group_members(self.obj, size=100)
            people = []
            async for person in client.iterate(first):
                people.append(person)
                if len(people) == MOST:
                    break
            return people, first.page.totalElements

        async def find() -> tuple[Any, ...]:
            group, (people, total), groups, place = await asyncio.gather(
                client.get_group(self.obj),
                members(),
                every(client, client.get_subgroups(self.obj, size=100)),
                client.get_group_object(self.obj),
            )
            return group, people, total, await with_names(client, groups), place

        if found := await self.fill(self.query_one("#form", FormList), find):
            self.obj, self.people, self.total, self.groups, self.place = found
            self.show()

    def show_title(self) -> None:
        super().show_title()
        if self.place:
            self.query_one("#form").border_title = Content(f"Group: {name_in(self.obj, self.place)}")

    @property
    def can_rename(self) -> bool:
        """The server keeps the names of its own groups, and of the ones with a role."""
        return not self.obj.permanent and self.place is None

    def show(self) -> None:
        group = self.obj
        edit = self.edit if self.can_rename else None
        rows = [
            Row("This group", is_heading=True),
            Row("Name", objects.one_line(group.name), open=edit),
            Row("Description", objects.first(group, "dc.description"), open=edit),
        ]
        if self.place:
            rows.append(Row("Role", name_in(group, self.place)))
        rows.append(Row("Groups in it", is_heading=True))
        rows += [
            self.member(one, name, " ", "Everyone in it is in this group too.", self.client.remove_subgroup)
            for one, name in self.groups
        ]
        rows += [] if self.groups else [Row("None")]
        count = f"the first {MOST} of {self.total:,}" if self.total > MOST else f"{self.total:,}"
        rows.append(Row(f"People ({count})", is_heading=True))
        rows += [
            self.member(
                one, objects.one_line(one.name), objects.one_line(one.email), "", self.client.remove_group_member
            )
            for one in self.people
        ]
        self.show_rows(rows)

    def member(
        self, one: DSpaceObject, name: str, value: str, about: str, remove: Callable[..., Awaitable[Any]]
    ) -> Row:
        screen = PersonScreen if one.type == "eperson" else GroupScreen
        return Row(
            name,
            value,
            help=f"{name}\n\n{about}\n\nPress enter to open, and del to take out.".strip(),
            open=lambda: self.app.push_screen(screen(one, self.tab), lambda _: self.action_reload()),
            delete=lambda: self.take_out(one, remove),
        )

    def edit(self) -> None:
        form = Form("Edit this group", group_boxes(self.obj), lambda new: save_group(self.client, self.obj, new))
        self.app.push_screen(form, self.reload_after)

    def take_out(self, one: DSpaceObject, remove: Callable[..., Awaitable[Any]]) -> None:
        def answer(yes: bool | None) -> None:
            if yes:
                self.change(remove, self.obj, one)

        text = f"{objects.one_line(one.name)} loses what the group {objects.one_line(self.obj.name)} may do."
        self.app.push_screen(Question("Take out of the group", text, "Take out", loses_something=True), answer)

    def action_add(self) -> None:
        client = self.client

        async def find_person(text: str) -> list[DSpaceObject]:
            return (await find_people(client, text, not_in=self.obj))[0]

        async def find_others(text: str) -> list[DSpaceObject]:
            return [group for group in await find_groups(client, text, self.obj) if group.uuid != self.obj.uuid]

        def choose(kind: str | None) -> None:
            if kind == "person":
                finder = Finder("Who", "Type a name or an email", find_person, who)
                self.app.push_screen(finder, lambda one: self.put_in(client.add_group_member, one))
            elif kind:
                finder = Finder("Which group", "Type its name", find_others, who)
                self.app.push_screen(finder, lambda one: self.put_in(client.add_subgroup, one))

        choices = {"person": "A person", "group": "Another group, with everyone in it"}
        self.app.push_screen(Choice("Add to this group", choices), choose)

    def put_in(self, add: Callable[..., Awaitable[Any]], one: DSpaceObject | None) -> None:
        if one:
            self.change(add, self.obj, one)
