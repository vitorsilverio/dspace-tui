"""Collections that copy their items from another repository, through OAI-PMH."""

from typing import Any
from urllib.parse import urlsplit

from dspace import DSpaceApiError
from dspace import DSpaceObject
from dspace.dspace_objects import HarvestFormat
from dspace.dspace_objects import HarvestSettings
from dspace.dspace_objects import HarvestType
from textual.binding import Binding
from textual.content import Content

from dspace_tui import objects
from dspace_tui import processes
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Form
from dspace_tui.dialogs import Question
from dspace_tui.manage import ManageScreen
from dspace_tui.rows import FormList
from dspace_tui.rows import Row

KINDS = {
    HarvestType.METADATA_ONLY: "Only the metadata",
    HarvestType.METADATA_AND_REF: "The metadata, with links to the files",
    HarvestType.METADATA_AND_BITSTREAMS: "The metadata and the files",
}
STATES = {
    "READY": "Ready",
    "BUSY": "Copying now",
    "QUEUED": "Waits for its turn",
    "OAI_ERROR": "The other repository answered with an error",
    "UNKNOWN_ERROR": "Something went wrong",
}


class HarvestScreen(ManageScreen):
    """Where a collection copies its items from, and how the last time went."""

    BINDINGS = [Binding("n", "now", "Copy now")]

    def __init__(self, collection: DSpaceObject, tab: str):
        super().__init__(collection, tab)
        self.settings = HarvestSettings()
        self.formats: list[HarvestFormat] = []

    @property
    def is_set(self) -> bool:
        return self.settings.harvest_type != HarvestType.NONE

    async def load(self) -> None:
        client = self.client

        async def find() -> list[Any]:
            asks = (lambda: client.get_collection_harvest(self.obj), client.get_harvest_formats)
            return none_failed(await together(lambda ask: ask(), asks))

        if found := await self.fill(self.query_one("#form", FormList), find):
            self.settings, self.formats = found
            self.show()

    def show(self) -> None:
        settings = self.settings
        if not self.is_set:
            text = "This collection has its own items.\n\nPress enter to say which repository to copy items from."
            self.show_rows([Row("Copies items from", "No other repository", help=text, open=self.edit)])
            return
        formats = {one.id: objects.one_line(one.label) for one in self.formats}
        state = STATES.get(settings.harvest_status or "", objects.readable(settings.harvest_status or ""))
        message = objects.one_line(settings.harvest_message)
        change = "Press enter to change it, and del to stop copying."
        rows = [Row("The other repository", is_heading=True)]
        facts = {
            "Address": objects.one_line(settings.oai_source),
            "Set": "All of it" if settings.oai_set_id in (None, "all") else objects.one_line(settings.oai_set_id),
            "Format": formats.get(settings.metadata_config_id) or objects.one_line(settings.metadata_config_id),
            "Copies": KINDS.get(settings.harvest_type, ""),
        }
        rows += [
            Row(name, value, help=f"{value}\n\n{change}", open=self.edit, delete=self.stop)
            for name, value in facts.items()
        ]
        rows.append(Row("The last time", is_heading=True))
        rows += [
            Row("State", state, help=state),
            Row("Copied until", processes.when(settings.last_harvested) or "Never"),
            Row("What it said", message, help=message),
        ]
        self.show_rows(rows)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "now":
            return self.is_set and self.app.session is not None and "harvest" in self.app.session.scripts
        return super().check_action(action, parameters)

    def edit(self) -> None:
        old, client = self.settings, self.client
        boxes = {
            "source": Box(
                "Address of its OAI-PMH server",
                objects.one_line(old.oai_source),
                hint="Such as https://demo.dspace.org/server/oai/request",
                required=True,
            ),
            "set": Box("Set", "" if old.oai_set_id in (None, "all") else old.oai_set_id, hint="Empty is for all of it"),
            "format": Box(
                "Format of the metadata",
                old.metadata_config_id if self.is_set else self.formats[0].id,
                options={one.id: objects.one_line(one.label) or one.id for one in self.formats},
            ),
            "what": Box(
                "What to copy", old.harvest_type if self.is_set else HarvestType.METADATA_ONLY, options=dict(KINDS)
            ),
        }

        async def send(new: dict[str, str]) -> HarvestSettings:
            if urlsplit(new["source"]).scheme not in ("http", "https"):
                raise ServerProblem("Write the whole address, with http:// or https:// at the start.")
            try:
                return await client.set_collection_harvest(
                    self.obj, new["source"], new["set"] or "all", new["format"], HarvestType(new["what"])
                )
            except DSpaceApiError as error:
                if error.dspace_error.status != 422:
                    raise
                # The server doesn't say which one it is
                raise ServerProblem(
                    "There is no answer at this address, or it has no such set or format. Check them and try again."
                ) from error

        hint = "The server tries the address now, so this can take a while."
        self.app.push_screen(Form("Copy items from another repository", boxes, send, hint), self.reload_after)

    def action_now(self) -> None:
        def chosen(how: str | None) -> None:
            if how == "new":
                processes.begin(self, "harvest", {"-r": True, "-c": self.obj.uuid})
            elif how:
                loses = "All its items are deleted, and then copied again. What changed in them here is lost."
                text = f"{objects.title(self.obj)}\n\n{loses}"
                question = Question("Start over", text, "Delete them and copy again", loses_something=True)
                self.app.push_screen(question, start_over)

        def start_over(yes: bool | None) -> None:
            if yes:
                processes.begin(self, "harvest", {"-o": True, "-c": self.obj.uuid})

        choices = {"new": "Copy what is new", "over": "Delete the items here, and copy everything again…"}
        self.app.push_screen(Choice("Copy now", choices), chosen)

    def stop(self) -> None:
        def answer(yes: bool | None) -> None:
            if yes:
                self.change(self.client.unset_collection_harvest, self.obj)

        text = "The items that it has stay. To copy again, someone has to fill this in again."
        self.app.push_screen(Question("Stop copying", text, "Stop", loses_something=True), answer)

    def show_title(self) -> None:
        self.query_one("#form").border_title = Content(f"{objects.title(self.obj)}: items from another repository")
