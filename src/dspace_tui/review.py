"""An item that is in the review, and what the reviewer decides."""

from collections.abc import Awaitable
from collections.abc import Callable
from functools import partial

from dspace import ClaimedTask
from dspace import DSpaceBitstream
from dspace import DSpaceObject
from dspace import PoolTask
from dspace import Submission
from dspace import WorkflowAction
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.content import Content
from textual.widgets import Footer
from textual.widgets import OptionList
from textual.widgets import Static

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.details import Details
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Finder
from dspace_tui.dialogs import Question
from dspace_tui.dialogs import Writing
from dspace_tui.entities import RelatedList
from dspace_tui.item import FileList
from dspace_tui.item import ItemScreen
from dspace_tui.people import find_people
from dspace_tui.submission import SubmissionScreen
from dspace_tui.submission import item_of
from dspace_tui.widgets import ServerList
from dspace_tui.widgets import TopBar

# What a workflow can offer to the reviewer, with the names of the server
OPTIONS = {
    "claim": ("Take this review", "So that only you do it"),
    "submit_approve": ("Approve", "To the next step"),
    "submit_reject": ("Reject", "Send it back, with why"),
    "submit_edit_metadata": ("Edit", "Its metadata and files"),
    "submit_score": ("Rate", "With a score"),
    "submit_select_reviewer": ("Choose the reviewer", "Who does the next step"),
    "submit_decline_task": ("Decline", "Leave it to the others"),
    "return_to_pool": ("Give it back", "For someone else to review"),
}


class ActionList(ServerList):
    """What the reviewer can do."""


