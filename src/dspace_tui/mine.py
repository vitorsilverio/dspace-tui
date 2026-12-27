"""What waits for the person who is logged in: their submissions, and the reviews that they can do."""

from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import ClaimedTask
from dspace import DSpaceCollection
from dspace import DSpaceObject
from dspace import PoolTask
from dspace import Submission
from dspace import WorkspaceItem
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.content import Content
from textual.widgets import Footer

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.connection import together
from dspace_tui.details import Details
from dspace_tui.dialogs import Question
from dspace_tui.review import ReviewScreen
from dspace_tui.session import Session
from dspace_tui.sources import choose_collection
from dspace_tui.sources import start_from
from dspace_tui.submission import SubmissionScreen
from dspace_tui.submission import item_of
from dspace_tui.widgets import QUIET
from dspace_tui.widgets import ResultList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar


@dataclass(frozen=True)
class Entry:
    """A submission or a review, with what is shown of its item."""

    item: DSpaceObject
    status: str
    color: str
    submission: Submission | None = None
    task: PoolTask | ClaimedTask | None = None

    @property
    def uuid(self) -> str:
        """What tells it from the others. The item of a submission comes without its own."""
        return f"submission {self.submission.id}" if self.submission else self.item.uuid


class EntryList(ResultList):
    """Submissions or reviews, two lines each."""

    def two_lines(self, item: Entry, width: int) -> Content:
        title = Content.styled(objects.title(item.item), "bold").truncate(width, ellipsis=True)
        about = "; ".join(objects.authors(item.item))
        second = Content.assemble((item.status, item.color), (f"  {about}", "$foreground 60%"))
        return Content.assemble(title, "\n", second.truncate(width, ellipsis=True))


class MyDSpaceScreen(ServerScreen):
    """The submissions of the person and the reviews that they can do."""

    AUTO_FOCUS = "#submissions"
    BINDINGS = [
        Binding("a", "add", "New submission"),
        Binding("i", "start_from", "Import"),
        Binding("delete,backspace", "delete", "Delete", key_display="del"),
        *QUIET,
    ]
    # Each one is another request
    SIZE = 10

    def compose(self) -> ComposeResult:
        yield TopBar("mine")
        with Horizontal():
            with Vertical(id="waiting"):
                yield EntryList(id="submissions", classes="box")
                yield EntryList(id="reviews", classes="box")
                yield EntryList(id="followed", classes="box")
            yield Details(id="preview", classes="box")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#submissions").border_title = "Your submissions"
        self.query_one("#reviews").border_title = "Reviews"
        self.query_one("#followed").border_title = "Submissions that you follow"
        self.query_one("#followed").display = False
        self.query_one("#preview").border_title = "Item"
        self.action_reload()

    def show_session(self, session: Session | None) -> None:
        super().show_session(session)
        self.refresh_bindings()

    @property
    def can_submit(self) -> bool:
        return self.app.session is not None and "canSubmit" in self.app.session.may

    @property
    def highlighted(self) -> Entry | None:
        """The submission or review with the cursor."""
        widget = self.focused
        if isinstance(widget, EntryList) and widget.items and widget.highlighted is not None:
            return widget.items[widget.highlighted]
        return None

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in ("add", "start_from"):
            return self.can_submit
        if action == "delete":
            entry = self.highlighted
            return entry is not None and entry.submission is not None and entry.submission.type == "workspaceitem"
        return True

    def action_reload(self) -> None:
        for widget_id, load in self.loads.items():
            widget = self.query_one(f"#{widget_id}", EntryList)
            if self.app.session is None:
                widget.say("Press l to log in and see yours.")
            else:
                self.start(load(widget.page), widget_id)

    @property
    def loads(self) -> dict[str, Callable[[int], Awaitable[None]]]:
        """How to fill each list."""
        return {"submissions": self.load_submissions, "reviews": self.load_reviews, "followed": self.load_followed}

    async def load_submissions(self, page: int = 0) -> None:
        widget = self.query_one("#submissions", EntryList)
        empty = "You have no submissions yet. Press a to start one." if self.can_submit else "You have no submissions."
        total = await self.load(widget, find_submissions, submission_entry, page, empty)
        if total is not None:
            widget.display = self.can_submit or total > 0
            self.choose_focus()

    async def load_reviews(self, page: int = 0) -> None:
        widget = self.query_one("#reviews", EntryList)
        await self.load(widget, find_reviews, review_entry, page, "No reviews wait for you.")
        self.choose_focus()

    async def load_followed(self, page: int = 0) -> None:
        """Most people follow none, so the list only shows when there is something in it."""
        widget = self.query_one("#followed", EntryList)
        if "administratorOf" in self.app.session.may:
            # The server answers with the ones of everyone, which are in the administration
            widget.display = False
            return
        total = await self.load(widget, find_followed, submission_entry, page, "You follow no submissions.")
        widget.display = bool(total)

    def choose_focus(self) -> None:
        """Start in the reviews when only they have something."""
        submissions, reviews = self.query_one("#submissions", EntryList), self.query_one("#reviews", EntryList)
        nobody = self.focused in (None, submissions)
        if nobody and not submissions.loading and not submissions.items and (reviews.items or not submissions.display):
            reviews.focus()

    async def load(
        self,
        widget: EntryList,
        find_page: Callable[[AsyncDSpaceClient, str, int, int], Awaitable[tuple[Sequence[Any], int]]],
        read: Callable[[AsyncDSpaceClient, Any], Awaitable[Entry]],
        page: int,
        empty: str,
    ) -> int | None:
        client, user = self.client, self.app.session.user

        async def find() -> tuple[list[Entry], int]:
            found, total = await find_page(client, user, page, self.SIZE)
            entries = await together(lambda one: read(client, one), found)
            problems = [entry for entry in entries if isinstance(entry, Exception)]
            if problems and len(problems) == len(entries):
                raise problems[0]
            # One that was finished just now by somebody else is not a reason to show none
            return [entry for entry in entries if isinstance(entry, Entry)], total

        highlighted = widget.highlighted
        answer = await self.fill(widget, find)
        if answer is None:
            return None
        entries, total = answer
        if not entries and page:
            # The last one of the last page is gone
            return await self.load(widget, find_page, read, page - 1, empty)
        widget.show(entries, page, self.SIZE, total, empty)
        if entries:
            widget.highlighted = min(highlighted or 0, len(entries) - 1)
        return total

    def on_result_list_page_turned(self, event: ResultList.PageTurned) -> None:
        self.start(self.loads[self.focused.id](event.page), self.focused.id)

    def on_result_list_item_highlighted(self, event: ResultList.ItemHighlighted) -> None:
        self.show_preview()

    def on_descendant_focus(self) -> None:
        self.show_preview()

    def show_preview(self) -> None:
        entry = self.highlighted
        self.query_one("#preview", Details).show(entry.item if entry else None)
        self.refresh_bindings()

    def on_result_list_item_chosen(self, event: ResultList.ItemChosen) -> None:
        self.open(event.item)

    def open(self, entry: Entry) -> None:
        if entry.submission is None:
            self.app.open_item(entry.item)
        elif entry.submission.type == "workspaceitem":
            self.app.push_screen(SubmissionScreen(entry.submission), self.come_back)
        else:
            self.app.push_screen(ReviewScreen(entry.submission, entry.task), self.come_back)

    def come_back(self, _: None) -> None:
        """What was open may have changed something here."""
        self.action_reload()

    def action_add(self) -> None:
        choose_collection(self, "Submit to", "", lambda collection: self.start(self.create(collection), "create"))

    def action_start_from(self) -> None:
        self.start(start_from(self, self.open_new), "create")

    def open_new(self, submission: WorkspaceItem) -> None:
        self.app.push_screen(SubmissionScreen(submission), self.come_back)

    async def create(self, collection: DSpaceCollection) -> None:
        try:
            submission = await self.app.change(self.client.create_submission, collection)
        except ServerProblem as problem:
            self.notify(str(problem), title="Not started", severity="error", markup=False)
        else:
            self.open_new(submission)

    def action_delete(self) -> None:
        entry = self.highlighted

        def delete(sure: bool | None) -> None:
            if sure:
                self.start(self.delete(entry), "delete")

        text = f"{objects.title(entry.item)}\n\nIts files are deleted too, and there is no way to get them back."
        self.app.push_screen(Question("Delete this submission", text, "Delete it", loses_something=True), delete)

    async def delete(self, entry: Entry) -> None:
        try:
            await self.app.change(self.client.delete_submission, entry.submission)
        except ServerProblem as problem:
            self.notify(str(problem), title="Not deleted", severity="error", markup=False)
        self.start(self.load_submissions(self.query_one("#submissions", EntryList).page), "submissions")


