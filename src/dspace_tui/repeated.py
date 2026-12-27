"""The items that may be the same: to compare them, and to make one of each group."""

from collections.abc import Callable
from collections.abc import Sequence
from typing import TYPE_CHECKING
from typing import Any

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import VerticalScroll
from textual.content import Content
from textual.widget import Widget
from textual.widgets import Footer
from textual.widgets import Static

from dspace_tui import objects
from dspace_tui.changes import History
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Form
from dspace_tui.dialogs import Question
from dspace_tui.joining import Page
from dspace_tui.joining import Part
from dspace_tui.joining import Step
from dspace_tui.joining import Whole
from dspace_tui.joining import do_step
from dspace_tui.joining import only_in
from dspace_tui.joining import parts_of
from dspace_tui.joining import read_whole
from dspace_tui.joining import steps_of
from dspace_tui.joining import undo_step
from dspace_tui.manage import do_each
from dspace_tui.same import Different
from dspace_tui.same import Group
from dspace_tui.same import find_groups
from dspace_tui.sheet import write_sheet
from dspace_tui.widgets import QUIET
from dspace_tui.widgets import MarkList
from dspace_tui.widgets import ResultList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

if TYPE_CHECKING:
    from dspace_tui.checkup import Checkup

# What each step was, to undo it
SAID = {
    "file": "File added",
    "values": "Metadata added",
    "collection": "Added to the collection",
    "address": "Leads to the one that stays",
    "hide": "Taken out of the searches",
    "withdraw": "Withdrawn",
}
GREY = "$foreground 60%"
OLD_ADDRESS = {
    "page": "Opens a page with the address of the one that stays",
    "withdrawn": "Only says that the item was withdrawn",
}


class GroupList(ResultList):
    """The groups, with why their items may be the same."""

    BINDINGS = [Binding("enter", "select", "Compare")]

    def two_lines(self, item: Group, width: int) -> Content:
        many = f"{len(item.items)} items"
        title = Content.styled(item.title, "bold").truncate(width - len(many) - 1, ellipsis=True, pad=True)
        return Content.assemble(
            title, " ", (many, "$text-secondary"), "\n", Content.styled(item.why, GREY).truncate(width, ellipsis=True)
        )


