"""What could be better in the items, according to other services and to the people who read them."""

from collections.abc import Iterable

from dspace import AsyncDSpaceClient
from dspace import DSpaceItem
from dspace import DSpaceObject
from dspace.dspace_objects import QualityEvent
from dspace.dspace_objects import QualityEventStatus
from dspace.dspace_objects import QualityTopic
from textual.content import Content

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Finder
from dspace_tui.dialogs import Question
from dspace_tui.dialogs import Writing
from dspace_tui.manage import ManageList
from dspace_tui.manage import ManageScreen
from dspace_tui.manage import attempt
from dspace_tui.rows import FormList
from dspace_tui.rows import Row
from dspace_tui.sections import Record
from dspace_tui.sections import Section
from dspace_tui.sections import pick
from dspace_tui.session import Session
from dspace_tui.widgets import ServerScreen

# There can be thousands of a kind. The server gives the most sure ones first, and the next ones come after a decision
MOST = 200
# Who says it. The names of the others only get readable
SOURCES = {
    "openaire": "OpenAIRE",
    "openalex": "OpenAlex",
    "DSpaceUsers": "People here",
    "coar-notify": "COAR Notify",
}
REQUESTS = "DSpaceUsers"
WITHDRAW, REINSTATE = "REQUEST/WITHDRAWN", "REQUEST/REINSTATE"
# The kinds that DSpace knows, with what happens to the item when one is accepted
TOPICS = {
    "ENRICH/MISSING/ABSTRACT": ("Missing abstracts", "Add this abstract to the item"),
    "ENRICH/MISSING/PID": ("Missing identifiers", "Add this identifier to the item"),
    "ENRICH/MORE/PID": ("More identifiers", "Add this identifier to the item"),
    "ENRICH/MISSING/PROJECT": ("Missing projects", "Link the item to this project"),
    "ENRICH/MORE/PROJECT": ("More projects", "Link the item to this project"),
    "ENRICH/MORE/REVIEW": ("Reviews", "Add the review to the item"),
    "ENRICH/MORE/ENDORSEMENT": ("Endorsements", "Add the endorsement to the item"),
    "ENRICH/MORE/LINK": ("Related works", "Add the link to the item"),
    WITHDRAW: ("Requests to withdraw an item", "Withdraw the item"),
    REINSTATE: ("Requests to put an item back", "Put the item back in the repository"),
}
# What a person can ask about an item, by the id that the server gives it
ASKS = {
    "request-withdrawn": ("Ask to withdraw it…", "Ask to withdraw this item"),
    "request-reinstate": ("Ask to put it back…", "Ask to put this item back"),
}


def source_name(source: str) -> str:
    # The ones about an item have its uuid after the name
    name = source.partition(":")[0]
    return SOURCES.get(name) or objects.readable(name)


def topic_name(topic: str) -> str:
    known = TOPICS.get(topic)
    return known[0] if known else objects.readable(topic.replace("/", " "))


def is_about_project(event: QualityEvent) -> bool:
    return event.topic.endswith("/PROJECT")


def gist(event: QualityEvent) -> str:
    """The part of what it says that tells the most, in one line."""
    says = event.message
    found = next((says[name] for name in ("reason", "abstract", "title", "value") if says.get(name)), "")
    kind = "" if says.get("title") or not says.get("type") else f"{objects.one_line(str(says['type']))} "
    return f"{kind}{objects.one_line(str(found))}"


class Quality(Section):
    """The kinds of thing that could be better, with how many there are of each."""

    name = "Quality assurance"
    group = "integrations"
    one = "kind"
    hint = "Type a kind, or who says it"
    creates = False
    deletes = False

    def may(self, session: Session) -> bool:
        return super().may(session) and "canSeeQA" in session.may

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        sources = [one for one in await every(client, client.get_quality_sources(size=100)) if one.totalEvents]
        found = none_failed(
            await together(lambda one: every(client, client.get_quality_topics(one.id, size=100)), sources)
        )
        records = [
            Record(topic, topic_name(topic.name), source_name(source.id), f"{topic.totalEvents:,}")
            for source, topics in zip(sources, found, strict=True)
            for topic in topics
        ]
        return pick(sorted(records, key=lambda one: -one.obj.totalEvents), text, page, size)

    def screen(self, record: Record, tab: str) -> ServerScreen:
        return EventsScreen(tab, topic=record.obj)


class EventList(ManageList):
    """The titles are long."""

    LABEL = 44
    SHARE = 0.5


