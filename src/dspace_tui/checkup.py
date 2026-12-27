"""What is missing or wrong in the metadata of many items, and how to correct it."""

from collections import Counter
from collections.abc import Callable
from collections.abc import Iterable
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceObject
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import VerticalScroll
from textual.content import Content
from textual.widgets import Footer
from textual.widgets import Static
from textual.widgets import TextArea

from dspace_tui import objects
from dspace_tui.changes import Change
from dspace_tui.changes import Edit
from dspace_tui.changes import History
from dspace_tui.changes import apply
from dspace_tui.changes import undo
from dspace_tui.checks import ABOUT
from dspace_tui.checks import CHECKS
from dspace_tui.checks import Problem
from dspace_tui.checks import find_problems
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.dialogs import Editor
from dspace_tui.dialogs import Question
from dspace_tui.entities import Group
from dspace_tui.home import wrong_dates
from dspace_tui.joining import REPLACED
from dspace_tui.manage import ManageList
from dspace_tui.manage import ManageScreen
from dspace_tui.manage import do_each
from dspace_tui.motion import meter
from dspace_tui.repeated import SAID
from dspace_tui.repeated import RepeatedScreen
from dspace_tui.repeated import undo_joining
from dspace_tui.rows import FormList
from dspace_tui.rows import Row
from dspace_tui.same import Different
from dspace_tui.same import Sketch
from dspace_tui.same import find_groups
from dspace_tui.same import sketch
from dspace_tui.search import RelatedScreen
from dspace_tui.sections import Record
from dspace_tui.sections import Section
from dspace_tui.sections import pick
from dspace_tui.sheet import write_sheet
from dspace_tui.widgets import QUIET
from dspace_tui.widgets import MarkList
from dspace_tui.widgets import ResultList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

# The search that also has the items that readers don't find
CONFIGURATION = "administrativeView"
# People, projects and the others have their own fields, and no abstract to miss
NOT_DOCUMENTS = ("Person", "OrgUnit", "Project", "Journal", "JournalVolume", "JournalIssue")
DOCUMENTS = f"*:* AND -withdrawn:true AND -search.entitytype:({' OR '.join(NOT_DOCUMENTS)})"
# What the server counts by itself, by any of the fields where it can be
MISSING = {
    "A title": ("dc.title",),
    "An author": ("dc.contributor.author", "dc.creator"),
    "A date of issue": ("dc.date.issued",),
    "A type": ("dc.type",),
    "A subject": ("dc.subject",),
    "An abstract": ("dc.description.abstract",),
    "A language": ("dc.language.iso", "dc.language"),
    "A license or rights": ("dc.rights", "dc.rights.uri", "dc.rights.license"),
}
FILE = "A file"
REPEATED_ITEMS = "Items that may be the same"
UNREADABLE = "Dates out of the search"
PER_PAGE = 100
# How many titles a question shows
MOST_LINES = 8


def words_without(*fields: str) -> str:
    return " AND ".join([DOCUMENTS, *(f"-{field}:[* TO *]" for field in fields)])


QUERIES = {name: words_without(*fields) for name, fields in MISSING.items()} | {
    FILE: f"{DOCUMENTS} AND has_content_in_original_bundle:false",
    UNREADABLE: f"{DOCUMENTS} AND ({wrong_dates('dateIssued')})",
}


