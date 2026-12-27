"""The versions of an item. Each one is an item, with an address of its own."""

from dataclasses import dataclass
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceObject
from dspace.dspace_objects import Version
from dspace.dspace_objects import VersionHistory
from textual.binding import Binding

from dspace_tui import objects
from dspace_tui.connection import every
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Form
from dspace_tui.dialogs import Question
from dspace_tui.manage import ManageList
from dspace_tui.manage import ManageScreen
from dspace_tui.manage import allowed
from dspace_tui.manage import attempt
from dspace_tui.rows import FormList
from dspace_tui.rows import Row

# What the server lets someone do with the item of a version
FEATURES = ("canManageVersions", "canDelete")


@dataclass(frozen=True)
class One:
    """A version, with its item. The person may not see the item, and then there is only the version."""

    version: Version
    item: DSpaceObject | None = None
    may: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Versions:
    """All the versions of an item, the newest first."""

    history: VersionHistory | None = None
    all: tuple[One, ...] = ()

    @property
    def newest(self) -> One | None:
        """The one that the searches find."""
        return next((one for one in self.all if one.item and one.item.inArchive), None)

    @property
    def waiting(self) -> One | None:
        """The one that is not in the repository yet. DSpace also takes the old ones out of the archive."""
        last = next(iter(self.all), None)
        return last if last and last.item and not last.item.inArchive and not last.item.withdrawn else None

    def of(self, item: DSpaceObject) -> One | None:
        return next((one for one in self.all if one.item and one.item.uuid == item.uuid), None)

    def told(self, item: DSpaceObject) -> str:
        """Which one an item is, in a few words."""
        this, newest = self.of(item), self.newest
        if not this:
            return ""
        text = str(this.version.version)
        if newest and newest.version.version > this.version.version:
            return f"{text}. There is a newer one, {newest.version.version}"
        return f"{text}, the newest" if newest is this else text


async def find_versions(client: AsyncDSpaceClient, item: DSpaceObject) -> Versions:
    if (version := await client.get_item_version(item)) is None:
        return Versions()
    history = await client.get_version_history(version)
    found = await every(client, client.get_versions(history, size=100))
    items = await together(client.get_version_item, found)
    return Versions(
        history,
        tuple(
            One(version, None if isinstance(item, Exception) else item)
            for version, item in zip(found, items, strict=True)
        ),
    )


class VersionList(ManageList):
    """One line for each version."""

    BINDINGS = [Binding("enter", "select", "Open")]
    LABEL = 12


