"""What is not in the repository yet, whoever sent it: how long it waits, for whom, and what to do about it."""

import asyncio
import csv
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Iterable
from collections.abc import Sequence
from dataclasses import dataclass
from dataclasses import field
from datetime import UTC
from datetime import datetime
from pathlib import Path

from dspace import AsyncDSpaceClient
from dspace import ClaimedTask
from dspace import DSpaceEPerson
from dspace import DSpaceObject
from dspace import DSpaceSessionExpiredError
from dspace import EndpointGroup
from dspace import Facet
from dspace import FacetValue
from dspace import PoolTask
from dspace import SearchFilter
from dspace import SearchResults
from dspace import Submission
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.content import Content
from textual.widgets import Footer
from textual.widgets import Input
from textual.widgets import Static

from dspace_tui import objects
from dspace_tui.connection import LoginEnded
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.details import Details
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Finder
from dspace_tui.dialogs import Question
from dspace_tui.item import downloads_folder
from dspace_tui.item import free_path
from dspace_tui.review import ReviewScreen
from dspace_tui.search import SearchScreen
from dspace_tui.sections import Record
from dspace_tui.sections import Section
from dspace_tui.sections import pick
from dspace_tui.widgets import QUIET
from dspace_tui.widgets import FacetList
from dspace_tui.widgets import ResultList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

# The search of DSpace that has the submissions of everyone. Only administrators can use it
CONFIGURATION = "supervision"
# Its filter that tells the ones in the review from the ones not sent
STATE = "namedresourcetype"
# It isn't a filter of the server, which gets it as a part of the query
AGE = "waiting"
# From how many days, and until which day before that
AGES = {
    "More than a year": (365, None),
    "3 to 12 months": (90, 365),
    "1 to 3 months": (30, 90),
    "1 to 4 weeks": (7, 30),
    "Less than a week": (0, 7),
}
# The steps of the workflows that come with DSpace, and who does each of them
STEPS = {
    "reviewstep": ("Review", EndpointGroup.WORKFLOW_REVIEWER),
    "editstep": ("Edit", EndpointGroup.WORKFLOW_EDITOR),
    "finaleditstep": ("Final edit", EndpointGroup.WORKFLOW_FINALEDITOR),
}
COLUMNS = (
    "Title",
    "Waiting since",
    "Days",
    "State",
    "Step",
    "With",
    "Collection",
    "Submitter",
    "Email of the submitter",
    "Item",
)


def words_for(age: str) -> str:
    least, most = AGES[age]
    start = f"{{NOW-{most}DAYS" if most else "[*"
    return f"lastModified_dt:{start} TO {f'NOW-{least}DAYS' if least else '*'}]"


async def count(client: AsyncDSpaceClient, query: str | None, **asked) -> int:
    return (await client.search(query, configuration=CONFIGURATION, size=1, **asked)).page.totalElements


async def count_ages(client: AsyncDSpaceClient, query: str | None = None, **asked) -> dict[str, int]:
    """How many wait for how long."""
    words = [f"({query}) AND {words_for(age)}" if query else words_for(age) for age in AGES]
    counts = none_failed(await together(lambda one: count(client, one, **asked), words))
    return dict(zip(AGES, counts, strict=True))


@dataclass(frozen=True)
class Age:
    """How long something waits, or everything that does."""

    id: str


class Waiting(Section):
    """The submissions that are in the review, or that nobody finished."""

    name = "Waiting submissions"
    group = "content"
    one = "group"
    hint = "Type to narrow the list"
    creates = False
    deletes = False
    optional = True

    async def available(self, client: AsyncDSpaceClient) -> bool:
        # Before DSpace 7.5 the server doesn't have this search, and answers with the one for everything
        configuration = await client.get_search_configuration(configuration=CONFIGURATION)
        return STATE in {option.filter for option in configuration.filters}

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        total, ages = await asyncio.gather(count(client, None), count_ages(client))
        about = "In the review, and not sent yet"
        records = [Record(Age(""), "All that waits", about, f"{total:,}")] if total else []
        records += [
            Record(Age(age), age, "Since the last change", f"{found:,}", note_style=color_of(AGES[age][0]))
            for age, found in ages.items()
            if found
        ]
        return pick(records, text, page, size)

    def screen(self, record: Record, tab: str) -> ServerScreen:
        return WaitingScreen(tab, age=record.obj.id)