class Checkup:
    """What was found in the items that were read until now. It stays when the person goes somewhere else."""

    def __init__(self, scope: DSpaceObject | None):
        self.scope = scope
        # The next page to read, and how many items there are
        self.page = 0
        self.total = 0
        self.is_complete = False
        self.read: set[str] = set()
        # The problems of each check, by their ids
        self.problems: dict[str, dict[str, Problem]] = {name: {} for name in ABOUT}
        # What tells whether two of the items are the same one
        self.sketches: dict[str, Sketch] = {}
        # In how many items each field is
        self.fields: Counter[str] = Counter()

    def is_about(self, scope: DSpaceObject | None) -> bool:
        return (self.scope.uuid if self.scope else None) == (scope.uuid if scope else None)

    async def read_more(self, client: AsyncDSpaceClient) -> None:
        """Read a page of items."""
        # From the first one, so that the ones that come meanwhile are in the last page
        found = await client.search(
            "-withdrawn:true",
            "item",
            self.scope,
            configuration=CONFIGURATION,
            page=self.page,
            size=PER_PAGE,
            sort="dc.date.accessioned,asc",
        )
        for hit in found.hits:
            self.add(hit.object)
        self.page += 1
        self.total = found.page.totalElements
        self.is_complete = self.page >= found.page.totalPages

    def add(self, item: DSpaceObject) -> None:
        """Look for problems in an item, which can be there from before."""
        if item.uuid in self.read:
            self.forget(item.uuid)
        else:
            self.fields.update((item.metadata or {}).keys())
        self.read.add(item.uuid)
        # One that says which item is in its place is not a surprise
        if not objects.first(item, REPLACED):
            self.sketches[item.uuid] = sketch(item)
        for name, problem in find_problems(item):
            self.problems[name][problem.uuid] = problem

    def forget(self, item: str) -> None:
        """The item is not there any more, or it is another one now."""
        self.read.discard(item)
        self.sketches.pop(item, None)
        for some in self.problems.values():
            for uuid in [uuid for uuid, one in some.items() if one.item.uuid == item]:
                del some[uuid]


async def count(client: AsyncDSpaceClient, query: str, scope: DSpaceObject | None) -> int:
    return (await client.search(query, "item", scope, configuration=CONFIGURATION, size=1)).page.totalElements


class Checkups(Section):
    """What each community has to correct, or everything."""

    name = "Metadata check-up"
    group = "content"
    one = "check-up"
    hint = "Type the name of a community"
    creates = False
    deletes = False

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        found = [community async for community in client.iterate(await client.get_top_communities(size=100))]
        whole = Record(
            DSpaceObject(type="site", id=""), "The whole repository", "What is missing or wrong in the items"
        )
        records = [
            Record(one, objects.title(one), "Community", f"{one.archivedItemsCount:,}" * (one.archivedItemsCount >= 0))
            for one in found
        ]
        return pick([whole, *records], text, page, size)

    def screen(self, record: Record, tab: str) -> ServerScreen:
        return CheckupScreen(None if record.obj.type == "site" else record.obj, tab)


class CheckList(ManageList):
    """What to look at, with how much of the items has it."""

    BINDINGS = [Binding("enter", "select", "Open")]
    LABEL = 40
    SHARE = 0.5

    def __init__(self, **kwargs: Any):
        super().__init__(**kwargs)
        # From 0 to 1, by the names of the rows
        self.parts: dict[str, float] = {}

    def line(self, row: Row, room: int, first: bool) -> Content:
        if row.is_heading:
            return super().line(row, room, first)
        width = min(self.LABEL, int(room * self.SHARE))
        has_part = row.label in self.parts
        label = Content.styled(row.label, "" if has_part else "$text-accent")
        label = label.truncate(width, ellipsis=True, pad=True)
        if not has_part:
            return Content.assemble(label, "  ", (row.value, "$foreground 60%"))
        return Content.assemble(label, "  ", meter(self, self.parts[row.label], 10), "  ", row.value)


class FoundScreen(RelatedScreen):
    """The items that have a problem which only the search knows."""

    def __init__(self, name: str, words: str, about: str, scope: DSpaceObject | None, tab: str):
        super().__init__(Group(name, 0, [], words), about, tab)
        self.configuration = CONFIGURATION
        self.scope = scope

    async def configure(self) -> None:
        """The configuration is always the same."""


