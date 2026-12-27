"""Starting a submission from a file, or from what another service knows, such as Crossref or ORCID."""

from collections.abc import Awaitable
from collections.abc import Callable
from pathlib import Path
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceApiError
from dspace import DSpaceObject
from dspace import WorkspaceItem
from dspace.content import CollectionAction
from dspace.dspace_objects import ExternalSource
from dspace.dspace_objects import ExternalSourceEntry
from textual.content import Content

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import Upload
from dspace_tui.connection import every
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import FileChooser
from dspace_tui.dialogs import Finder
from dspace_tui.entities import plural
from dspace_tui.manage import attempt
from dspace_tui.widgets import ServerList
from dspace_tui.widgets import ServerScreen

# The ones that come with DSpace. The names of the others only get readable
SOURCES = {
    "ads": "NASA ADS",
    "arxiv": "arXiv",
    "cinii": "CiNii",
    "crossref": "Crossref",
    "datacite": "DataCite",
    "dataciteproject": "DataCite, projects",
    "doi": "DOI",
    "epo": "European Patent Office",
    "openaire": "OpenAIRE, by author",
    "openairefunding": "OpenAIRE, funding",
    "openairetitle": "OpenAIRE, by title",
    "openalexfunder": "OpenAlex, funders",
    "openalexinstitution": "OpenAlex, institutions",
    "openalexjournal": "OpenAlex, journals",
    "openalexperson": "OpenAlex, people",
    "openalexpublication": "OpenAlex",
    "openalexpublicationbyauthorid": "OpenAlex, by the id of the author",
    "openalexpublicationbydoi": "OpenAlex, by DOI",
    "openalexpublisher": "OpenAlex, publishers",
    "opfjournal": "Open Policy Finder, journals",
    "opfjournalissn": "Open Policy Finder, journals by ISSN",
    "opfpublisher": "Open Policy Finder, publishers",
    "orcid": "ORCID",
    "orcidworks": "ORCID, works of a person",
    "pubmed": "PubMed",
    "pubmedeu": "Europe PMC",
    "ror": "ROR",
    "scielo": "SciELO",
    "scopus": "Scopus",
    "sherpajournal": "Sherpa Romeo, journals",
    "sherpajournalissn": "Sherpa Romeo, journals by ISSN",
    "sherpapublisher": "Sherpa Romeo, publishers",
    "vufind": "VuFind",
    "wos": "Web of Science",
}
# DSpace reads the metadata in these
FILES = "BibTeX, RIS, EndNote, CSV and others fill in the metadata, when there is one publication in them."


def source_name(source: ExternalSource) -> str:
    return SOURCES.get(source.id.lower()) or objects.readable(source.id)


async def kinds_to_import(client: AsyncDSpaceClient) -> list[str]:
    """The kinds of item that the person can bring from other services. Without kinds, there is one with no name."""
    kinds = [one.label for one in await every(client, client.find_entity_types_to_import(size=100))]
    return ["" if kind == "none" else kind for kind in kinds] or [""]


async def sources_of(client: AsyncDSpaceClient, kind: str) -> list[ExternalSource]:
    found = await every(client, client.get_external_sources(kind or None, size=100))
    return sorted(found, key=lambda one: source_name(one).lower())


async def start_from_file(client: AsyncDSpaceClient, collection: DSpaceObject, path: Path) -> WorkspaceItem:
    # Closed here, because this goes on when the person leaves the screen
    with Upload(path) as file:
        try:
            return await client.create_submission_from_file(collection, file, path.name)
        except DSpaceApiError as error:
            if error.dspace_error.status == 422:
                # The server doesn't say why
                raise ServerProblem(
                    "The server can't start from this file. It can only have one publication in it."
                ) from error
            raise