def color_of(days: int) -> str:
    """The old ones are the ones to look at."""
    return "$text-error" if days >= 365 else "$text-warning" if days >= 30 else "$text-secondary"


@dataclass(eq=False)
class Case:
    """A submission that waits, with what the server only says when it is asked for each one."""

    submission: Submission
    item: DSpaceObject
    # Whether the rest is known
    complete: bool = False
    step: str = ""
    claimed: list[tuple[ClaimedTask, DSpaceEPerson]] = field(default_factory=list)
    pool: list[PoolTask] = field(default_factory=list)
    collection: DSpaceObject | None = None
    submitter: DSpaceEPerson | None = None

    @property
    def uuid(self) -> str:
        return f"{self.submission.type} {self.submission.id}"

    @property
    def title(self) -> str:
        return objects.title(self.item)

    @property
    def in_review(self) -> bool:
        return self.submission.type == "workflowitem"

    @property
    def since(self) -> datetime | None:
        """The last change. DSpace doesn't say when each step started."""
        return self.item.lastModified

    @property
    def days(self) -> int:
        return max((datetime.now(UTC) - self.since).days, 0) if self.since else 0

    @property
    def age(self) -> str:
        return {0: "today", 1: "1 day"}.get(self.days, f"{self.days:,} days") if self.since else ""

    @property
    def state(self) -> str:
        return "In the review" if self.in_review else "Not sent"

    @property
    def step_name(self) -> str:
        return STEPS[self.step][0] if self.step in STEPS else objects.readable(self.step)

    @property
    def with_whom(self) -> str:
        if self.claimed:
            return ", ".join(name_of(person) for _, person in self.claimed)
        return "Nobody" if self.pool else ""

    @property
    def status(self) -> tuple[str, str]:
        """What is said of it in a list, and in which color."""
        if not self.in_review:
            return "○ Not sent", "$foreground 60%"
        if not self.complete:
            return "◔ In the review", "$text-secondary"
        step = self.step_name or "In the review"
        if self.claimed:
            return f"● {step}: {self.with_whom}", "$text-secondary"
        return f"○ {step}: nobody took it", "$text-warning"


def name_of(person: DSpaceEPerson | None) -> str:
    if person is None:
        return ""
    names = objects.first(person, "eperson.firstname"), objects.first(person, "eperson.lastname")
    return " ".join(name for name in names if name) or objects.one_line(person.email or person.name)


async def read_case(client: AsyncDSpaceClient, submission: Submission) -> Case:
    return Case(submission, await client.get_submission_item(submission))


async def complete(client: AsyncDSpaceClient, case: Case) -> None:
    """Ask for the rest of what there is to know. What can't be read stays empty."""

    async def claimed() -> list[tuple[ClaimedTask, DSpaceEPerson]]:
        tasks = await every(client, client.get_item_claimed_tasks(case.item))
        return [(task, await client.get_task_owner(task)) for task in tasks]

    async def step() -> str:
        return (await client.get_workflow_item_step(case.submission)).id

    parts = {
        "collection": client.get_submission_collection(case.submission),
        "submitter": client.get_submission_submitter(case.submission),
    }
    if case.in_review:
        parts |= {
            "step": step(),
            "claimed": claimed(),
            "pool": every(client, client.get_item_pool_tasks(case.item)),
        }
    answers = await asyncio.gather(*parts.values(), return_exceptions=True)
    for name, answer in zip(parts, answers, strict=True):
        if isinstance(answer, DSpaceSessionExpiredError):
            raise answer
        if not isinstance(answer, Exception):
            setattr(case, name, answer)
    case.complete = True


# Doing something about them


async def give_back(client: AsyncDSpaceClient, case: Case) -> None:
    """Take a review from who has it, for the others to do it."""
    for task, _ in case.claimed:
        await client.return_task(task)


async def send_back(client: AsyncDSpaceClient, case: Case) -> None:
    await client.return_to_submitter(case.submission)


async def delete(client: AsyncDSpaceClient, case: Case) -> None:
    if case.in_review:
        await client.delete_workflow_item(case.submission)
    else:
        await client.delete_submission(case.submission)