class CheckupScreen(ManageScreen):
    """What is missing, what is wrong, and the changes that can be undone."""

    LIST = CheckList
    BINDINGS = [Binding("p", "pause", "Pause")]

    def __init__(self, scope: DSpaceObject | None, tab: str):
        super().__init__(scope or DSpaceObject(type="site"), tab)
        self.scope = scope
        # What the server counted
        self.counts: dict[str, int] = {}
        self.total = 0
        self.is_reading = False
        self.is_undoing = False

    @property
    def checkup(self) -> Checkup:
        """The one that is there already, when it is about the same."""
        if self.app.checkup is None or not self.app.checkup.is_about(self.scope):
            self.app.checkup = Checkup(self.scope)
        return self.app.checkup

    def show_title(self) -> None:
        about = objects.title(self.scope) if self.scope else "The whole repository"
        self.query_one("#form").border_title = Content(f"Metadata check-up · {about}")

    async def load(self) -> None:
        async def find() -> list[int]:
            return none_failed(await together(lambda query: count(self.client, query, self.scope), queries))

        queries = [DOCUMENTS, *QUERIES.values()]
        found = await self.fill(self.query_one("#form", FormList), find)
        if found is not None:
            self.total, *counts = found
            self.counts = dict(zip(QUERIES, counts, strict=True))
            self.show()

    def show(self) -> None:
        """Draw it with what there is now."""
        widget = self.query_one("#form", CheckList)
        if not self.counts:
            return
        widget.parts = {name: number / self.total for name, number in self.counts.items() if self.total}
        rows = [Row(f"Items without… · {self.total:,} in all", is_heading=True)]
        rows += [self.missing_row(name) for name in (*MISSING, FILE)]
        rows += [Row("In what they say", is_heading=True), self.missing_row(UNREADABLE), self.reading_row()]
        rows += self.found_rows(widget)
        if histories := History.all_of(self.client.api_info.dspaceServer):
            rows.append(Row("Changes that you made from this computer", is_heading=True))
            rows += [self.undo_row(history) for history in histories[:10]]
        self.show_rows(rows)

    def missing_row(self, name: str) -> Row:
        number = self.counts[name]
        fields = " or ".join(MISSING.get(name, ()))
        about = {
            FILE: "The items without a file to download.",
            UNREADABLE: "The date of issue is there, but the server doesn't understand it, or the year can't be right. "
            "These items are not in the dates of the search. Read the items to have suggestions for them.",
        }.get(name, f"The items that have no {fields}.")
        share = f"{number / self.total:.0%} of the {self.total:,} items." if self.total else ""
        return Row(
            name,
            f"{number:,}",
            help=f"{about}\n\n{share}\n\n{'Press enter to see them.' if number else ''}".strip(),
            open=(lambda: self.open_found(name)) if number else None,
        )

    def open_found(self, name: str) -> None:
        about = objects.title(self.scope) if self.scope else "The whole repository"
        title = name if name == UNREADABLE else f"Without {name[0].lower()}{name[1:]}"
        self.app.push_screen(FoundScreen(title, QUERIES[name], about, self.scope, self.tab), self.come_back)

    # Reading the items

    def reading_row(self) -> Row:
        checkup, widget = self.checkup, self.query_one("#form", CheckList)
        numbers = f"{len(checkup.read):,} of {checkup.total:,}"
        about = (
            "The server can't look for extra spaces, repeated values or wrong numbers. This reads every item, 100 at a "
            "time, which takes some minutes in a large repository. It only reads, and you can pause it with p."
        )
        if self.is_reading or (checkup.read and not checkup.is_complete):
            label = "Reading the items" if self.is_reading else "Go on reading the items"
            widget.parts[label] = len(checkup.read) / max(checkup.total, 1)
            return Row(label, numbers, help=about, open=None if self.is_reading else self.start_reading)
        if checkup.is_complete:
            return Row("Read the items again", f"{len(checkup.read):,} read", help=about, open=self.read_again)
        return Row("Read the items to find more", "Press enter", help=about, open=self.start_reading)

    def read_again(self) -> None:
        self.app.checkup = None
        self.start_reading()

    def start_reading(self) -> None:
        self.is_reading = True
        self.show()
        self.refresh_bindings()
        self.start(self.read(), "read")

    async def read(self) -> None:
        checkup = self.checkup
        try:
            while not checkup.is_complete:
                await self.app.ask(checkup.read_more, self.client)
                self.show()
        except ServerProblem as problem:
            self.notify(str(problem), title="It stopped here", severity="error", markup=False)
        finally:
            self.is_reading = False
        self.show()
        self.refresh_bindings()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "pause":
            return self.is_reading or self.is_undoing
        return super().check_action(action, parameters)

    def action_pause(self) -> None:
        self.is_undoing = False
        if self.is_reading:
            self.is_reading = False
            self.workers.cancel_group(self, "read")
            self.show()
        self.refresh_bindings()

    def found_rows(self, widget: CheckList) -> Iterable[Row]:
        checkup = self.checkup
        if not checkup.read:
            return
        for name, about in ABOUT.items():
            found = checkup.problems[name]
            items = len({one.item.uuid for one in found.values()})
            widget.parts[name] = items / len(checkup.read)
            yield Row(
                name,
                f"{len(found):,}" + (f" in {items:,} item{'s' * (items > 1)}" if found else ""),
                help=f"{about}\n\n{'Press enter to see them, with what they should be.' if found else ''}".strip(),
                open=(lambda name=name: self.open_problems(name)) if found else None,
            )
        groups = find_groups(checkup.sketches.values(), Different(self.client.api_info.dspaceServer).pairs)
        many = sum(len(group.items) for group in groups)
        widget.parts[REPEATED_ITEMS] = many / len(checkup.read)
        yield Row(
            REPEATED_ITEMS,
            f"{len(groups):,} group{'s' * (len(groups) > 1)} with {many:,} items" if groups else "0",
            help="Items with the same DOI, or with the same title, author and year. Press enter to compare them, and "
            "to make one item of each group.",
            open=(lambda: self.app.push_screen(RepeatedScreen(checkup, self.tab), self.come_back)) if groups else None,
        )
        yield Row(
            "How much each field is used",
            f"{len(checkup.fields):,} fields",
            help="Each field of the items that were read, with how many of them have it.",
            open=lambda: self.app.push_screen(FieldsScreen(self.checkup, self.tab)),
        )

    def open_problems(self, name: str) -> None:
        self.app.push_screen(ProblemsScreen(name, self.checkup, self.tab), self.come_back)

    def come_back(self, _: None) -> None:
        self.action_reload()

    # Going back

    def undo_row(self, history: History) -> Row:
        when = f"{datetime.fromisoformat(history.when):%Y-%m-%d %H:%M}"
        if history.steps:
            lines = [f"{SAID[step['step']]}: {step['title']}" for step in history.steps.values()]
            return Row(
                f"{when} · {history.what}",
                f"{len(lines):,} step{'s' * (len(lines) > 1)}",
                help="Press enter to undo it.\n\n" + "\n".join(some_of(lines)),
                open=lambda: self.ask_undo_steps(history),
            )
        many = len(history.edits)
        lines = [f"{edit.title}\n{summary(edit)}" for edit in list(history.edits.values())[:MOST_LINES]]
        return Row(
            f"{when} · {history.what}",
            f"{many:,} item{'s' * (many > 1)}",
            help="Press enter to put back what they had.\n\n" + "\n\n".join(lines),
            open=lambda: self.ask_undo(history),
        )

    def ask_undo(self, history: History) -> None:
        edits = list(history.edits.values())
        text = "\n".join(some_of([edit.title for edit in edits]))
        text += "\n\nThese items get back what they had. The ones that somebody changed after stay as they are."
        self.app.push_screen(
            Question("Undo this change", text, "Undo it"),
            lambda sure: self.run_worker(self.undo_all(history, edits), group="change") if sure else None,
        )

    def ask_undo_steps(self, history: History) -> None:
        text = f"{history.what}\n\nEach item gets back what it had, and readers find again what was withdrawn."
        self.app.push_screen(
            Question("Undo this change", text, "Undo it"),
            lambda sure: self.run_worker(self.undo_steps(history), group="change") if sure else None,
        )

    async def undo_steps(self, history: History) -> None:
        """From the last one, because each step only makes sense after the one before it."""
        items = {step["item"] for step in history.steps.values()}
        self.is_undoing = True
        self.refresh_bindings()
        await undo_joining(self, self.query_one("#form"), history, lambda: self.is_undoing)
        self.is_undoing = False
        for uuid in items if self.checkup.read else ():
            self.checkup.forget(uuid)
            try:
                item = await self.app.ask(self.client.get_item, uuid)
            except ServerProblem as problem:
                self.notify(str(problem), severity="error", markup=False)
                break
            if not item.withdrawn:
                self.checkup.add(item)
        self.action_reload()

    async def undo_all(self, history: History, edits: list[Edit]) -> None:
        async def do(edit: Edit) -> None:
            item = await undo(self.client, history, edit)
            if item.uuid in self.checkup.read:
                self.checkup.add(item)

        self.is_undoing = True
        self.refresh_bindings()
        widget = self.query_one("#form")
        await do_each(self, widget, edits, do, "Undone", lambda: self.is_undoing)
        self.is_undoing = False
        history.forget_if_empty()
        widget.border_subtitle = ""
        self.action_reload()


