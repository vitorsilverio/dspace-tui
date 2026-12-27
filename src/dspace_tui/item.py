"""An item with its files."""

import asyncio
import re
from collections.abc import Callable
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import Any

from dspace import DSpaceApiError
from dspace import DSpaceBitstream
from dspace import DSpaceObject
from dspace import EditItemMode
from dspace import Identifier
from dspace.content import CollectionAction
from platformdirs import user_downloads_path
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.content import Content
from textual.widgets import Footer
from textual.widgets import OptionList
from textual.widgets import Static

from dspace_tui import batch
from dspace_tui import images
from dspace_tui import notify
from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.connection import together
from dspace_tui.copies import CopyForm
from dspace_tui.copies import closed_files
from dspace_tui.copies import has_closed_files
from dspace_tui.details import Details
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Finder
from dspace_tui.dialogs import Form
from dspace_tui.dialogs import Question
from dspace_tui.entities import Group
from dspace_tui.entities import RelatedList
from dspace_tui.entities import find_related
from dspace_tui.files import FilesScreen
from dspace_tui.images import Picture
from dspace_tui.manage import allowed
from dspace_tui.manage import attempt
from dspace_tui.mapping import MappedInScreen
from dspace_tui.metadata import MetadataScreen
from dspace_tui.motion import meter
from dspace_tui.policies import PermissionsScreen
from dspace_tui.quality import ASKS
from dspace_tui.quality import EventsScreen
from dspace_tui.quality import ask_for
from dspace_tui.relating import RelationsScreen
from dspace_tui.relating import ways_in_use
from dspace_tui.search import RelatedScreen
from dspace_tui.session import Session
from dspace_tui.settings import Bookmark
from dspace_tui.statistics import StatisticsScreen
from dspace_tui.submission import SubmissionScreen
from dspace_tui.versions import Versions
from dspace_tui.versions import VersionsScreen
from dspace_tui.versions import find_versions
from dspace_tui.widgets import QUIET
from dspace_tui.widgets import ServerList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

# Not a feature of the server. It says which forms there are for the person
FORMS = "forms"
# What someone may do with an item, by the feature of the server that allows it
MANAGE = {
    "canEditMetadata": "Edit the metadata…",
    FORMS: "Edit it with the form…",
    "canManageBitstreamBundles": "Files…",
    "canManagePolicies": "Permissions…",
    "canManageRelationships": "Related items…",
    "canCreateVersion": "Versions…",
    "canManageMappings": "Other collections where it appears…",
    "quality": "What waits for a decision about it…",
    "canMakePrivate": "Hide it from the searches",
    "canMakeDiscoverable": "Show it in the searches",
    "canMove": "Move it to another collection…",
    "canRegisterDOI": "Give it a DOI",
    **{name: label for name, (label, _) in ASKS.items()},
    "withdrawItem": "Withdraw it…",
    "reinstateItem": "Put it back in the repository",
    "canDelete": "Delete it…",
}


ASK = "\nEnter asks for a copy"


class FileList(ServerList):
    """The files of an item."""

    BINDINGS = [Binding("enter,d", "select", "Download")]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.files: list[DSpaceBitstream] = []
        # The ones that the person can only ask for
        self.closed: frozenset[str] = frozenset()

    def show(self, files: list[DSpaceBitstream], closed: frozenset[str] = frozenset()) -> None:
        self.files, self.closed = files, closed
        if not files:
            self.say("This item has no files, or you can't see them.")
            return
        self.sentence = None
        self.draw()
        self.highlighted = 0

    def draw(self) -> None:
        self.set_options(
            Content.assemble(
                (objects.one_line(file.name) or "Without a name", "bold"),
                (f"\n{objects.file_size(file.sizeBytes)}", "$foreground 60%"),
                (f"  {objects.first(file, 'dc.description')}", "$foreground 60%"),
                (
                    ASK if file.uuid in self.closed else "",
                    "$text-warning",
                ),
            )
            for file in self.files
        )