class SideScreen(ServerScreen):
    """A list, with what there is to know about the one under the cursor at the right."""

    AUTO_FOCUS = "#results"
    LIST: type[ResultList] = ResultList
    SIDE = ""

    def __init__(self, tab: str):
        super().__init__()
        self.tab = tab

    def compose(self) -> ComposeResult:
        yield TopBar(self.tab)
        with Horizontal():
            yield self.LIST(id="results", classes="box")
            with VerticalScroll(id="case", classes="box", can_focus=False):
                yield Static(id="help", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#case").border_title = self.SIDE
        self.action_reload()

    @property
    def results(self) -> Any:
        return self.query_one("#results")

    def on_result_list_item_highlighted(self, event: ResultList.ItemHighlighted) -> None:
        self.query_one("#case").scroll_home(animate=False)
        self.show_side(event.item)
        self.refresh_bindings()

    def show_side(self, item: Any) -> None:
        self.query_one("#help", Static).update(self.explain(item) if item else "")

    def explain(self, item: Any) -> Content:
        """What goes at the right side."""
        raise NotImplementedError


class RepeatedScreen(SideScreen):
    """Every group of items that may be the same."""

    LIST = GroupList
    SIDE = "The items"
    BINDINGS = [
        Binding("escape", "dismiss", "Back"),
        Binding("delete", "different", "They are different", key_display="del"),
        Binding("u", "same", "Undo that"),
        Binding("d", "sheet", "Save list"),
        *QUIET,
    ]
    SIZE = 50

    def __init__(self, checkup: "Checkup", tab: str):
        super().__init__(tab)
        self.checkup = checkup
        self.groups: list[Group] = []
        # The last one that the person said that is not the same
        self.last: Group | None = None

    def on_mount(self) -> None:
        self.results.border_title = "Items that may be the same"

    def action_reload(self) -> None:
        self.show(self.results.page)

    @property
    def different(self) -> Different:
        return Different(self.client.api_info.dspaceServer)

    def show(self, page: int = 0) -> None:
        widget = self.results
        self.groups = find_groups(self.checkup.sketches.values(), self.different.pairs)
        page = min(page, max(len(self.groups) - 1, 0) // self.SIZE)
        highlighted = widget.highlighted
        some = self.groups[page * self.SIZE : (page + 1) * self.SIZE]
        widget.show(some, page, self.SIZE, len(self.groups), "No more items that may be the same.")
        if some:
            widget.highlighted = min(highlighted or 0, len(some) - 1)
        self.refresh_bindings()

    def explain(self, item: Group) -> Content:
        lines = []
        for one in item.items:
            facts = " · ".join(filter(None, (one.kind, one.year, one.handle, f"added {one.added}" * bool(one.added))))
            lines += [(f"{one.title}\n", "bold"), (f"{facts}\n", GREY)]
            lines += [f"{doi}\n" for doi in sorted(one.dois)] + ["\n"]
        return Content.assemble(*lines, (f"{item.why}.", GREY))

    def on_result_list_page_turned(self, event: ResultList.PageTurned) -> None:
        self.show(event.page)

    def on_result_list_item_chosen(self, event: ResultList.ItemChosen) -> None:
        self.app.push_screen(CompareScreen(event.item, self.checkup, self.tab), lambda _: self.action_reload())

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if not self.is_mounted:
            return True
        if action in ("different", "sheet"):
            return bool(self.groups)
        return self.last is not None if action == "same" else True

    def action_different(self) -> None:
        group = self.groups[self.results.page * self.SIZE + (self.results.highlighted or 0)]
        try:
            self.different.add(group)
        except OSError as problem:
            self.notify(str(problem), title="Not saved", severity="error", markup=False)
            return
        self.last = group
        self.notify("They don't show up here again. Press u to undo it.", title=group.title, markup=False)
        self.action_reload()

    def action_same(self) -> None:
        self.different.remove(self.last)
        self.last = None
        self.action_reload()

    def action_sheet(self) -> None:
        rows = [
            (str(number), group.why, one.title, one.year, one.handle, one.added, " ".join(sorted(one.dois)), one.uuid)
            for number, group in enumerate(self.groups, 1)
            for one in group.items
        ]
        columns = ("Group", "Why", "Title", "Year", "Handle", "Added", "DOI", "Item")
        try:
            path = write_sheet("items-that-may-be-the-same.csv", columns, rows)
        except OSError as problem:
            self.notify(str(problem), title="Not saved", severity="error", markup=False)
        else:
            self.notify(str(path), title="Saved", markup=False)


class WholeList(ResultList):
    """The items of a group."""

    BINDINGS = [Binding("enter", "select", "Open")]

    def two_lines(self, item: Whole, width: int) -> Content:
        added = objects.added(item.item)
        title = Content.styled(item.title, "bold").truncate(width - len(added) - 1, ellipsis=True, pad=True)
        files = f"{len(item.files)} file{'s' * (len(item.files) != 1)}"
        if closed := len(item.files) - len(item.opened):
            files += f", {closed} closed"
        place = objects.title(item.collection) if item.collection else ""
        about = " · ".join(
            filter(None, (objects.state(item.item), files, f"{len(item.values)} values", item.item.handle, place))
        )
        return Content.assemble(
            title, " ", (added, "$text-secondary"), "\n", Content.styled(about, GREY).truncate(width, ellipsis=True)
        )


class CompareScreen(SideScreen):
    """The items of a group, with what only one of them has."""

    LIST = WholeList
    SIDE = "Only in this one"
    BINDINGS = [
        Binding("escape", "dismiss", "Back"),
        Binding("e", "keep", "Keep this one"),
        *QUIET,
    ]

    def __init__(self, group: Group, checkup: "Checkup", tab: str):
        super().__init__(tab)
        self.group = group
        self.checkup = checkup
        self.wholes: list[Whole] = []

    def action_reload(self) -> None:
        self.results.border_title = "Which one stays?"
        self.start(self.load())

    async def load(self) -> None:
        async def find() -> list[Whole]:
            uuids = [one.uuid for one in self.group.items]
            return none_failed(await together(lambda uuid: read_whole(self.client, uuid), uuids))

        found = await self.fill(self.results, find)
        if found is not None:
            # The one with the most in it is the one that most people keep
            self.wholes = sorted(found, key=lambda one: (-len(one.files), -len(one.values), objects.added(one.item)))
            self.results.show(self.wholes, 0, len(found), len(found), "")
            self.refresh_bindings()

    def explain(self, item: Whole) -> Content:
        values, files = only_in(item, [one for one in self.wholes if one is not item])
        parts: list[Any] = [(f"{item.title}\n", "bold"), (f"{item.address}\n\n", GREY)]
        for name, value in values:
            parts += [(f"{objects.one_line(name)}\n", GREY), f"{objects.clean(value.value)}\n\n"]
        for file in files:
            parts += [("File\n", GREY), f"{objects.one_line(file.name)}  {objects.file_size(file.sizeBytes)}\n\n"]
        if not values and not files:
            parts.append("Nothing. The others have all that it has.")
        return Content.assemble(*parts)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return len(self.wholes) > 1 if action == "keep" else True

    def on_result_list_item_chosen(self, event: ResultList.ItemChosen) -> None:
        self.app.open_item(event.item.item)

    def action_keep(self) -> None:
        keep = self.wholes[self.results.highlighted or 0]
        others = [one for one in self.wholes if one is not keep]
        screen = JoinScreen(keep, others, self.checkup, self.tab)
        self.app.push_screen(screen, lambda done: self.dismiss() if done else None)


class PartList(MarkList):
    """What the other items have, to bring it or not."""

    BINDINGS = [Binding("enter", "mark", "Mark")]

    def two_lines(self, item: Part, width: int) -> Content:
        mark = self.mark_of(item) or ("✕ " if item.problem else "○ ", GREY)
        line = Content.assemble(mark, (item.label, "$text-secondary"), "  ", item.text)
        line = line.truncate(width, ellipsis=True)
        return Content.assemble(line, "\n  ", (item.problem, "$text-warning")) if item.problem else line

    def everything(self) -> Sequence[Part]:
        return [part for part in self.items if not part.problem]

    def action_mark(self) -> None:
        if self.current.problem:
            self.notify(f"{self.current.problem}. Do it before you join them.", severity="warning")
        else:
            super().action_mark()


class JoinScreen(SideScreen):
    """What goes from the other items to the one that stays, before anything is done."""

    LIST = PartList
    SIDE = "What will happen"
    BINDINGS = [
        Binding("escape", "leave", "Back"),
        Binding("ctrl+s", "join", "Join them"),
        *QUIET,
    ]

    def __init__(self, keep: Whole, others: list[Whole], checkup: "Checkup", tab: str):
        super().__init__(tab)
        self.keep = keep
        self.others = others
        self.checkup = checkup
        self.is_ready = False
        self.is_joining = False

    def on_mount(self) -> None:
        self.results.border_title = Content(f"What to bring to {self.keep.title}")

    def action_reload(self) -> None:
        if not self.is_joining:
            self.start(self.load())

    async def load(self) -> None:
        widget = self.results
        parts = parts_of(self.keep, self.others)
        self.is_ready = True
        widget.show(parts, 0, len(parts), len(parts), "The other items have nothing that this one doesn't have.")
        widget.marked = {part.uuid: part for part in parts if part.is_usual}
        widget.marks_changed()
        self.refresh_bindings()

    def on_mark_list_marks_changed(self) -> None:
        self.show_side()

    def show_side(self, item: Any = None) -> None:
        self.query_one("#help", Static).update(self.plan if self.is_ready else "")

    @property
    def plan(self) -> str:
        """In words, what is going to be done, before the choice of what the old addresses show."""
        return (
            f"{self.gains}\n\nNo longer in the searches:\n{self.gone}\n\n"
            "Nothing is deleted. Press ctrl+s to choose what the old address shows."
        )

    @property
    def gone(self) -> str:
        return "\n".join(f"{other.title}\n{other.address}" for other in self.others)

    def full_plan(self, page: Page | None) -> str:
        """In words, all that is going to be done."""
        if page:
            what = (
                f"Out of the searches, but not deleted:\n{self.gone}\n\n"
                "The old address opens a page with the address of the one that stays. The old files stay in that page."
            )
        else:
            what = (
                f"Withdrawn, but not deleted:\n{self.gone}\n\n"
                "The old address only says that the item was withdrawn. It doesn't lead to the one that stays."
            )
        return f"{self.gains}\n\n{what} The visits stay with each item.\n\nYou can undo it from the check-up."

    @property
    def gains(self) -> str:
        """What the one that stays gets."""
        marked = self.results.marked.values()
        kinds = {kind: sum(part.kind == kind for part in marked) for kind in ("value", "file", "collection")}
        names = {"value": "value", "file": "file", "collection": "more collection"}
        brings = [f"{many} {names[kind]}{'s' * (many > 1)}" for kind, many in kinds.items() if many]
        what = (
            f"gets {' and '.join(filter(None, (', '.join(brings[:-1]), *brings[-1:])))}" if brings else "stays as it is"
        )
        return f"This one {what}:\n{self.keep.title}\n{self.keep.address}"

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return self.is_ready and not self.is_joining if action == "join" else True

    def action_leave(self) -> None:
        if self.is_joining:
            self.notify("Wait until it ends, so that nothing stays half done.", severity="warning")
        else:
            self.dismiss(False)

    def action_join(self) -> None:
        """Ask what the old addresses show, and then whether to do it all."""
        parts = [part for part in self.results.items if part.uuid in self.results.marked]
        settings = self.app.settings

        async def chosen(answers: dict[str, Any]) -> None:
            # The same for the next groups, because the readers of a repository are always the same
            settings.old_address, settings.note = answers["old"], answers["note"]
            settings.save()

        def ask(is_chosen: bool | None) -> None:
            if is_chosen:
                page = Page(settings.note) if settings.old_address == "page" else None
                title = f"Make one of these {len(self.others) + 1} items"
                question = Question(title, self.full_plan(page), "Join them", loses_something=True)
                self.app.push_screen(question, lambda sure: self.start_joining(parts, page) if sure else None)

        boxes = {
            "old": Box("The old address", settings.old_address, OLD_ADDRESS),
            "note": Box("What its page says", settings.note, hint="In the language of your readers, or nothing"),
        }
        hint = "What people find when they open a link to an item that is not in the searches any more."
        self.app.push_screen(Form("The old address", boxes, chosen, hint), ask)

    def start_joining(self, parts: list[Part], page: Page | None) -> None:
        self.run_worker(self.join(parts, page), group="change")

    async def join(self, parts: list[Part], page: Page | None) -> None:
        client = self.client
        self.is_joining = True
        self.refresh_bindings()
        try:
            steps = await self.app.ask(steps_of, client, self.keep, self.others, parts, page)
            history = History.start(client.api_info.dspaceServer, f"Joined {self.keep.title}")
        except (ServerProblem, OSError) as problem:
            self.notify(str(problem), title="Not done", severity="error", markup=False)
            self.is_joining = False
            return
        failed = False

        async def do(step: Step) -> None:
            nonlocal failed
            try:
                await do_step(client, history, step)
            except Exception:
                failed = True
                raise

        await do_each(self, self.results, steps, do, "Joined", lambda: not failed)
        self.is_joining = False
        history.forget_if_empty()
        if failed:
            # The other items are still there, or some of them
            self.notify("It stopped here. You can undo from the check-up what was done.", severity="warning")
            self.results.border_subtitle = ""
            self.refresh_bindings()
            return
        for other in self.others:
            self.checkup.forget(other.uuid)
        try:
            self.checkup.add(await self.app.ask(client.get_item, self.keep.uuid))
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
        self.dismiss(True)


async def undo_joining(screen: ServerScreen, widget: Widget, history: History, goes_on: Callable[[], bool]) -> None:
    """Undo each step, from the last one to the first."""
    failed = False

    async def do(step: Step) -> None:
        nonlocal failed
        try:
            await undo_step(screen.client, history, step.what["number"])
        except Exception:
            failed = True
            raise

    steps = [
        Step(done["step"], done["title"], done["item"], {"number": number})
        for number, done in sorted(history.steps.items(), reverse=True)
    ]
    await do_each(screen, widget, steps, do, "Undone", lambda: goes_on() and not failed)
    history.forget_if_empty()
    widget.border_subtitle = ""
