"""An item with its files."""

import asyncio
import re
from contextlib import suppress
from pathlib import Path
from typing import Any

from dspace import DSpaceBitstream
from dspace import DSpaceObject
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.content import Content
from textual.widgets import Footer
from textual.widgets import OptionList
from textual.widgets import Static

from dspace_tui import images
from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.details import Details
from dspace_tui.images import Picture
from dspace_tui.widgets import QUIET
from dspace_tui.widgets import ServerList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar
from dspace_tui.widgets import meter


class FileList(ServerList):
    """The files of an item."""

    BINDINGS = [Binding("enter,d", "select", "Download")]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.files: list[DSpaceBitstream] = []

    def show(self, files: list[DSpaceBitstream]) -> None:
        self.files = files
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
            )
            for file in self.files
        )


class ItemScreen(ServerScreen):
    """An item with its files."""

    AUTO_FOCUS = "#files"
    BINDINGS = [
        Binding("escape", "dismiss", "Back"),
        Binding("m", "metadata", "Metadata"),
        Binding("o", "browser", "Browser"),
        Binding("y", "copy", "Copy link"),
        *QUIET,
    ]

    def __init__(self, item: DSpaceObject, tab: str):
        super().__init__()
        self.item = item
        self.tab = tab
        self.everything = False

    def compose(self) -> ComposeResult:
        yield TopBar(self.tab)
        with Horizontal():
            yield Details(id="item", classes="box")
            with Vertical(classes="side"):
                yield Picture(id="thumbnail")
                yield FileList(id="files", classes="box")
                yield Static(id="place", classes="box", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#files").border_title = "Files"
        self.query_one("#place").border_title = "About"
        self.show_item()
        self.start(self.load_files(), "files")
        self.start(self.load_place(), "place")
        self.start(self.load_thumbnail(), "thumbnail")
        self.set_interval(0.2, self.show_progress)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        # An item gets its page when it enters the repository
        return bool(self.item.handle) if action in ("browser", "copy") else True

    def show_item(self) -> None:
        details = self.query_one("#item", Details)
        details.border_title = "All metadata" if self.everything else "Item"
        details.show(self.item, self.everything)

    def action_reload(self) -> None:
        self.start(self.load_item(), "item")
        self.start(self.load_files(), "files")
        self.start(self.load_place(), "place")
        self.start(self.load_thumbnail(), "thumbnail")

    async def load_thumbnail(self) -> None:
        # Most items have none, so nothing says that it is loading or that it failed
        if images.available():
            with suppress(ServerProblem):
                self.query_one("#thumbnail", Picture).show(await self.app.ask(self.find_thumbnail))

    def find_thumbnail(self) -> Any:
        thumbnail = self.client.get_item_thumbnail(self.item)
        # It is small when the repository made it, but someone can upload anything as a thumbnail
        if thumbnail is None or (thumbnail.sizeBytes or 0) > images.MOST_BYTES:
            return None
        return images.read(self.client.get_bitstream_content(thumbnail))

    async def load_item(self) -> None:
        if item := await self.fill(self.query_one("#item"), self.client.get_item, self.item):
            self.item = item
            self.show_item()

    async def load_files(self) -> None:
        widget = self.query_one("#files", FileList)
        files = await self.fill(widget, self.find_files)
        if files is not None:
            widget.show(files)

    def find_files(self) -> list[DSpaceBitstream]:
        client = self.client
        return [
            file
            for bundle in client.iterate(client.get_item_bundles(self.item, size=100))
            # The other bundles have what the repository made or keeps, such as thumbnails and the license
            if bundle.name == "ORIGINAL"
            for file in client.iterate(client.get_bundle_bitstreams(bundle, size=100))
        ]

    async def load_place(self) -> None:
        collection, access = await asyncio.gather(
            self.app.ask(self.client.get_item_owning_collection, self.item),
            self.app.ask(self.client.get_item_access_status, self.item),
            return_exceptions=True,
        )
        facts = {
            "Collection": "" if isinstance(collection, Exception) or not collection else objects.title(collection),
            # Servers before DSpace 7.5 don't have it
            "Access": "" if isinstance(access, Exception) else objects.facet_label("access_status", access.status),
            "Added": objects.added(self.item),
            "Handle": objects.one_line(self.item.handle),
        }
        lines = [Content.assemble((f"{name}\n", "$foreground 60%"), fact) for name, fact in facts.items() if fact]
        self.query_one("#place", Static).update(Content("\n").join(lines))

    def action_metadata(self) -> None:
        self.everything = not self.everything
        self.show_item()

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
        self.app.download(self.query_one("#files", FileList).files[event.option_index])

    def show_progress(self) -> None:
        """How far the downloads of this item are."""
        files = self.query_one("#files", FileList)
        going = [(file, self.app.downloads[file.uuid]) for file in files.files if file.uuid in self.app.downloads]
        done = sum(partial.stat().st_size for _, partial in going if partial.exists())
        size = sum(file.sizeBytes or 0 for file, _ in going)
        progress = Content.assemble(meter(self, min(done / size, 1) if size else 0, 10), f" {objects.file_size(done)}")
        files.border_subtitle = progress if going else ""


def free_path(folder: Path, name: str) -> Path:
    """Where to save a file from the server: always inside the folder, and never over another file."""
    name = re.sub(r'[<>:"/\\|?*]', "_", objects.one_line(name)).strip(". ")[:200] or "file"
    path = folder / name
    number = 1
    while path.exists() or path.with_name(f"{path.name}.part").exists():
        path = folder / f"{Path(name).stem} ({number}){Path(name).suffix}"
        number += 1
    return path