class VersionsScreen(ManageScreen):
    """The versions of an item, to open one, start a new one, or say what is different in each."""

    BINDINGS = [Binding("a", "add", "New version")]
    NAME = "Versions"
    LIST = VersionList

    def __init__(self, *args: Any):
        super().__init__(*args)
        self.versions = Versions()
        self.may_add = False
        # Whether the item that was open is not there any more
        self.gone = False

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "add":
            return self.may_add
        return super().check_action(action, parameters)

    async def load(self) -> None:
        found = await self.fill(self.query_one("#form", FormList), self.find)
        if found is not None:
            self.versions, self.may_add = found
            self.show()

    async def find(self) -> tuple[Versions, bool]:
        client = self.client
        versions = await find_versions(client, self.obj)
        user = self.app.session.user if self.app.session else None
        if user is None:
            return versions, False

        async def rights(one: One) -> One:
            may = await allowed(client, user, one.item, *FEATURES) if one.item else frozenset()
            return One(one.version, one.item, may)

        may_add = "canCreateVersion" in await allowed(client, user, self.obj, "canCreateVersion")
        # The server refuses another one until this one is in the repository
        is_busy = versions.history is not None and versions.history.draftVersion
        everything = tuple(none_failed(await together(rights, versions.all)))
        return Versions(versions.history, everything), may_add and not is_busy

    def show(self) -> None:
        empty = "This item has only one version."
        if self.may_add:
            empty += " Press a to start a new one. This one stays as it is, with its address."
        self.show_rows([self.row(one) for one in self.versions.all], empty)

    def row(self, one: One) -> Row:
        version = one.version
        is_waiting = one is self.versions.waiting
        is_this = one.item is not None and one.item.uuid == self.obj.uuid
        state = ""
        if is_waiting:
            state = "not in the repository yet"
        elif one is self.versions.newest:
            state = "the newest"
        day = str(version.created.date()) if version.created else ""
        summary = objects.one_line(version.summary)
        who = objects.one_line(version.submitterName)
        about = [
            f"Version {version.version}",
            objects.clean(version.summary or ""),
            f"{day}\n{who}".strip(),
            "This is the one that you came from." if is_this else "",
            "You can't see it." if one.item is None else "",
        ]
        if is_waiting:
            about.append(
                "Readers go on finding the version before it until this one is sent and accepted. "
                "To give it up, delete it in My DSpace."
            )
        elif one is self.versions.newest:
            about.append("It is the one that the searches find. The others only open by their addresses, or from here.")
        return Row(
            f"Version {version.version}",
            " · ".join(text for text in (day, state, summary) if text),
            help="\n\n".join(text for text in about if text),
            open=(lambda: self.choose(one)) if one.item else None,
            delete=(lambda: self.ask_delete(one)) if "canDelete" in one.may and not is_waiting else None,
        )

    def choose(self, one: One) -> None:
        is_waiting = one is self.versions.waiting
        choices = {"open": "Go on with it…" if is_waiting else "Open it"}
        if "canManageVersions" in one.may:
            choices["summary"] = "Say what is different in it…"
        if "canDelete" in one.may and not is_waiting:
            choices["delete"] = "Delete it…"

        def do(chosen: str | None) -> None:
            match chosen:
                case "open" if is_waiting:
                    self.start(self.go_on(), "draft")
                case "open" if one.item.uuid == self.obj.uuid:
                    self.dismiss()
                case "open":
                    self.app.open_item(one.item)
                case "summary":
                    self.describe(one.version)
                case "delete":
                    self.ask_delete(one)

        if len(choices) == 1:
            do("open")
        else:
            self.app.push_screen(Choice(f"Version {one.version.version}", choices), do)

    async def go_on(self) -> None:
        """Open the submission of the new version."""
        found: list[Any] = []

        async def find() -> None:
            found.append(await self.client.get_draft_version(self.versions.history))

        if not await attempt(self, find):
            return
        if found[0] is None:
            self.notify("It is not waiting any more.", severity="warning")
            self.action_reload()
            return
        self.app.open_submission(found[0], lambda _: self.action_reload())

    def describe(self, version: Version) -> None:
        box = Box("What is different in it", objects.one_line(version.summary), hint="Such as: corrected the tables")

        async def send(new: dict[str, str]) -> Version:
            return await self.client.set_version_summary(version, new["summary"] or None)

        self.app.push_screen(Form(f"Version {version.version}", {"summary": box}, send), self.reload_after)

    def action_add(self) -> None:
        box = Box("What will be different in it", hint="Such as: corrected the tables")
        this = self.versions.of(self.obj)
        source = f"version {this.version.version}" if this else "this item"
        hint = (
            f"It starts as a copy of {source}, which you change and send like any submission. "
            "Until then, nothing changes for the readers."
        )

        async def send(new: dict[str, str]) -> Any:
            version = await self.client.create_version(self.obj, new["summary"] or None)
            history = await self.client.get_version_history(version)
            return await self.client.get_draft_version(history)

        def started(done: bool | None) -> None:
            if done and form.saved:
                self.app.open_submission(form.saved, lambda _: self.action_reload())
            elif done:
                self.action_reload()

        form = Form("New version", {"summary": box}, send, hint)
        self.app.push_screen(form, started)

    def ask_delete(self, one: One) -> None:
        text = (
            f"Version {one.version.version} of {objects.title(self.obj)}\n\n"
            "Its item is deleted with its files, and nobody can bring it back. The other versions stay."
        )

        def answer(sure: bool | None) -> None:
            if sure:
                self.run_worker(self.delete(one), group="change")

        self.app.push_screen(Question("Delete this version", text, "Delete it", loses_something=True), answer)

    async def delete(self, one: One) -> None:
        done = await attempt(self, self.client.delete_item, one.item, done=f"Version {one.version.version} was deleted")
        if done and one.item.uuid == self.obj.uuid:
            self.gone = True
            self.dismiss()
        else:
            self.action_reload()
