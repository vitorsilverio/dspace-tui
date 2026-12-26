"""Publications in other services that may belong to the researchers of the repository."""

from dspace import AsyncDSpaceClient
from dspace import DSpaceObject
from dspace.content import CollectionAction
from dspace.dspace_objects import Suggestion
from textual.content import Content

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Finder
from dspace_tui.manage import ManageScreen
from dspace_tui.quality import EventList
from dspace_tui.quality import source_name
from dspace_tui.rows import FormList
from dspace_tui.rows import Row
from dspace_tui.sections import Record
from dspace_tui.sections import Section
from dspace_tui.sections import pick
from dspace_tui.submission import SubmissionScreen
from dspace_tui.widgets import ServerScreen

MOST = 200
# The reasons that DSpace gives
REASONS = {"AuthorNamesScorer": "Name", "DateScorer": "Date", "EducationAndTrainingScorer": "Education"}


def as_item(suggestion: Suggestion) -> DSpaceObject:
    """Only to read its metadata like the one of an item."""
    return DSpaceObject(type="item", name=suggestion.display, metadata=suggestion.metadata)


class Suggestions(Section):
    """The researchers who have publications in other services that are not here."""

    name = "Suggested publications"
    group = "integrations"
    one = "researcher"
    hint = "Type the name of a researcher"
    creates = False
    deletes = False
    optional = True

    async def available(self, client: AsyncDSpaceClient) -> bool:
        # Before DSpace 8 there is nothing to ask. A server that has no service to look in has no sources
        return bool((await client.get_suggestion_sources()).objects)

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        sources = [one.id for one in await every(client, client.get_suggestion_sources(size=100)) if one.total]
        found = await together(lambda source: every(client, client.get_suggestion_targets(source, size=100)), sources)
        targets = [target for some in none_failed(found) for target in some]
        records = [
            Record(target, objects.one_line(target.display), source_name(target.source), f"{target.total:,}")
            for target in sorted(targets, key=lambda one: -one.total)
        ]
        return pick(records, text, page, size)

    def screen(self, record: Record, tab: str) -> ServerScreen:
        target = record.obj
        return SuggestionsScreen(target.id.partition(":")[2], target.source, record.title, tab)


class SuggestionsScreen(ManageScreen):
    """The publications that a service found for a person, to take them or not."""

    LIST = EventList

    def __init__(self, person: str, source: str, name: str, tab: str):
        super().__init__(DSpaceObject(type="suggestions"), tab)
        self.person = person
        self.source = source
        self.title_text = f"Publications of {name}, from {source_name(source)}" if name else source_name(source)

    def show_title(self) -> None:
        self.query_one("#form").border_title = Content(self.title_text)

    async def find(self) -> list[Suggestion]:
        found = []
        async for one in self.client.iterate(await self.client.get_suggestions(self.person, self.source, size=100)):
            found.append(one)
            if len(found) == MOST:
                break
        return found

    async def load(self) -> None:
        found = await self.fill(self.query_one("#form", FormList), self.find)
        if found is None:
            return
        rows = []
        for one in found:
            item = as_item(one)
            about = " · ".join(
                part
                for part in (
                    f"{one.score:.0f}%" if one.score is not None else "",
                    objects.first(item, "dc.date.issued")[:4],
                    "; ".join(objects.authors(item)),
                )
                if part
            )
            rows.append(Row(objects.title(item), about, help=self.explain(one), open=lambda one=one: self.open(one)))
        self.show_rows(rows, "No more publications to look at.")

    @staticmethod
    def explain(suggestion: Suggestion) -> str:
        """Why it may be theirs, and then what the service knows about it."""
        item = as_item(suggestion)
        score = f"\nHow sure it is: {suggestion.score:.0f}%" if suggestion.score is not None else ""
        parts = [f"{objects.title(item)}{score}"]
        for name, reason in suggestion.evidences.items():
            label = REASONS.get(name) or objects.readable(name.removesuffix("Scorer"))
            parts.append(f"{label}: {reason.score or 0:.0f}\n{objects.clean(reason.notes)}")
        parts += [f"{name}\n{'; '.join(objects.values(item, name))}" for name in item.metadata or {}]
        return "\n\n".join(parts)

    def open(self, suggestion: Suggestion) -> None:
        choices = {"take": "Start a submission with it…", "drop": "It is not theirs. Don't suggest it again"}

        def chosen(what: str | None) -> None:
            if what == "take":
                self.choose_collection(suggestion)
            elif what:
                self.change(self.client.discard_suggestion, suggestion)

        self.app.push_screen(Choice(objects.title(as_item(suggestion)), choices), chosen)

    def choose_collection(self, suggestion: Suggestion) -> None:
        async def find(text: str) -> list[DSpaceObject]:
            page = await self.client.find_authorized_collections(CollectionAction.SUBMIT, query=text or None, size=50)
            return page.objects

        def chosen(collection: DSpaceObject | None) -> None:
            if collection:
                self.run_worker(self.take(suggestion, collection), group="change")

        finder = Finder("Submit to", "Type to find a collection", find, lambda one: Content(objects.title(one)))
        self.app.push_screen(finder, chosen)

    async def take(self, suggestion: Suggestion, collection: DSpaceObject) -> None:
        try:
            submission = await self.app.change(self.client.accept_suggestion, suggestion, collection)
        except ServerProblem as problem:
            self.notify(str(problem), title="Not started", severity="error", markup=False)
        else:
            self.app.push_screen(SubmissionScreen(submission), lambda _: self.action_reload())