def entry_line(entry: ExternalSourceEntry) -> Content:
    """Something that another service knows, with what tells it from the others."""
    found = DSpaceObject(type="item", metadata=entry.metadata)
    about = "; ".join(objects.authors(found)[:3]), objects.first(found, "dc.date.issued")[:4]
    title = objects.one_line(entry.display) or objects.one_line(entry.value) or objects.one_line(entry.id)
    return Content.assemble(title, "  ", (" · ".join(text for text in about if text), "$foreground 60%"))


class SourceFinder(Finder):
    """What another service finds. It takes a while, so it only asks when the person presses enter."""

    asked = ""

    def begin(self) -> None:
        self.query_one(ServerList).say("Type what to look for, and press enter.")

    def typed(self) -> None:
        """Nothing until enter."""

    def entered(self) -> None:
        text = self.words
        if not text:
            return
        if text != self.asked or not self.found:
            self.asked = text
            self.found = []
            self.load()
        else:
            super().entered()


def choose_collection(screen: ServerScreen, title: str, kind: str, chosen: Callable[[DSpaceObject], Any]) -> None:
    """Ask where a submission goes, among the collections where the person may submit."""

    async def find(text: str) -> list[DSpaceObject]:
        page = await screen.client.find_authorized_collections(
            CollectionAction.SUBMIT, query=text or None, size=50, entity_type=kind or None
        )
        return page.objects

    def label(collection: DSpaceObject) -> Content:
        kind = objects.first(collection, "dspace.entity.type")
        return Content.assemble(objects.title(collection), (f"  {kind}", "$foreground 60%"))

    finder = Finder(title, "Type to find a collection", find, label)
    screen.app.push_screen(finder, lambda collection: chosen(collection) if collection else None)


async def start_from(screen: ServerScreen, started: Callable[[WorkspaceItem], Any]) -> None:
    """Ask what a new submission starts from. The new one goes to ``started``."""
    client = screen.client
    kinds: list[str] = []

    async def find_kinds() -> None:
        kinds.extend(await kinds_to_import(client))

    if not await attempt(screen, find_kinds):
        return
    choices = {"file": "A file of this computer…"}
    choices |= {f"kind {kind}": f"{plural(kind) if kind else 'Something'} from another service…" for kind in kinds}

    def create(function: Callable[..., Awaitable[WorkspaceItem]], *args: Any) -> None:
        async def work() -> None:
            new: list[WorkspaceItem] = []

            async def do() -> None:
                new.append(await function(*args))

            if await attempt(screen, do):
                started(new[0])

        # Leaving in the middle would hide whether it was created
        screen.run_worker(work(), group="create")

    def from_file(path: Path | None) -> None:
        if path:
            choose_collection(
                screen,
                f"Submit {path.name} to",
                "",
                lambda collection: create(start_from_file, client, collection, path),
            )

    async def choose_source(kind: str) -> None:
        found: list[ExternalSource] = []

        async def find() -> None:
            found.extend(await sources_of(client, kind))

        if await attempt(screen, find):
            names = {one.id: source_name(one) for one in found}
            screen.app.push_screen(
                Choice("Which service", names), lambda source: search(source, names[source], kind) if source else None
            )

    def search(source: str, name: str, kind: str) -> None:
        async def find(text: str) -> list[ExternalSourceEntry]:
            return (await client.search_external_source(source, text, size=20)).objects

        def chosen(entry: ExternalSourceEntry | None) -> None:
            if entry:
                title = objects.one_line(entry.display) or objects.one_line(entry.id)
                choose_collection(
                    screen,
                    f"Submit {title} to",
                    kind,
                    lambda collection: create(client.create_submission_from_external_entry, collection, entry),
                )

        screen.app.push_screen(SourceFinder(name, "A title, a name or an identifier", find, entry_line), chosen)

    def choose(chosen: str | None) -> None:
        if chosen == "file":
            screen.app.push_screen(FileChooser("Start from a file", FILES), from_file)
        elif chosen:
            screen.start(choose_source(chosen.removeprefix("kind ")), "choose")

    screen.app.push_screen(Choice("Start a submission from", choices), choose)