async def can_act_as(client: AsyncDSpaceClient, someone: DSpaceObject, user: str) -> bool:
    """Whether the server lets the user do things as someone else."""
    return (await client.get_authorizations(someone, user, "loginOnBehalfOf")).page.totalElements > 0


async def give_to(client: AsyncDSpaceClient, case: Case, person: DSpaceEPerson, user: str) -> None:
    """Make a review the one of a person, as if they had taken it."""
    if any(owner.uuid == person.uuid for _, owner in case.claimed):
        return
    if person.uuid != user and not await can_act_as(client, person, user):
        raise ServerProblem(f"The server doesn't let anyone act as {name_of(person)}.")
    await give_back(client, case)
    pool = await every(client, client.get_item_pool_tasks(case.item))
    if not pool:
        raise ServerProblem("There is nothing to take in this step.")
    if person.uuid == user:
        await client.claim_task(pool[0])
        return
    async with client.acting_as(person):
        await client.claim_task(pool[0])


async def members(client: AsyncDSpaceClient, group: DSpaceObject, seen: set[str]) -> list[DSpaceEPerson]:
    """Who is in a group, also through other groups."""
    if group.uuid in seen:
        return []
    seen.add(group.uuid)
    people, groups = await asyncio.gather(
        every(client, client.get_group_members(group, size=100)), every(client, client.get_subgroups(group, size=100))
    )
    for one in groups:
        people += await members(client, one, seen)
    return people


async def reviewers(client: AsyncDSpaceClient, case: Case) -> dict[str, DSpaceEPerson]:
    """Who can do the step where a submission is."""
    people: list[DSpaceEPerson] = []
    if case.pool:
        for task in case.pool:
            if group := await client.get_task_group(task):
                people += await members(client, group, set())
            elif person := await client.get_task_eperson(task):
                people.append(person)
    elif case.step in STEPS and case.collection:
        if group := await client.get_collection_role(case.collection, STEPS[case.step][1]):
            people = await members(client, group, set())
    return {person.uuid: person for person in people}


class CaseList(ResultList):
    """What waits, two lines each, with a mark on the ones to do something about."""

    BINDINGS = [
        Binding("enter", "select", "Open"),
        Binding("space", "screen.mark", "Mark"),
        Binding("n,right", "turn(1)", "Next", show=False),
        Binding("p,left", "turn(-1)", "Previous", show=False),
    ]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.marked: dict[str, Case] = {}

    def two_lines(self, item: Case, width: int) -> Content:
        is_marked = item.uuid in self.marked
        mark = ("✓ ", "bold $text-success") if is_marked else ""
        title = Content.assemble(mark, (item.title, "bold"))
        title = title.truncate(width - len(item.age) - 1, ellipsis=True, pad=True)
        about = " · ".join(name for name in (named(item.collection), name_of(item.submitter)) if name)
        second = Content.assemble(item.status, "  " if about else "", (about, "$foreground 60%"))
        return Content.assemble(
            title, " ", (item.age, color_of(item.days)), "\n", second.truncate(width, ellipsis=True)
        )


def named(obj: DSpaceObject | None) -> str:
    return objects.title(obj) if obj else ""


