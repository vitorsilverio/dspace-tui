"""The files of an item, to add, describe, sort and delete them."""

import asyncio
from pathlib import Path

from dspace import DSpaceBitstream
from dspace import DSpaceBundle
from textual.binding import Binding

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import Upload
from dspace_tui.connection import every
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import FileChooser
from dspace_tui.dialogs import Question
from dspace_tui.manage import FILE
from dspace_tui.manage import ManageScreen
from dspace_tui.manage import ObjectEditor
from dspace_tui.manage import allowed
from dspace_tui.manage import attempt
from dspace_tui.metadata import MetadataScreen
from dspace_tui.motion import uploading
from dspace_tui.policies import PermissionsScreen
from dspace_tui.rows import FormList
from dspace_tui.rows import Row

# Where the files for the readers are
MAIN = "ORIGINAL"
# Who may put a new file in the place of another
REPLACE = {"canReplaceBitstreamAdmin", "canReplaceBitstreamSubmitter"}
ABOUT = {
    MAIN: "The files that people see on the page of the item.",
    "THUMBNAIL": "The small pictures of the files. The repository makes them.",
    "TEXT": "The text of the files, which the repository takes out of them for the search.",
    "LICENSE": "The license that was granted with the submission.",
    "CC-LICENSE": "The Creative Commons license.",
}