class ItemScreen(ServerScreen):
    """An item with its files."""

    AUTO_FOCUS = "#files"
    BINDINGS = [
        Binding("escape", "dismiss", "Back"),
        Binding("m", "metadata", "Metadata"),
        Binding("e", "manage", "Manage"),
        Binding("v", "versions", "Versions"),
        Binding("t", "statistics", "Statistics"),
        Binding("o", "browser", "Browser"),
        Binding("y", "copy", "Copy link"),
        Binding("asterisk", "app.bookmark", "Bookmark", key_display="*"),
        *QUIET,
    ]

    def __init__(self, item: DSpaceObject, tab: str):
        super().__init__()
        self.item = item
        self.tab = tab
        self.everything = False
        self.may: frozenset[str] = frozenset()
        self.dois: list[Identifier] = []
        # The items that its metadata leads to
        self.linked: frozenset[str] = frozenset()
        self.versions = Versions()
        # The ways to edit it with the form of a submission, which came with DSpace 10
        self.modes: list[EditItemMode] = []
        # Whether the lists that have it are old now
        self.changed = False

    def compose(self) -> ComposeResult:
        yield TopBar(self.tab)
        with Horizontal():
            with Vertical(id="main"):
                yield Details(id="item", classes="box")
                yield RelatedList(id="related", classes="box")
            with Vertical(classes="side"):
                yield Picture(id="thumbnail")
                yield FileList(id="files", classes="box")
                yield Static(id="place", classes="box", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#files").border_title = "Files"
        self.query_one("#related").border_title = "Related items"
        self.query_one("#place").border_title = "About"
        self.show_item()
        self.start(self.load_files(), "files")
        self.start(self.load_place(), "place")
        self.start(self.load_related(), "related")
        self.start(self.load_thumbnail(), "thumbnail")
        self.start(self.load_permissions(), "permissions")
        self.set_interval(0.2, self.show_progress)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "manage":
            return bool(self.may)
        if action == "versions":
            return bool(self.versions.all)
        # An item gets its page when it enters the repository
        return bool(self.item.handle) if action in ("browser", "copy") else True

    def bookmark(self) -> Bookmark | None:
        return Bookmark(objects.title(self.item), "item", {"id": self.item.uuid})

    def show_item(self) -> None:
        details = self.query_one("#item", Details)
        details.border_title = "All metadata" if self.everything else "Item"
        details.show(self.item, self.everything, self.linked)

    def action_reload(self) -> None:
        self.start(self.load_item(), "item")
        self.start(self.load_files(), "files")
        self.start(self.load_place(), "place")
        self.start(self.load_thumbnail(), "thumbnail")
        self.start(self.load_permissions(), "permissions")

    async def load_permissions(self) -> None:
        self.may = frozenset()
        if session := self.app.session:
            # Without the answer there is nothing to manage, and the rest of the screen says what is wrong
            with suppress(ServerProblem):
                self.may = await self.app.ask(self.find_permissions, session)
        self.refresh_bindings()

    async def find_permissions(self, session: Session) -> frozenset[str]:
        client = self.client
        features = [name for name in MANAGE if name not in ("quality", FORMS) and name not in ASKS]
        may = await allowed(client, session.user, self.item, *features, "administratorOf")
        with suppress(DSpaceApiError):
            self.modes = (await client.get_edit_modes(self.item, size=100)).objects
            may |= {FORMS} if self.modes else set()
        if "canSeeQA" in session.may:
            sources, asks = await together(
                lambda ask: ask(self.item), (client.get_quality_sources, client.get_correction_types)
            )
            if not isinstance(sources, Exception) and any(one.totalEvents for one in sources.objects):
                may |= {"quality"}
            if not isinstance(asks, Exception) and not {"withdrawItem", "reinstateItem"} & may:
                may |= {one.id for one in asks.objects} & ASKS.keys()
        return may

    async def load_thumbnail(self) -> None:
        # Most items have none, so nothing says that it is loading or that it failed
        with suppress(ServerProblem):
            widget = self.query_one("#thumbnail", Picture)
            if images.available():
                widget.show(await self.app.ask(self.find_thumbnail))
            elif self.app.item_without_picture in ("", self.item.uuid) and (text := images.how_to_install()):
                # Once is enough for who doesn't want them
                if await self.app.ask(self.client.get_item_thumbnail, self.item):
                    self.app.item_without_picture = self.item.uuid
                    widget.say(text)

    async def find_thumbnail(self) -> Any:
        # It is small when the repository made it, but someone can upload anything as a thumbnail
        return await images.fetch(self.client, await self.client.get_item_thumbnail(self.item))

    async def load_item(self) -> None:
        if item := await self.fill(self.query_one("#item"), self.client.get_item, self.item):
            self.item = item
            self.show_item()
            self.start(self.load_place(), "place")
            self.start(self.load_related(), "related")

    async def load_related(self) -> None:
        widget = self.query_one("#related", RelatedList)
        try:
            groups = await self.app.ask(find_related, self.client, self.item)
        except ServerProblem as problem:
            # Most items have nothing related, so this is only worth saying about the others
            if widget.display or objects.kind(self.item):
                widget.display = True
                widget.show_problem(str(problem))
            return
        widget.display = bool(groups)
        widget.show_groups(groups, self.app.open_item, self.open_all)
        self.linked = frozenset().union(*(group.linked for group in groups))
        if self.linked:
            self.show_item()
        self.go_to_related()

    def go_to_related(self) -> None:
        """A person or a project has no files, and what is related to it matters more."""
        files, related = self.query_one("#files", FileList), self.query_one("#related", RelatedList)
        if related.display and files.has_focus and files.sentence and not files.files:
            related.focus()

    def open_all(self, group: Group) -> None:
        self.app.push_screen(RelatedScreen(group, objects.title(self.item), self.tab))

    async def load_files(self) -> None:
        widget = self.query_one("#files", FileList)
        if found := await self.fill(widget, self.find_files):
            widget.show(*found)
            self.go_to_related()

    async def find_files(self) -> tuple[list[DSpaceBitstream], frozenset[str]]:
        """The files, and which ones are not open to the person."""
        client, session = self.client, self.app.session
        user = session.user if session else None
        files, some_are_closed = await asyncio.gather(self.files_of_item(), has_closed_files(client, user, self.item))
        return files, await closed_files(client, user, files) if some_are_closed else frozenset()

    async def files_of_item(self) -> list[DSpaceBitstream]:
        client = self.client
        return [
            file
            for bundle in await every(client, client.get_item_bundles(self.item, size=100))
            # The other bundles have what the repository made or keeps, such as thumbnails and the license
            if bundle.name == "ORIGINAL"
            for file in await every(client, client.get_bundle_bitstreams(bundle, size=100))
        ]

    async def load_place(self) -> None:
        client = self.client
        asks = [client.get_item_owning_collection, client.get_item_access_status, client.get_item_identifiers]
        asks.append(partial(find_versions, client))
        # What came of asking other services about it, on the servers that do it
        asks += [client.get_notify_requests] if notify.is_on(self.app.session) else []
        collection, access, identifiers, versions, *requests = await together(
            lambda ask: self.app.ask(ask, self.item), asks
        )
        # Not every server has them
        self.versions = Versions() if isinstance(versions, Exception) else versions
        self.refresh_bindings()
        self.dois = (
            [] if isinstance(identifiers, Exception) else [one for one in identifiers if one.identifierType == "doi"]
        )
        facts = {
            "Collection": "" if isinstance(collection, Exception) or not collection else objects.title(collection),
            # Servers before DSpace 7.5 don't have it
            "Access": "" if isinstance(access, Exception) else objects.facet_label("access_status", access.status),
            "State": objects.state(self.item),
            "Version": self.versions.told(self.item),
            "Added": objects.added(self.item),
            "Handle": objects.one_line(self.item.handle),
            "DOI": "\n".join(doi_text(one) for one in self.dois),
            "Other services": "" if not requests or isinstance(requests[0], Exception) else notify.told(requests[0]),
        }
        lines = [Content.assemble((f"{name}\n", "$foreground 60%"), fact) for name, fact in facts.items() if fact]
        self.query_one("#place", Static).update(Content("\n").join(lines))

    def action_metadata(self) -> None:
        self.everything = not self.everything
        self.show_item()

    def action_versions(self) -> None:
        screen = VersionsScreen(self.item, self.tab)

        def come_back(_: None) -> None:
            if screen.gone:
                self.changed = True
                self.dismiss()
            else:
                self.come_back(None)

        self.app.push_screen(screen, come_back)

    def action_statistics(self) -> None:
        self.app.push_screen(StatisticsScreen(self.item, self.tab))

    def action_browser(self) -> None:
        self.open_in_browser(self.item)

    def action_copy(self) -> None:
        address = objects.first(self.item, "dc.identifier.uri") or objects.web_address(
            self.client.api_info.dspaceUI, self.item
        )
        if address:
            self.app.copy_to_clipboard(address)
            self.notify(address, title="Copied", markup=False)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == "related":
            if (row := self.query_one("#related", RelatedList).current) and row.open:
                row.open()
            return
        files = self.query_one("#files", FileList)
        file = files.files[event.option_index]
        if file.uuid in files.closed:
            self.ask_for_copy(file)
        else:
            self.app.download(file)

    def ask_for_copy(self, file: DSpaceBitstream) -> None:
        def sent(done: bool | None) -> None:
            if done:
                self.notify("The request is on its way. The answer comes by email.")

        self.app.push_screen(CopyForm(self.item, file, asks_who=self.app.session is None), sent)

    # Changing it

    def action_manage(self) -> None:
        choices = {name: label for name, label in MANAGE.items() if name in self.may}
        # The server allows both ways, whatever the item is now
        choices.pop("canMakeDiscoverable" if self.item.discoverable else "canMakePrivate", None)
        if not objects.kind(self.item):
            # Only the items of a kind can have them
            choices.pop("canManageRelationships", None)
        # DSpace can have one ready that nobody registered
        if any(one.identifierStatus not in ("MINTED", "PENDING") for one in self.dois):
            choices.pop("canRegisterDOI", None)
        if "administratorOf" in self.may and self.item.inArchive:
            # Before the last one, which is to delete it
            last = {name: choices.pop(name) for name in ("canDelete",) if name in choices}
            choices |= batch.actions_for(self.item, self.app.session) | last
        self.app.push_screen(Choice(objects.title(self.item), choices), self.manage)

    def manage(self, chosen: str | None) -> None:
        client = self.client
        match chosen:
            case "forms":
                self.choose_form()
            case "canEditMetadata":
                self.app.push_screen(MetadataScreen(self.item, self.tab), self.come_back)
            case "canManageBitstreamBundles":
                self.app.push_screen(FilesScreen(self.item, self.tab), self.come_back)
            case "canManagePolicies":
                self.app.push_screen(PermissionsScreen(self.item, self.tab), self.come_back)
            case "canManageRelationships":
                self.app.push_screen(RelationsScreen(self.item, self.tab), self.come_back)
            case "canCreateVersion":
                self.action_versions()
            case "canManageMappings":
                self.app.push_screen(MappedInScreen(self.item, self.tab), self.come_back)
            case "quality":
                self.app.push_screen(EventsScreen(self.tab, item=self.item), self.come_back)
            case "canRegisterDOI":
                self.do("The server registers it soon", client.register_doi, self.item)
            case "canMakePrivate":
                self.do("Only who has its address finds it now", client.set_item_discoverable, self.item, False)
            case "canMakeDiscoverable":
                self.do("It is in the searches again", client.set_item_discoverable, self.item, True)
            case "canMove":
                self.move()
            case name if name in ASKS:
                ask_for(self, name, self.item)
            case "withdrawItem":
                text = "Nobody but administrators sees it any more. Its files stay, and you can put it back later."
                question = Question("Withdraw this item", f"{objects.title(self.item)}\n\n{text}", "Withdraw it", True)
                self.sure(question, "It is out of the repository", client.withdraw_item, self.item)
            case "reinstateItem":
                self.do("It is in the repository again", client.reinstate_item, self.item)
            case "canDelete":
                self.start(self.ask_delete(), "delete")
            case action if action in batch.ACTIONS:
                batch.start(self, action, self.item)

    def choose_form(self) -> None:
        """Most people have one, and an administrator can have another."""

        def chosen(name: str | None) -> None:
            if name is not None:
                self.start(self.open_form(name), "form")

        if len(self.modes) == 1:
            chosen(self.modes[0].name)
        else:
            choices = {mode.name: objects.one_line(mode.label) or objects.readable(mode.name) for mode in self.modes}
            self.app.push_screen(Choice("Which form", choices), chosen)

    async def open_form(self, name: str) -> None:
        try:
            form = await self.app.ask(self.client.get_edit_item, self.item, name)
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
        else:
            self.app.push_screen(SubmissionScreen(form, self.tab), self.come_back)

    async def ask_delete(self) -> None:
        """The items that are related to it can keep what they show of it, such as the name of an author."""
        try:
            ways = await self.app.ask(ways_in_use, self.client, self.item) if objects.kind(self.item) else {}
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return

        def delete(keep: list[str] | None = None) -> None:
            done, function = "The item was deleted", self.client.delete_item
            self.sure(self.last_question(), done, function, self.item, keep or None, leave=True)

        def chosen(what: str | None) -> None:
            match what:
                case "all":
                    delete(list(ways))
                case "none":
                    delete()
                case "some":
                    self.app.push_screen(form, lambda done: delete(form.saved) if done else None)

        async def send(new: dict[str, Any]) -> list[str]:
            return [name[1:] for name, keep in new.items() if keep]

        if not ways:
            delete()
            return
        form = Form("What the others keep", {f"k{name}": Box(label, True) for name, label in ways.items()}, send)
        choices = {"all": "Keep it in them, as text", "none": "Take it out of them too"}
        if len(ways) > 1:
            choices["some"] = "Choose for each kind…"
        self.app.push_screen(Choice("What the related items show of this one", choices), chosen)

    def last_question(self) -> Question:
        text = "It is deleted with its files, and nobody can bring it back. Withdrawing it only hides it."
        return Question("Delete this item", f"{objects.title(self.item)}\n\n{text}", "Delete it", loses_something=True)

    def come_back(self, _: Any) -> None:
        self.changed = True
        self.action_reload()

    def sure(self, question: Question, *what: Any, **options: Any) -> None:
        def answer(yes: bool | None) -> None:
            if yes:
                self.do(*what, **options)

        self.app.push_screen(question, answer)

    def do(self, done: str, function: Callable[..., Any], *args: Any, leave: bool = False) -> None:
        async def work() -> None:
            if await attempt(self, function, *args, done=done):
                self.changed = True
                if leave:
                    # Another window can be on top of it by now
                    if self.app.screen is self:
                        self.dismiss()
                    return
            self.action_reload()

        self.run_worker(work(), group="change")

    def move(self) -> None:
        async def find(text: str) -> list[DSpaceObject]:
            here = await self.client.get_item_owning_collection(self.item)
            page = await self.client.find_authorized_collections(CollectionAction.SUBMIT, query=text or None, size=50)
            return [collection for collection in page.objects if here is None or collection.uuid != here.uuid]

        def chosen(collection: DSpaceObject | None) -> None:
            if collection:
                choices = {"keep": "Keep its permissions", "take": "Take the permissions of the collection"}
                title = f"Move it to {objects.title(collection)}"
                self.app.push_screen(Choice(title, choices), lambda how: move(collection, how))

        def move(collection: DSpaceObject, how: str | None) -> None:
            if how:
                done = f"It is in {objects.title(collection)} now"
                self.do(done, self.client.move_item, self.item, collection, how == "take")

        finder = Finder("Move it to", "Type to find a collection", find, lambda one: Content(objects.title(one)))
        self.app.push_screen(finder, chosen)

    def show_progress(self) -> None:
        """How far the downloads of this item are."""
        files = self.query_one("#files", FileList)
        going = [(file, self.app.downloads[file.uuid]) for file in files.files if file.uuid in self.app.downloads]
        done = sum(download.done for _, download in going)
        size = sum(file.sizeBytes or 0 for file, _ in going)
        bar = meter(self, min(done / size, 1) if size else 0, 10, is_moving=True)
        progress = Content.assemble(bar, f" {objects.file_size(done)}")
        files.border_subtitle = progress if going else ""


def doi_text(identifier: Identifier) -> str:
    """A DOI, and what is still to happen to it."""
    state = objects.readable(identifier.identifierStatus or "").lower()
    waits = f" ({state})" if state and state != "is registered" else ""
    return f"{objects.one_line(identifier.value).removeprefix('https://doi.org/').removeprefix('doi:')}{waits}"


def downloads_folder() -> Path:
    folder = user_downloads_path()
    return folder if folder.is_dir() else Path.cwd()


def free_path(folder: Path, name: str) -> Path:
    """Where to save a file from the server: always inside the folder, and never over another file."""
    name = re.sub(r'[<>:"/\\|?*]', "_", objects.one_line(name)).strip(". ")[:200] or "file"
    path = folder / name
    number = 1
    while path.exists():
        path = folder / f"{Path(name).stem} ({number}){Path(name).suffix}"
        number += 1
    return path