class WaitingScreen(SearchScreen):
    """What waits, with how long, in which state and from whom at the left side."""

    AUTO_FOCUS = "#results"
    BINDINGS = [
        Binding("escape", "dismiss", "Back"),
        Binding("e", "manage", "Manage"),
        Binding("a", "mark_all", "Mark all"),
        Binding("f", "query", "Find"),
        Binding("d", "save", "Save list"),
        # The orders of the server have nothing about the time
        Binding("s", "sort", show=False),
        *QUIET,
    ]

    def __init__(self, tab: str, age: str = "", scope: DSpaceObject | None = None):
        super().__init__()
        self.tab = tab
        self.heading = "Waiting submissions"
        self.configuration = CONFIGURATION
        self.scope = scope
        self.filters = [(SearchFilter(name=AGE, value=age), age)] if age else []
        self.cases: list[Case] = []

    def compose(self) -> ComposeResult:
        yield TopBar(self.tab)
        yield Input(placeholder="Search by title, author or any word", id="query", classes="box")
        with Horizontal():
            yield FacetList(id="filters", classes="box side")
            yield CaseList(id="results", classes="box")
            with Vertical(id="case"):
                yield Static(id="place", classes="box", markup=False)
                yield Details(id="preview", classes="box")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#place").border_title = "Where it is"

    @property
    def results(self) -> CaseList:
        return self.query_one("#results", CaseList)

    # Finding them

    async def configure(self) -> None:
        """The configuration is always the same."""

    def asked(self) -> dict:
        ages = [words_for(one.value) for one, _ in self.filters if one.name == AGE]
        words = [some for some in (self.query_one("#query", Input).value.strip(), *ages) if some]
        return {
            "query": " AND ".join(f"({some})" for some in words) or None,
            "scope": self.scope,
            "filters": [one for one, _ in self.filters if one.name != AGE],
            "configuration": self.configuration,
        }

    async def find_items(self, page: int) -> SearchResults:
        client, asked = self.client, self.asked()
        rest = {name: asked[name] for name in ("scope", "filters")}
        words = self.query_one("#query", Input).value.strip() or None
        found, ages = await asyncio.gather(
            client.search(page=page, size=self.SIZE, sort=self.sort, **asked), count_ages(client, words, **rest)
        )
        if any(not hasattr(hit.object, "sections") for hit in found.hits):
            raise ServerProblem("This version of DSpace has no list of what waits.")
        read = await together(lambda hit: read_case(client, hit.object), found.hits)
        # One that somebody finished just now is not a reason to show none
        self.cases = [case for case in read if isinstance(case, Case)]
        if read and not self.cases:
            raise read[0]
        self.cases.sort(key=lambda case: -case.days)
        values = [FacetValue(label=age, count=many) for age, many in ages.items() if many]
        found.facets.insert(0, Facet(name=AGE, values=values))
        return found

    def shown(self, found: SearchResults) -> Sequence[Case]:
        return self.cases

    async def search(self, page: int = 0, focus: bool = False) -> None:
        await super().search(page, focus)
        self.start(self.load_rest(list(self.cases)), "rest")

    async def load_rest(self, cases: Iterable[Case]) -> None:
        """Ask for what the search doesn't say, and show each one when it comes."""

        async def load(case: Case) -> None:
            await self.app.ask(complete, self.client, case)
            if case in self.results.items:
                self.results.draw_again()
                if case is self.current:
                    self.show_preview(case)

        await together(load, [case for case in cases if not case.complete])

    def narrow(self, search_filter: SearchFilter, label: str) -> None:
        if search_filter.name == AGE:
            # Nothing waits for two of them
            self.filters = [one for one in self.filters if one[0].name != AGE]
            label = search_filter.value
        super().narrow(search_filter, label)

    def action_query(self) -> None:
        self.query_one("#query").focus()

    # The one with the cursor

    @property
    def current(self) -> Case | None:
        widget = self.results
        return widget.items[widget.highlighted] if widget.items and widget.highlighted is not None else None

    def show_preview(self, case: Case | None) -> None:
        super().show_preview(case.item if case else None)
        self.refresh_bindings()
        lines = []
        if case:
            email = objects.one_line(case.submitter.email) if case.submitter else ""
            lines = [
                ("State", case.state),
                ("Step", case.step_name),
                ("With", case.with_whom),
                ("Last change", f"{case.since.astimezone():%Y-%m-%d}, {case.age}" if case.since else ""),
                ("Collection", named(case.collection)),
                ("Submitter", " ".join(filter(None, (name_of(case.submitter), f"<{email}>" if email else "")))),
            ]
        text = [Content.assemble((f"{name}  ", "$foreground 60%"), value) for name, value in lines if value]
        self.query_one("#place", Static).update(Content("\n").join(text))

    def open(self, case: Case) -> None:
        self.app.push_screen(ReviewScreen(case.submission, None, tab=self.tab))

    # Choosing some

    @property
    def chosen(self) -> list[Case]:
        """The ones with a mark, or the one with the cursor when there are none."""
        return list(self.results.marked.values()) or [case for case in (self.current,) if case]

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in ("mark_all", "manage", "save") and self.is_mounted:
            return bool(self.results.items)
        return True

    def action_mark(self) -> None:
        widget, case = self.results, self.current
        if case is None:
            return
        if widget.marked.pop(case.uuid, None) is None:
            widget.marked[case.uuid] = case
        self.show_marks()
        widget.action_cursor_down()

    def action_mark_all(self) -> None:
        """All of this page, or none of it when all are marked already."""
        widget = self.results
        page = {case.uuid: case for case in widget.items}
        if page.keys() <= widget.marked.keys():
            widget.marked = {uuid: case for uuid, case in widget.marked.items() if uuid not in page}
        else:
            widget.marked |= page
        self.show_marks()

    def show_marks(self) -> None:
        many = len(self.results.marked)
        self.results.border_title = Content(f"{self.heading} · {many:,} marked" if many else self.heading)
        self.results.draw_again()

    # Doing something about them

    def action_manage(self) -> None:
        self.start(self.choose_action(self.chosen), "manage")

    async def choose_action(self, cases: list[Case]) -> None:
        client, user = self.client, self.app.session.user
        try:
            await self.app.ask(self.read_rest, cases)
            site = (await self.app.ask(client.get_sites)).objects[0]
            acts = await self.app.ask(can_act_as, client, site, user)
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return
        reviewed = [case for case in cases if case.in_review]
        taken = [case for case in reviewed if case.claimed]
        choices = {}
        if taken:
            choices["give back"] = "Return to the other reviewers" + how_many(taken, cases)
        if reviewed:
            choices["give"] = ("Give to a reviewer…" if acts else "Take for yourself") + how_many(reviewed, cases)
            choices["send back"] = "Send back to the submitter…" + how_many(reviewed, cases)
        choices["delete"] = "Delete…"
        title = cases[0].title if len(cases) == 1 else f"{len(cases):,} submissions"

        def do(chosen: str | None) -> None:
            match chosen:
                case "give back":
                    self.do(taken, give_back, "Back to the reviewers")
                case "give":
                    self.start(self.choose_reviewer(reviewed, anyone=acts), "manage")
                case "send back":
                    self.ask_first(reviewed, "Send back to the submitter", SENT_BACK, "Send it back", send_back)
                case "delete":
                    self.ask_first(cases, "Delete submissions", DELETED, "Delete it", delete)

        self.app.push_screen(Choice(title, choices), do)

    async def read_rest(self, cases: Iterable[Case]) -> None:
        none_failed(await together(lambda case: complete(self.client, case), cases))

    def ask_first(
        self,
        cases: list[Case],
        title: str,
        about: str,
        yes: str,
        function: Callable[[AsyncDSpaceClient, Case], Awaitable[None]],
    ) -> None:
        names = [case.title for case in cases[:MOST_NAMES]]
        if len(cases) > MOST_NAMES:
            names.append(f"and {len(cases) - MOST_NAMES:,} more")
        text = "\n".join(names) + f"\n\n{about}"
        done = "Deleted" if function is delete else "Sent back"
        self.app.push_screen(
            Question(title, text, yes, loses_something=True),
            lambda sure: self.do(cases, function, done) if sure else None,
        )

    async def choose_reviewer(self, cases: list[Case], anyone: bool) -> None:
        """Only someone who can do the step of all of them. It can be only the user, on servers that allow no more."""
        try:
            found = await self.app.ask(self.find_reviewers, cases)
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return
        if not anyone:
            found = [person for person in found if person.uuid == self.app.session.user]
        if not found:
            who = "Nobody is" if anyone else "You are not"
            self.notify(f"{who} a reviewer in this step of the collection.", severity="warning")
            return
        if not anyone:
            self.give(cases, found[0])
            return

        async def find(text: str) -> list[DSpaceEPerson]:
            return [person for person in found if text.lower() in f"{name_of(person)} {person.email}".lower()]

        def label(person: DSpaceEPerson) -> Content:
            return Content.assemble(name_of(person), (f"  {objects.one_line(person.email)}", "$foreground 60%"))

        def chosen(person: DSpaceEPerson | None) -> None:
            if person:
                self.give(cases, person)

        self.app.push_screen(Finder("Give to", "Type a name or an email", find, label), chosen)

    async def find_reviewers(self, cases: list[Case]) -> list[DSpaceEPerson]:
        groups = none_failed(await together(lambda case: reviewers(self.client, case), cases))
        common = set.intersection(*(set(group) for group in groups))
        return sorted((groups[0][uuid] for uuid in common), key=lambda person: name_of(person).lower())

    def give(self, cases: list[Case], person: DSpaceEPerson) -> None:
        user = self.app.session.user
        self.do(cases, lambda client, case: give_to(client, case, person, user), f"Given to {name_of(person)}")

    def do(self, cases: list[Case], function: Callable[[AsyncDSpaceClient, Case], Awaitable[None]], done: str) -> None:
        self.run_worker(self.do_all(cases, function, done), group="change")

    async def do_all(
        self, cases: list[Case], function: Callable[[AsyncDSpaceClient, Case], Awaitable[None]], done: str
    ) -> None:
        """One at a time, so that it can stop when something is wrong with the server or with the login."""
        widget, good, bad = self.results, 0, []
        for number, case in enumerate(cases, 1):
            if len(cases) > 1:
                widget.border_subtitle = f"{number:,} of {len(cases):,}"
            try:
                await self.app.change(function, self.client, case)
            except LoginEnded:
                bad.append("Your login ran out.")
                break
            except ServerProblem as problem:
                bad.append(f"{case.title}: {problem}")
            else:
                good += 1
                widget.marked.pop(case.uuid, None)
        if good:
            self.notify(f"{good:,} of {len(cases):,}" if len(cases) > 1 else cases[0].title, title=done, markup=False)
        if bad:
            # The marks of these stay
            text = "\n".join(bad[:3]) + (f"\nand {len(bad) - 3:,} more" if len(bad) > 3 else "")
            self.notify(text, title="Not done", severity="error", markup=False)
        self.show_marks()
        self.action_reload()

    # Taking the list somewhere else

    def action_save(self) -> None:
        self.start(self.save(), "save")

    async def save(self) -> None:
        """Everything that the filters let in, or only the marked ones, in a file for a spreadsheet."""
        client, asked, widget = self.client, self.asked(), self.results
        cases = list(widget.marked.values())
        before = widget.border_subtitle

        async def read(submission: Submission) -> Case:
            case = await read_case(client, submission)
            await complete(client, case)
            return case

        async def find() -> list[Case]:
            if cases:
                await self.read_rest(case for case in cases if not case.complete)
                return cases
            found, page, pages = [], 0, 1
            while page < pages:
                answer = await client.search(page=page, size=100, sort="dc.title,asc", **asked)
                page, pages = page + 1, answer.page.totalPages
                read_now = await together(read, [hit.object for hit in answer.hits])
                found += [case for case in read_now if isinstance(case, Case)]
                widget.border_subtitle = f"Saving: {len(found):,} of {answer.page.totalElements:,}"
            return found

        try:
            found = await self.app.ask(find)
            path = write_list(downloads_folder(), sorted(found, key=lambda case: -case.days))
        except (ServerProblem, OSError) as problem:
            self.notify(str(problem), title="Not saved", severity="error", markup=False)
        else:
            self.notify(str(path), title=f"Saved {len(found):,} submissions", markup=False)
        finally:
            widget.border_subtitle = before


# How many titles a question shows
MOST_NAMES = 10
SENT_BACK = "What the reviewers changed stays. The submitter finds it in their unfinished submissions."
DELETED = "Their files are deleted too, and there is no way to get them back."


def how_many(some: list[Case], cases: list[Case]) -> str:
    """For when an action is not for all of the chosen ones."""
    return f" ({len(some):,} of {len(cases):,})" if len(some) < len(cases) else ""


def plain(text: str) -> str:
    """A title that starts like a formula would be one in a spreadsheet."""
    return f"'{text}" if text.startswith(("=", "+", "-", "@")) else text


def write_list(folder: Path, cases: Iterable[Case]) -> Path:
    path = free_path(folder, "waiting-submissions.csv")
    # With the mark that Excel needs to read the accents
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        rows = csv.writer(file)
        rows.writerow(COLUMNS)
        for case in cases:
            row = (
                case.title,
                f"{case.since.astimezone():%Y-%m-%d}" if case.since else "",
                str(case.days),
                case.state,
                case.step_name,
                case.with_whom,
                named(case.collection),
                name_of(case.submitter),
                objects.one_line(case.submitter.email) if case.submitter else "",
                case.item.uuid or "",
            )
            rows.writerow(plain(cell) for cell in row)
    return path