class FilesScreen(ManageScreen):
    """All the files of an item, also the ones that its page doesn't show."""

    BINDINGS = [
        Binding("u", "upload", "Add a file"),
        Binding("shift+up,K", "move(-1)", "Move up", show=False),
        Binding("shift+down,J", "move(1)", "Move down", key_display="⇧↓", show=False),
    ]
    NAME = "Files"

    def __init__(self, *args):
        super().__init__(*args)
        self.bundles: list[tuple[DSpaceBundle, list[DSpaceBitstream], str | None]] = []
        self.places: list[tuple[DSpaceBundle, int] | None] = []
        self.uploading: Upload | None = None

    def on_mount(self) -> None:
        self.set_interval(0.2, self.show_upload)

    async def load(self) -> None:
        found = await self.fill(self.query_one("#form", FormList), self.find)
        if found is not None:
            self.bundles = found
            self.show()

    async def find(self) -> list[tuple[DSpaceBundle, list[DSpaceBitstream], str | None]]:
        client = self.client

        async def read(bundle: DSpaceBundle) -> tuple[DSpaceBundle, list[DSpaceBitstream], str | None]:
            files, first = await asyncio.gather(
                every(client, client.get_bundle_bitstreams(bundle, size=100)), client.get_primary_bitstream(bundle)
            )
            return bundle, files, first.uuid if first else None

        bundles = await every(client, client.get_item_bundles(self.obj, size=100))
        found = none_failed(await together(read, bundles))
        return sorted(found, key=lambda one: one[0].name != MAIN)

    def show(self) -> None:
        rows, self.places = [], []
        for bundle, files, first in self.bundles:
            rows.append(Row(objects.one_line(bundle.name), is_heading=True))
            self.places.append(None)
            for place, file in enumerate(files):
                rows.append(self.row(bundle, file, first == file.uuid))
                self.places.append((bundle, place))
        self.show_rows(rows, "This item has no files. Press u to add one.")

    def row(self, bundle: DSpaceBundle, file: DSpaceBitstream, is_first: bool) -> Row:
        description = objects.first(file, "dc.description")
        details = (objects.file_size(file.sizeBytes), description, "opens first" if is_first else "")
        about = [objects.one_line(file.name), ABOUT.get(bundle.name, "")]
        about.append("Press enter to change it, and K or J to move it up or down.")
        return Row(
            objects.one_line(file.name) or "Without a name",
            " · ".join(detail for detail in details if detail),
            help="\n\n".join(text for text in about if text),
            open=lambda: self.start(self.choose(bundle, file, is_first), "choose"),
            delete=lambda: self.ask_remove(file),
        )

    async def choose(self, bundle: DSpaceBundle, file: DSpaceBitstream, is_first: bool) -> None:
        user = self.app.session.user if self.app.session else ""
        may: set[str] = set()

        async def ask() -> None:
            may.update(
                await allowed(self.client, user, file, "canEditMetadata", "canManagePolicies", *REPLACE, "canDelete")
            )

        if not await attempt(self, ask):
            return
        choices = {"download": "Download it"}
        if "canEditMetadata" in may:
            choices |= {"describe": "Name and description…", "metadata": "All its metadata…"}
            choices["primary"] = "Don't open it first" if is_first else "Open it first"
        if "canManagePolicies" in may:
            choices["permissions"] = "Who can open it…"
        if may & REPLACE:
            # Only since DSpace 10, and when the settings of the server allow it
            choices["replace"] = "Put a new file in its place…"
        if "canDelete" in may:
            choices["delete"] = "Delete it…"

        def do(chosen: str | None) -> None:
            match chosen:
                case "download":
                    self.app.download(file)
                case "describe":
                    self.app.push_screen(ObjectEditor("Describe this file", FILE, file), self.reload_after)
                case "metadata":
                    self.app.push_screen(MetadataScreen(file, self.tab), lambda _: self.action_reload())
                case "primary" if is_first:
                    self.change(self.client.unset_primary_bitstream, bundle)
                case "primary":
                    self.change(self.client.set_primary_bitstream, bundle, file)
                case "permissions":
                    self.app.push_screen(PermissionsScreen(file, self.tab))
                case "replace":
                    self.ask_replace(file)
                case "delete":
                    self.ask_remove(file)

        self.app.push_screen(Choice(objects.one_line(file.name), choices), do)

    def ask_replace(self, file: DSpaceBitstream) -> None:
        def chosen(path: Path | None) -> None:
            if not path:
                return
            names = {"new": path.name, "old": f"{objects.one_line(file.name)}, as it is now"}

            def replace(name: str | None) -> None:
                if name:
                    self.run_worker(self.upload(path, file, keep_name=name == "old"), group="upload")

            self.app.push_screen(Choice("The name of the new file", names), replace)

        if self.is_free():
            hint = "It gets the description and the permissions of the other one, which is deleted."
            self.app.push_screen(FileChooser("New file", hint), chosen)

    def ask_remove(self, file: DSpaceBitstream) -> None:
        def remove(sure: bool | None) -> None:
            if sure:
                self.change(self.client.delete_bitstream, file)

        text = f"{objects.one_line(file.name)}\n\nIt is deleted from the repository, and nobody can bring it back."
        self.app.push_screen(Question("Delete this file", text, "Delete it", loses_something=True), remove)

    def action_move(self, by: int) -> None:
        widget = self.query_one("#form", FormList)
        here = self.places[widget.highlighted] if self.places and widget.highlighted is not None else None
        if here is None:
            return
        bundle, place = here
        files = next(files for one, files, _ in self.bundles if one is bundle)
        if 0 <= place + by < len(files):
            # The cursor goes with the file
            widget.highlighted += by
            self.change(self.client.reorder_bundle_bitstream, bundle, place, place + by)

    def action_upload(self) -> None:
        def upload(path: Path | None) -> None:
            if path:
                self.run_worker(self.upload(path), group="upload")

        if self.is_free():
            self.app.push_screen(FileChooser(), upload)

    def is_free(self) -> bool:
        if self.uploading:
            self.notify("Wait until the other file is uploaded.", severity="warning")
        return not self.uploading

    async def upload(self, path: Path, old: DSpaceBitstream | None = None, keep_name: bool = False) -> None:
        """Add a file, or put it in the place of another."""
        client = self.client

        async def send(file: Upload) -> None:
            # Closed here, because this goes on when the person leaves the screen
            with file:
                if old:
                    await client.replace_bitstream(old, file, name=path.name, keep_name=keep_name)
                    return
                bundles = await every(client, client.get_item_bundles(self.obj, size=100))
                bundle = next((bundle for bundle in bundles if bundle.name == MAIN), None)
                bundle = bundle or await client.create_bundle(self.obj, MAIN)
                await client.upload_bitstream(bundle, file, name=path.name)

        try:
            self.uploading = Upload(path)
            await self.app.change(send, self.uploading)
        except (ServerProblem, OSError) as problem:
            self.notify(str(problem), title="Not uploaded", severity="error", markup=False)
        else:
            self.notify(path.name, title="Uploaded", markup=False)
        finally:
            self.uploading = None
        self.action_reload()

    def show_upload(self) -> None:
        """How far the upload is."""
        file = self.uploading
        self.query_one("#form").border_subtitle = uploading(self, file) if file else ""