class ReviewScreen(ItemScreen):
    """An item in the review. Without a task, the person can only look at it."""

    AUTO_FOCUS = "#actions, #files"

    def __init__(self, submission: Submission, task: PoolTask | ClaimedTask | None, tab: str = "mine"):
        super().__init__(item_of(submission), tab=tab)
        self.submission = submission
        self.review_task = task
        self.action: WorkflowAction | None = None
        self.options: list[str] = []

    def bookmark(self) -> None:
        """It is not in the repository yet, so nothing leads to it."""

    def compose(self) -> ComposeResult:
        yield TopBar(self.tab)
        with Horizontal():
            with Vertical(id="main"):
                yield Details(id="item", classes="box")
                yield RelatedList(id="related", classes="box")
            with Vertical(classes="side"):
                if self.review_task:
                    yield ActionList(id="actions", classes="box")
                yield FileList(id="files", classes="box")
                yield Static(id="place", classes="box", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        if self.review_task:
            self.query_one("#actions").border_title = "Your decision"
            self.start(self.load_actions(), "actions")

    def action_reload(self) -> None:
        self.start(self.load_files(), "files")
        self.start(self.load_place(), "place")
        if self.review_task:
            self.start(self.load_actions(), "actions")

    async def load_files(self) -> None:
        await super().load_files()
        self.show_item()

    async def find_files(self) -> list[DSpaceBitstream]:
        self.item = await self.client.get_submission_item(self.submission)
        return await super().find_files()

    async def load_place(self) -> None:
        try:
            collection = objects.title(await self.app.ask(self.client.get_submission_collection, self.submission))
        except ServerProblem:
            collection = "Unknown"
        self.query_one("#place", Static).update(
            Content.assemble(("To the collection\n", "$foreground 60%"), collection)
        )

    async def load_permissions(self) -> None:
        """What a reviewer may do is in the list of actions."""

    async def load_thumbnail(self) -> None:
        """The repository makes the thumbnail only later, and the decision needs the room."""

    # Deciding

    async def load_actions(self) -> None:
        widget = self.query_one("#actions", ActionList)
        if isinstance(self.review_task, PoolTask):
            self.options = ["claim"]
        else:
            action = await self.fill(widget, self.client.get_task_action, self.review_task)
            if action is None:
                return
            self.action = action
            self.options = action.options
        widget.sentence = None
        highlighted = widget.highlighted
        widget.set_options(self.option_line(option) for option in self.options)
        widget.highlighted = highlighted or 0

    @staticmethod
    def option_line(option: str) -> Content:
        name, about = OPTIONS.get(option) or (objects.readable(option), "Only in the web interface")
        return Content.assemble((name, "bold"), (f"\n{about}", "$foreground 60%"))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id != "actions":
            return
        # The screen of an item would take it for a file
        event.prevent_default()
        match self.options[event.option_index]:
            case "claim":
                self.start(self.claim(), "do")
            case "submit_approve":
                self.confirm(
                    "Approve",
                    f"{objects.title(self.item)}\n\nIt goes to the next step of the review, or into the repository if "
                    "this is the last one.",
                    lambda: self.finish("Approved", self.client.approve_task, self.review_task),
                )
            case "submit_reject":

                async def reject(reason: str) -> None:
                    await self.app.change(self.client.reject_task, self.review_task, reason)

                hint = "Why, and whether it can be corrected and sent again. Who submitted it receives this text."
                self.app.push_screen(Writing("Reject", hint, reject), self.leave_with("Sent back to who submitted it"))
            case "submit_edit_metadata":
                self.app.push_screen(
                    SubmissionScreen(self.submission), lambda _: self.start(self.load_files(), "files")
                )
            case "submit_score":
                self.rate()
            case "submit_select_reviewer":
                self.choose_reviewer()
            case "submit_decline_task":
                self.confirm(
                    "Decline",
                    f"{objects.title(self.item)}\n\nYou will not be asked for this review again.",
                    lambda: self.finish(
                        "Declined", partial(self.client.perform_task, submit_decline_task="true"), self.review_task
                    ),
                )
            case "return_to_pool":
                self.start(
                    self.finish("It waits for someone else now", self.client.return_task, self.review_task), "do"
                )

    def confirm(self, title: str, text: str, work: Callable[[], Awaitable[None]]) -> None:
        def answer(sure: bool | None) -> None:
            if sure:
                self.start(work(), "do")

        self.app.push_screen(Question(title, text, title), answer)

    async def claim(self) -> None:
        try:
            self.review_task = await self.app.change(self.client.claim_task, self.review_task)
        except ServerProblem as problem:
            self.notify(str(problem), title="Not taken", severity="error", markup=False)
        else:
            await self.load_actions()

    async def finish(self, done: str, function: Callable[..., Awaitable[object]], *args: object) -> None:
        """Do what ends this review for the person."""
        try:
            await self.app.change(function, *args)
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
        else:
            self.leave(done)

    def leave(self, done: str) -> None:
        """Go back to the list, because the review is not with the person any more."""
        self.notify(objects.title(self.item), title=done, markup=False)
        self.dismiss()

    def leave_with(self, done: str) -> Callable[[bool | None], None]:
        """What to do after a window where the person wrote something, if it was sent."""
        return lambda sent: self.leave(done) if sent else None

    @property
    def info(self) -> dict:
        """What the server says of an option that needs more than a yes."""
        return next(iter(self.action.advancedInfo or []), {}) if self.action else {}

    def rate(self) -> None:
        most = int(self.info.get("maxValue") or 5)
        needs_text = bool(self.info.get("descriptionRequired"))

        def rated(score: str | None) -> None:
            if score is None:
                return

            async def send(text: str) -> None:
                await self.app.change(self.client.score_task, self.review_task, int(score), text or None)

            hint = "Why this score." if needs_text else "Why this score. You can also leave it empty."
            title = f"Rate {score} of {most}"
            self.app.push_screen(Writing(title, hint, send, optional=not needs_text), self.leave_with(title))

        scores = {str(score): f"{'★' * score}{'☆' * (most - score)}  {score}" for score in range(most, 0, -1)}
        self.app.push_screen(Choice("Score", scores), rated)

    def choose_reviewer(self) -> None:
        # Without a group, the reviewer can be anyone
        group = self.info.get("group")

        async def find(text: str) -> list[DSpaceObject]:
            if not group:
                return (await find_people(self.client, text))[0]
            people = (await self.client.get_group_members(group, size=100)).objects
            return [person for person in people if text.lower() in f"{person.name} {person.email}".lower()]

        def label(person: DSpaceObject) -> Content:
            return Content.assemble(
                objects.one_line(person.name), (f"  {objects.one_line(person.email)}", "$foreground 60%")
            )

        def chosen(person: DSpaceObject | None) -> None:
            if person:
                done = f"{objects.one_line(person.name)} reviews it now"
                self.start(self.finish(done, self.client.select_reviewers, self.review_task, person), "do")

        self.app.push_screen(Finder("Who reviews it", "Type a name or an email", find, label), chosen)