class EventsScreen(ManageScreen):
    """What could be better, of one kind or in one item, to decide about each."""

    LIST = EventList

    def __init__(self, tab: str, topic: QualityTopic | None = None, item: DSpaceObject | None = None):
        super().__init__(item or DSpaceObject(type="quality"), tab)
        self.topic = topic
        self.item = item

    def show_title(self) -> None:
        about = f"Waiting for a decision: {objects.title(self.item)}" if self.item else topic_name(self.topic.name)
        self.query_one("#form").border_title = Content(about)

    async def find(self) -> list[tuple[QualityTopic, list[QualityEvent]]]:
        client = self.client

        async def events_of(topic: QualityTopic) -> list[QualityEvent]:
            events = []
            async for event in client.iterate(await client.get_quality_events(topic, size=100)):
                events.append(event)
                if len(events) == MOST:
                    break
            return events

        async def topics_of(source: str) -> list[QualityTopic]:
            return await every(client, client.get_quality_topics(source, self.item, size=100))

        topics = [self.topic]
        if self.item:
            sources = await every(client, client.get_quality_sources(self.item, size=100))
            names = [source.id.partition(":")[0] for source in sources]
            topics = [topic for found in none_failed(await together(topics_of, names)) for topic in found]
        return list(zip(topics, none_failed(await together(events_of, topics)), strict=True))

    async def load(self) -> None:
        if (found := await self.fill(self.query_one("#form", FormList), self.find)) is not None:
            self.show_rows(list(self.rows_of(found)), "Nothing waits for a decision here.")

    def rows_of(self, found: list[tuple[QualityTopic, list[QualityEvent]]]) -> Iterable[Row]:
        for topic, events in found:
            if self.item:
                yield Row(topic_name(topic.name), is_heading=True)
            elif len(events) == MOST:
                yield Row(f"The first {MOST} of {topic.totalEvents:,}", is_heading=True)
            for event in events:
                title = gist(event) if self.item else objects.one_line(event.title)
                yield Row(
                    title or "Untitled",
                    source_name(event.source or "") if self.item else gist(event),
                    help=self.explain(event),
                    open=lambda event=event: self.run_worker(self.open(event), group="change"),
                )

    @staticmethod
    def explain(event: QualityEvent) -> str:
        """All that it says."""
        lines = [objects.one_line(event.title), f"{source_name(event.source or '')}: {topic_name(event.topic).lower()}"]
        if event.trust is not None and event.source != REQUESTS:
            lines.append(f"How sure it is: {event.trust:.0%}")
        if event.eventDate:
            lines.append(f"Since {event.eventDate.astimezone():%Y-%m-%d}")
        said = [
            f"{objects.readable(name)}\n{objects.clean(str(value)).strip()}" for name, value in event.message.items()
        ]
        return "\n\n".join(["\n".join(lines), *said])

    @property
    def decides(self) -> bool:
        session = self.app.session
        return session is not None and "administratorOf" in session.may

    async def open(self, event: QualityEvent) -> None:
        """What can be done about it."""
        client, project = self.client, None
        choices = {} if self.item else {"see": "See the item"}
        if event.source == REQUESTS and not self.decides:
            # The server only shows people their own requests
            choices["take back"] = "Take the request back"
        else:
            accept = TOPICS.get(event.topic, ("", "Accept it"))[1]
            if is_about_project(event):
                try:
                    project = await self.app.ask(client.get_quality_event_related_item, event)
                except ServerProblem as problem:
                    self.notify(str(problem), severity="error", markup=False)
                    return
                accept = (
                    f"Link the item to {objects.title(project)}"
                    if project
                    else "Create the project, and link the item to it"
                )
                choices |= {
                    "unlink" if project else "link": "Choose another project…"
                    if project
                    else "Choose a project that is here already…"
                }
            choices = {"accept": accept, **choices, "reject": "Reject it, because it is wrong", "ignore": "Ignore it"}
        self.app.push_screen(
            Choice(objects.one_line(event.title) or topic_name(event.topic), choices),
            lambda chosen: self.decide(event, chosen, project),
        )

    def decide(self, event: QualityEvent, chosen: str | None, project: DSpaceItem | None) -> None:
        client = self.client
        match chosen:
            case "accept" if event.topic == WITHDRAW:

                def answer(yes: bool | None) -> None:
                    if yes:
                        self.do("The item is out of the repository", event, QualityEventStatus.ACCEPTED)

                text = f"{objects.one_line(event.title)}\n\nNobody but administrators sees it any more. Its files stay."
                self.app.push_screen(Question("Withdraw this item", text, "Withdraw it", True), answer)
            case "accept":
                self.do("Done: the item has it now", event, QualityEventStatus.ACCEPTED)
            case "reject":
                self.do("It was rejected", event, QualityEventStatus.REJECTED)
            case "ignore":
                self.do("It was ignored", event, QualityEventStatus.DISCARDED)
            case "take back":
                self.change(client.delete_correction_request, event)
            case "see":
                self.run_worker(self.see(event), group="see")
            case "link" | "unlink":
                self.choose_project(event, project)

    def do(self, done: str, event: QualityEvent, status: QualityEventStatus) -> None:
        async def work() -> None:
            await attempt(self, self.client.decide_quality_event, event, status, done=done)
            self.action_reload()

        self.run_worker(work(), group="change")

    async def see(self, event: QualityEvent) -> None:
        try:
            item = await self.app.ask(self.client.get_quality_event_item, event)
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return
        if item:
            self.app.open_item(item)
        else:
            self.notify("The item is not in the repository any more.", severity="warning")

    def choose_project(self, event: QualityEvent, old: DSpaceItem | None) -> None:
        client = self.client

        async def find(text: str) -> list[DSpaceObject]:
            page = await client.search(text or None, configuration="project", dso_type="item", size=50)
            return [hit.object for hit in page.hits]

        async def link(project: DSpaceObject) -> None:
            if old:
                await client.unset_quality_event_related_item(event)
            await client.set_quality_event_related_item(event, project)

        async def work(project: DSpaceObject) -> None:
            if await attempt(self, link, project):
                # Now there is something to accept
                await self.open(event)

        def chosen(project: DSpaceObject | None) -> None:
            if project:
                self.run_worker(work(project), group="change")

        finder = Finder("Which project", "Type its name", find, lambda one: Content(objects.title(one)))
        self.app.push_screen(finder, chosen)


def ask_for(screen: ServerScreen, what: str, item: DSpaceObject) -> None:
    """Ask the managers to do something with an item that the person can't change."""

    async def send(reason: str) -> None:
        await screen.app.change(screen.client.request_correction, item, what, reason)

    def sent(done: bool | None) -> None:
        if done:
            screen.notify("Your request waits for the managers of the repository.")
            screen.action_reload()

    hint = f"{objects.title(item)}\n\nSay why. The managers of the repository read it, and decide."
    screen.app.push_screen(Writing(ASKS[what][1], hint, send), sent)