def some_of(lines: Sequence[str]) -> list[str]:
    """The first ones, and how many more there are."""
    return [*lines[:MOST_LINES], *([f"and {len(lines) - MOST_LINES:,} more"] if len(lines) > MOST_LINES else [])]


def summary(edit: Edit) -> str:
    """What was done in an item, with only the part of the long texts that changed."""
    lines = []
    for one in edit.changes:
        old, new = excerpt(seen(one.old.value), seen(one.new), 60)
        lines.append(f"{one.field}: {old[:60]} → {new[:60]}")
    return "\n".join(lines)


class FieldsScreen(ManageScreen):
    """How many of the items have each field."""

    LIST = CheckList
    BINDINGS = [Binding("d", "save", "Save list")]

    def __init__(self, checkup: Checkup, tab: str):
        super().__init__(DSpaceObject(type="fields"), tab)
        self.checkup = checkup

    def show_title(self) -> None:
        about = f"The fields of {len(self.checkup.read):,} items"
        self.query_one("#form").border_title = about

    async def load(self) -> None:
        fields, total = self.checkup.fields.most_common(), len(self.checkup.read)
        self.query_one("#form", CheckList).parts = {objects.one_line(name): many / total for name, many in fields}
        self.show_rows(
            [
                Row(
                    objects.one_line(name),
                    f"{many:,}",
                    help=f"{objects.one_line(name)}\n\n{many / total:.1%} of the items that were read have it.",
                    open=lambda name=name: self.open_field(name),
                )
                for name, many in fields
            ]
        )

    def open_field(self, name: str) -> None:
        words = f"-withdrawn:true AND {name}:[* TO *]"
        about = objects.title(self.checkup.scope) if self.checkup.scope else "The whole repository"
        self.app.push_screen(FoundScreen(objects.one_line(name), words, about, self.checkup.scope, self.tab))

    def action_save(self) -> None:
        total = len(self.checkup.read)
        rows = [(name, str(many), f"{many / total:.4f}") for name, many in self.checkup.fields.most_common()]
        save_sheet(self, "metadata-fields.csv", ("Field", "Items", "Share"), rows)