async def find_submissions(
    client: AsyncDSpaceClient, user: str, page: int, size: int
) -> tuple[Sequence[DSpaceObject | WorkspaceItem], int]:
    """The submissions of a user that are not finished, in the review and in the repository, as in the web interface."""
    found = await client.search(configuration="workspace", page=page, size=size)
    return [hit.object for hit in found.hits], found.page.totalElements


async def find_followed(
    client: AsyncDSpaceClient, user: str, page: int, size: int
) -> tuple[Sequence[WorkspaceItem], int]:
    """The submissions of others that a group of the user follows."""
    found = await client.search(configuration="supervisedWorkspace", page=page, size=size)
    # An older server answers an unknown name with everything that is in the repository
    if any(hit.object.type != "workspaceitem" for hit in found.hits):
        return [], 0
    return [hit.object for hit in found.hits], found.page.totalElements


async def find_reviews(
    client: AsyncDSpaceClient, user: str, page: int, size: int
) -> tuple[Sequence[PoolTask | ClaimedTask], int]:
    """The reviews that a user took, and then the ones that they can take."""
    claimed = await every(client, client.get_claimed_tasks(user, size=100))
    start = page * size - len(claimed)
    # The pages of the server start somewhere else, because of the ones that were taken
    first = await client.get_pool_tasks(user, page=max(start, 0) // size, size=size)
    pool = first.objects
    if start % size and start > 0 and first.page.number + 1 < first.page.totalPages:
        pool = [*pool, *(await client.get_pool_tasks(user, page=first.page.number + 1, size=size)).objects]
    shown = claimed[page * size :] + pool[max(start, 0) % size :]
    return shown[:size], len(claimed) + first.page.totalElements


async def submission_entry(client: AsyncDSpaceClient, found: DSpaceObject | WorkspaceItem) -> Entry:
    """A submission of the person, in any of its three states."""
    if found.type == "item":
        return Entry(found, "✓ In the repository", "$text-success")
    if found.type == "workflowitem":
        return Entry(item_of(found), "◔ In review", "$text-secondary", found)
    missing = sum(len(error.paths) or 1 for error in found.errors)
    status = f"○ Not sent, {missing} missing" if missing else "○ Ready to send"
    return Entry(item_of(found), status, "$text-warning", found)


async def review_entry(client: AsyncDSpaceClient, task: PoolTask | ClaimedTask) -> Entry:
    """A review that the person took or can take."""
    if isinstance(task, ClaimedTask):
        status, color = "● You are reviewing it", "$text-warning"
    else:
        status, color = "○ Waits for someone", "$text-secondary"
    submission = await client.get_task_workflow_item(task)
    return Entry(item_of(submission), status, color, submission, task)