def save_sheet(screen: ServerScreen, name: str, columns: Sequence[str], rows: Iterable[Sequence[str]]) -> None:
    try:
        path = write_sheet(name, columns, rows)
    except OSError as problem:
        screen.notify(str(problem), title="Not saved", severity="error", markup=False)
    else:
        screen.notify(str(path), title="Saved", markup=False)


# What was wrong and what will be there


def seen(text: str | None) -> str:
    """A text with something in the place of what nobody sees."""
    if text is None:
        return "nothing"
    shown = "".join(char if char == " " or char.isprintable() else "·" for char in text.replace("\u00a0", "·"))
    shown = shown.replace("  ", "··")
    ends = len(shown) - len(shown.lstrip(" ")), len(shown) - len(shown.rstrip(" "))
    return "·" * ends[0] + shown.strip(" ") + "·" * ends[1] if shown.strip(" ") else "·" * len(shown) or "nothing"


def excerpt(old: str, new: str, width: int) -> tuple[str, str]:
    """The part of two long texts where they start to be different."""
    if len(old) <= width and len(new) <= width:
        return old, new
    same = next((place for place, pair in enumerate(zip(old, new, strict=False)) if pair[0] != pair[1]), 0)
    start = max(same - width // 3, 0)
    return tuple(("…" if start else "") + text[start:] for text in (old, new))


class ProblemList(MarkList):
    """The values that need care, with what each one should be."""

    def __init__(self, **kwargs: Any):
        super().__init__(**kwargs)
        self.found: list[Problem] = []

    def everything(self) -> list[Problem]:
        return [one for one in self.found if one.suggests]

    def action_mark(self) -> None:
        if self.current.suggests:
            super().action_mark()
        else:
            self.notify("There is no suggestion for this one. Press e to write what it should be.")

    def two_lines(self, item: Problem, width: int) -> Content:
        field = objects.one_line(item.field)
        title = Content.assemble(self.mark_of(item), (objects.title(item.item), "bold"))
        title = title.truncate(max(width - len(field) - 1, 5), ellipsis=True, pad=True)
        # An arrow between two halves of the line
        half = (width - 3) // 2
        if item.suggests:
            old, new = excerpt(seen(item.old.value), seen(item.new), half)
            first = Content.styled(old, "$text-error").truncate(half, ellipsis=True)
            second = Content.styled(new, "$text-success" if item.new is not None else "$foreground 60%")
            line = Content.assemble(first, " → ", second.truncate(half, ellipsis=True))
        else:
            line = Content.styled(seen(item.old.value), "$text-warning").truncate(width, ellipsis=True)
        return Content.assemble(title, " ", (field, "$text-secondary"), "\n", line)


class Rewriting(Editor):
    """What a value should be, in the words of the person. It only goes to the server with the others."""

    BINDINGS = [Binding("ctrl+s", "save", "Use this", priority=True)]

    def __init__(self, problem: Problem, right: Callable[[str, str], str | None]):
        super().__init__(
            objects.one_line(problem.field), "What it should be. Nothing changes until you save the marks."
        )
        self.right = right
        self.problem = problem
        self.text = ""

    def compose_fields(self) -> ComposeResult:
        yield TextArea(objects.clean(self.start), classes="box")

    def on_mount(self) -> None:
        area = self.query_one(TextArea)
        if self.problem.suggests:
            area.move_cursor(area.document.end)
        else:
            # It is wrong, so what is written takes its place
            area.select_all()

    @property
    def start(self) -> str:
        return self.problem.new or self.problem.old.value or ""

    @property
    def changed(self) -> bool:
        return self.query_one(TextArea).text != objects.clean(self.start)

    async def save(self) -> None:
        self.text = self.query_one(TextArea).text.strip()
        if not self.text:
            raise ValueError("Write something first.")
        if self.right(self.problem.field, self.text) != self.text:
            raise ValueError("This would have the same problem.")


class ProblemsScreen(ServerScreen):
    """The values that a check found, to correct many at once."""

    AUTO_FOCUS = "#results"
    BINDINGS = [
        Binding("escape", "dismiss", "Back"),
        Binding("ctrl+s", "save", "Correct"),
        Binding("e", "rewrite", "Write it"),
        Binding("p", "pause", "Pause"),
        Binding("d", "sheet", "Save list"),
        *QUIET,
    ]
    SIZE = 50

    def __init__(self, name: str, checkup: Checkup, tab: str):
        super().__init__()
        self.name_of_check = name
        self.checkup = checkup
        self.tab = tab
        # The ones that the person wrote, which a new look at the item would lose
        self.written: dict[str, Problem] = {}
        self.is_saving = False

    def compose(self) -> ComposeResult:
        yield TopBar(self.tab)
        with Horizontal():
            yield ProblemList(id="results", classes="box")
            with VerticalScroll(id="case", classes="box", can_focus=False):
                yield Static(id="help", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#case").border_title = "Before and after"
        self.on_mark_list_marks_changed()
        self.show()

    @property
    def results(self) -> ProblemList:
        return self.query_one("#results", ProblemList)

    def action_reload(self) -> None:
        self.show(self.results.page)

    def show(self, page: int = 0) -> None:
        widget = self.results
        found = self.checkup.problems[self.name_of_check]
        # The ones with a suggestion come first. What the person wrote doesn't change its place
        ordered = sorted(found.items(), key=lambda pair: not pair[1].suggests)
        widget.found = [self.written.get(uuid, one) for uuid, one in ordered]
        widget.marked = {uuid: one for uuid, one in widget.marked.items() if uuid in found}
        page = min(page, max(len(widget.found) - 1, 0) // self.SIZE)
        some = widget.found[page * self.SIZE : (page + 1) * self.SIZE]
        widget.show(some, page, self.SIZE, len(widget.found), "Nothing more to correct here.")
        self.on_mark_list_marks_changed()
        self.refresh_bindings()

    def on_result_list_page_turned(self, event: ResultList.PageTurned) -> None:
        self.show(event.page)

    def on_mark_list_marks_changed(self) -> None:
        many = len(self.results.marked)
        self.results.border_title = Content(self.name_of_check + (f" · {many:,} marked" if many else ""))

    def on_result_list_item_highlighted(self, event: ResultList.ItemHighlighted) -> None:
        problem: Problem | None = event.item
        self.query_one("#case").scroll_home(animate=False)
        parts: list[Any] = []
        if problem:
            parts += [(objects.title(problem.item), "bold"), f"\n{objects.one_line(problem.field)}\n\n"]
            parts += [("Now\n", "$foreground 60%"), (seen_lines(problem.old.value), "$text-error"), "\n\n"]
            if problem.suggests:
                after = "It goes away" if problem.new is None else problem.new
                parts += [("Then\n", "$foreground 60%"), (objects.clean(after), "$text-success"), "\n\n"]
            else:
                parts.append("There is no suggestion. Press e to write what it should be.\n\n")
        parts.append((ABOUT[self.name_of_check], "$foreground 60%"))
        self.query_one("#help", Static).update(Content.assemble(*parts))
        self.refresh_bindings()

    def on_result_list_item_chosen(self, event: ResultList.ItemChosen) -> None:
        self.app.open_item(event.item.item)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if not self.is_mounted:
            return True
        if action == "pause":
            return self.is_saving
        if action in ("save", "rewrite", "sheet"):
            return bool(self.results.items) and not self.is_saving
        return True

    def action_rewrite(self) -> None:
        problem = self.results.current
        checks = [check.right for check in CHECKS if check.name == self.name_of_check]
        editor = Rewriting(problem, checks[0] if checks else lambda field, text: text)

        def use(done: bool | None) -> None:
            if done:
                new = replace(problem, new=editor.text, suggests=True)
                self.written[problem.uuid] = self.results.marked[problem.uuid] = new
                self.show(self.results.page)

        self.app.push_screen(editor, use)

    def action_save(self) -> None:
        chosen = [one for one in self.results.chosen if one.suggests]
        if not chosen:
            self.notify("There is no suggestion for this one. Press e to write what it should be.")
            return
        items = len({one.item.uuid for one in chosen})
        pairs = [excerpt(seen(one.old.value), seen(one.new), 40) for one in chosen]
        lines = some_of([f"{old[:40]} → {new[:40]}" for old, new in pairs])
        lines += ["", "What they had stays in a file on this computer, and you can undo it from the check-up."]
        what = f"{len(chosen):,} value{'s' * (len(chosen) > 1)} in {items:,} item{'s' * (items > 1)}"
        self.app.push_screen(
            Question(f"Correct {what}", "\n".join(lines), "Correct them"),
            lambda sure: self.run_worker(self.correct(chosen), group="change") if sure else None,
        )

    async def correct(self, chosen: list[Problem]) -> None:
        by_item: dict[str, list[Problem]] = {}
        for one in chosen:
            by_item.setdefault(one.item.uuid, []).append(one)
        try:
            history = History.start(self.client.api_info.dspaceServer, self.name_of_check)
        except OSError as problem:
            # Without the file there is no way back
            self.notify(str(problem), title="Not done", severity="error", markup=False)
            return

        async def do(work: Work) -> None:
            changes = [Change(one.field, one.place, one.old, one.new) for one in work.problems]
            self.checkup.add(await apply(self.client, history, work.item.uuid, changes))

        self.is_saving = True
        self.refresh_bindings()
        works = [Work(problems) for problems in by_item.values()]
        await do_each(self, self.results, works, do, "Corrected", lambda: self.is_saving)
        self.is_saving = False
        history.forget_if_empty()
        self.show(self.results.page)

    def action_pause(self) -> None:
        """Stop after the item that is on its way. The marks of the others stay, to go on later."""
        self.is_saving = False
        self.refresh_bindings()

    def action_sheet(self) -> None:
        rows = [
            (
                objects.title(one.item),
                one.field,
                one.old.value or "",
                (one.new or "") if one.suggests else "",
                one.item.uuid or "",
            )
            for one in self.results.marked.values() or self.results.found
        ]
        save_sheet(self, "metadata-check-up.csv", ("Title", "Field", "Now", "Should be", "Item"), rows)


class Work:
    """What to correct in an item."""

    def __init__(self, problems: list[Problem]):
        self.problems = problems
        self.item = problems[0].item
        self.title = objects.title(self.item)


def seen_lines(text: str | None) -> str:
    """The same as ``seen``, with the paragraphs in their places."""
    return "\n".join(seen(line) if line else "" for line in (text or "").split("\n")) if text else "nothing"
