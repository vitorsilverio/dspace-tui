"""The form to describe an item, add its files and send it."""

import asyncio
import io
import re
from collections.abc import Callable
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from dspace import AccessCondition
from dspace import AccessConditionOption
from dspace import DSpaceCollection
from dspace import DSpaceObject
from dspace import FormField
from dspace import MetadataPatch
from dspace import PatchOperation
from dspace import Submission
from dspace import SubmissionFile
from dspace import SubmissionForm
from dspace import SubmissionSection
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.content import Content
from textual.widgets import Footer
from textual.widgets import Input
from textual.widgets import OptionList
from textual.widgets import Static
from textual.widgets.option_list import Option

from dspace_tui import fields
from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Editor
from dspace_tui.dialogs import FileChooser
from dspace_tui.dialogs import Question
from dspace_tui.session import Session
from dspace_tui.widgets import QUIET
from dspace_tui.widgets import ServerList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

ON_THE_WEB = "Only in the web interface"
STEPS = {
    "submission-form": "Describe",
    "upload": "Files",
    "license": "License",
    "cclicense": "Creative Commons license",
    "accessCondition": "Who can open it",
    "duplicates": "Possible duplicates",
    "identifiers": "Identifiers",
    "custom-url": "Address of the page",
    "coarnotify": "Notifications to other services",
    "opfPolicy": "Policies of the publisher",
    "sherpaPolicy": "Policies of the publisher",
}
PROBLEMS = {
    "error.validation.required": "Missing",
    "error.validation.filerequired": "Add at least one file",
    "error.validation.license.required": "You have to grant it",
    # Before DSpace 8
    "error.validation.license.notgranted": "You have to grant it",
    "error.validation.cclicense.required": "Missing",
    "error.validation.regex": "It doesn't have the right form",
    "error.validation.pattern": "It doesn't have the right form",
}
CONDITIONS = {
    "openaccess": "Everyone",
    "embargo": "Everyone, from a day on",
    "lease": "Everyone, until a day",
    "administrator": "Only administrators",
}


@dataclass(frozen=True)
class Row:
    """A line of the form."""

    label: str
    value: str = ""
    # What is wrong with it
    problem: str = ""
    help: str = ""
    # What happens with enter. Without it, the row is only to read
    open: Callable[[], None] | None = None
    delete: Callable[[], None] | None = None
    is_heading: bool = False
    mandatory: bool = False


class FormList(ServerList):
    """The steps of the submission, one below the other, with what each field has."""

    BINDINGS = [Binding("enter", "select", "Fill in")]
    LABEL = 26

    def __init__(self, **kwargs: Any):
        super().__init__(**kwargs)
        self.rows: Sequence[Row] = []

    def show(self, rows: Sequence[Row]) -> None:
        """Draw it again, with the cursor on the same line."""
        highlighted = self.highlighted
        self.rows = rows
        self.sentence = None
        self.draw()
        self.highlighted = min(highlighted, len(rows) - 1) if highlighted is not None else self.first(lambda row: True)

    def first(self, wanted: Callable[[Row], bool]) -> int | None:
        """The first line that is not only a heading."""
        return next((place for place, row in enumerate(self.rows) if not row.is_heading and wanted(row)), None)

    @property
    def current(self) -> Row | None:
        if self.sentence or self.highlighted is None or self.highlighted >= len(self.rows):
            return None
        return self.rows[self.highlighted]

    def draw(self) -> None:
        room = self.room
        self.set_options(
            Option(self.line(row, room, first=place == 0), disabled=row.is_heading)
            for place, row in enumerate(self.rows)
        )

    def line(self, row: Row, room: int, first: bool) -> Content:
        problem = (f"✕ {row.problem}", "$text-error") if row.problem else ""
        if row.is_heading:
            return Content.assemble("" if first else "\n", (row.label, "bold $text-accent"), "  ", problem)
        width = min(self.LABEL, room // 3)
        star = " *" if row.mandatory else ""
        label = Content.styled(row.label, "$foreground 60%").truncate(width - len(star), ellipsis=True)
        label = Content.assemble(label, (star, "$text-accent")).pad_right(max(width - label.cell_length - len(star), 0))
        value = Content.styled(row.value or ("" if problem else "–"), "" if row.value else "$foreground 40%")
        value = Content.assemble(value, "  " if row.value and problem else "", problem)
        return Content.assemble(label, "  ", value.truncate(room - width - 2, ellipsis=True))


class SubmissionScreen(ServerScreen):
    """A submission that is not finished, or one in the review that the reviewer may edit. Each change is saved."""

    AUTO_FOCUS = "#form"
    BINDINGS = [
        Binding("escape", "leave", "Back"),
        Binding("u", "upload", "Add a file"),
        Binding("delete,backspace", "delete", "Remove", key_display="del"),
        Binding("ctrl+s", "send", "Send"),
        *QUIET,
    ]

    def __init__(self, submission: Submission):
        super().__init__()
        self.submission = submission
        self.steps: list[SubmissionSection] = []
        self.forms: dict[str, SubmissionForm] = {}
        self.collection: DSpaceCollection | None = None
        self.sent_back = ""
        # The answer to each change has the whole submission, so they go one after the other
        self.saving = asyncio.Lock()
        self.uploading: Upload | None = None

    @property
    def phase(self) -> str:
        return "submission" if self.submission.type == "workspaceitem" else "workflow"

    def compose(self) -> ComposeResult:
        yield TopBar("mine")
        with Horizontal():
            yield FormList(id="form", classes="box")
            with Vertical(classes="side"):
                yield Static(id="state", classes="box", markup=False)
                yield Static(id="help", classes="box", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#form").border_title = "Submission" if self.phase == "submission" else "Edit"
        self.query_one("#state").border_title = "State"
        self.query_one("#help").border_title = "Help"
        self.action_reload()
        self.set_interval(0.2, self.show_upload)

    def show_session(self, session: Session | None) -> None:
        self.query_one(TopBar).show()
        # What is on the screen stays there for the next login
        if session:
            self.action_reload()

    def action_reload(self) -> None:
        self.start(self.load())

    async def load(self) -> None:
        answer = await self.fill(self.query_one("#form", FormList), self.find)
        if answer:
            self.submission, self.steps, self.forms, self.collection, self.sent_back = answer
            self.show()

    def find(self) -> tuple[Submission, list[SubmissionSection], dict[str, SubmissionForm], DSpaceCollection, str]:
        """Everything that the form needs, from the server."""
        client = self.client
        get = client.get_submission if self.phase == "submission" else client.get_workflow_item
        submission = get(self.submission.id)
        steps = client.get_submission_definition(submission.embedded["submissionDefinition"]["id"]).sections
        forms = {
            step.id: client.get_submission_form(step.id) for step in steps if step.sectionType == "submission-form"
        }
        history = objects.values(client.get_submission_item(submission), "dc.description.provenance")
        # DSpace only writes down there why a reviewer sent it back
        reason = history[-1].partition("reason: ")[2] if history and "Rejected by" in history[-1] else ""
        reason = re.sub(r" on \d{4}-\d\d-\d\dT\S+ \(GMT\)$", "", reason)
        return submission, steps, forms, client.get_submission_collection(submission), reason

    # What is on the screen

    def show(self) -> None:
        rows: list[Row] = []
        for step in self.steps:
            mode = fields.access(step.scope, step.visibility, self.phase)
            if mode != "hidden":
                rows += self.rows_of(step, can_change=mode != "readonly")
        self.query_one("#form", FormList).show(rows)
        self.show_state()
        self.refresh_bindings()

    def rows_of(self, step: SubmissionSection, can_change: bool) -> list[Row]:
        content = self.submission.sections.get(step.id)
        heading = Row(self.step_name(step), is_heading=True, problem=self.problem(f"/sections/{step.id}"))
        match step.sectionType:
            case "collection":
                # It is beside the form
                return []
            case "submission-form":
                return [heading, *self.field_rows(step, content or {}, can_change)]
            case "upload":
                return [heading, *self.file_rows(step, content or {}, can_change)]
            case "license":
                granted = bool((content or {}).get("granted"))
                text = "What the repository may do with the item. Press enter to read it."
                return [
                    heading,
                    Row(
                        "License of the repository",
                        "✓ Granted" if granted else "Not granted",
                        help=text,
                        open=(lambda: self.start(self.show_license(granted, can_change), "license")),
                    ),
                ]
            case "accessCondition":
                return [heading, *self.access_rows(step, content or {}, can_change)]
            case "duplicates":
                found = (content or {}).get("potentialDuplicates") or []
                names = [objects.one_line(duplicate.get("title")) for duplicate in found]
                return [heading, *(Row("Has almost the same title", name) for name in names)] if names else []
            case "identifiers":
                found = (content or {}).get("identifiers") or []
                values = [(entry.get("identifierType"), entry.get("value")) for entry in found]
                rows = [Row(objects.one_line(kind).upper(), objects.one_line(value)) for kind, value in values if value]
                return [heading, *rows] if rows else []
        return [heading, Row(ON_THE_WEB, "" if not content else "Has something")] if step.mandatory or content else []

    def step_name(self, step: SubmissionSection) -> str:
        same = [other for other in self.steps if other.sectionType == step.sectionType]
        name = STEPS.get(step.sectionType) or objects.readable(step.id)
        return f"{name} ({same.index(step) + 1} of {len(same)})" if len(same) > 1 else name

    def problem(self, path: str) -> str:
        """What the server says that is wrong with a part of the submission."""
        for error in self.submission.errors:
            if any(found == path or found.startswith(f"{path}/") and path.count("/") > 2 for found in error.paths):
                return PROBLEMS.get(error.message) or objects.readable(error.message.removeprefix("error.validation."))
        return ""

    def field_rows(self, step: SubmissionSection, content: dict, can_change: bool) -> list[Row]:
        types = [value.value for value in self.submission.metadata.get("dc.type", [])]
        rows = []
        for field in self.forms[step.id].fields:
            mode = fields.access(field.scope, field.visibility, self.phase)
            if mode == "hidden" or not fields.is_for(field, types):
                continue
            values = fields.values_of(field, content)
            text = "; ".join(objects.one_line(line) for line in fields.lines_of(field, values))
            problems = [self.problem(f"/sections/{step.id}/{option.metadata}") for option in field.selectableMetadata]
            row = {
                "label": fields.name(field),
                "value": text,
                "problem": next((found for found in problems if found), ""),
                "help": objects.one_line(field.hints),
                "mandatory": field.mandatory,
            }
            if fields.only_on_the_web(field, values):
                row["help"] = f"{row['help']} {ON_THE_WEB}.".strip()
            elif can_change and mode != "readonly":
                row["open"] = lambda field=field, values=values: self.edit(step, field, values)
            rows.append(Row(**row))
        return rows

    def file_rows(self, step: SubmissionSection, content: dict, can_change: bool) -> list[Row]:
        rows = []
        for file in (SubmissionFile(**found) for found in content.get("files") or []):
            details = [objects.file_size(file.sizeBytes), *(self.condition(found) for found in file.accessConditions)]
            if content.get("primary") == file.uuid:
                details.append("opens first")
            rows.append(
                Row(
                    self.file_name(file),
                    " · ".join(detail for detail in details if detail),
                    help="Press enter to describe it or to choose who can open it.",
                    open=(lambda file=file: self.change_file(step, file)) if can_change else None,
                    delete=(lambda file=file: self.remove_file(file)) if can_change else None,
                )
            )
        if can_change:
            rows.append(Row("+ Add a file", " ", help="From this computer.", open=self.action_upload))
        return rows

    @staticmethod
    def file_name(file: SubmissionFile) -> str:
        names = [objects.one_line(value.value) for value in file.metadata.get("dc.title", [])]
        return names[0] if names else "Without a name"

    @staticmethod
    def condition(found: AccessCondition) -> str:
        name = CONDITIONS.get(found.name) or objects.readable(found.name)
        if found.startDate:
            return f"{name.removesuffix(', from a day on')}, from {found.startDate}"
        return f"{name.removesuffix(', until a day')}, until {found.endDate}" if found.endDate else name

    def access_rows(self, step: SubmissionSection, content: dict, can_change: bool) -> list[Row]:
        conditions = [AccessCondition(**found) for found in content.get("accessConditions") or []]
        discoverable = content.get("discoverable")
        rows = [
            Row(
                "Who",
                ", ".join(self.condition(found) for found in conditions) or "As in the collection",
                help="Who can open the item once it is in the repository.",
                open=(lambda: self.start(self.choose_item_access(step), "access")) if can_change else None,
            )
        ]
        if discoverable is not None:
            change = lambda: self.change(self.client.set_submission_access, None, not discoverable)  # noqa: E731
            rows.append(
                Row(
                    "In the searches",
                    "Yes" if discoverable else "No, only for who has its address",
                    help="Whether people find it in the searches. Press enter to change it.",
                    open=change if can_change else None,
                )
            )
        return rows

    def show_state(self) -> None:
        missing = sum(len(error.paths) or 1 for error in self.submission.errors)
        lines = [Content.styled(objects.title(self.collection), "$text-secondary")]
        if self.phase == "workflow":
            lines.append(Content("In the review. What you change is saved at once."))
        elif missing:
            things = "1 thing is missing" if missing == 1 else f"{missing} things are missing"
            lines.append(Content.styled(f"○ {things}", "$text-warning"))
        else:
            lines.append(Content.styled("✓ Ready. Press ctrl+s to send it", "$text-success"))
        if self.sent_back:
            lines.append(Content.assemble(("\nSent back by a reviewer\n", "$text-warning"), self.sent_back))
        self.query_one("#state", Static).update(Content("\n").join(lines))

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        self.show_help()

    def show_help(self) -> None:
        row = self.query_one("#form", FormList).current
        self.query_one("#help", Static).update(row.help if row else "")
        self.refresh_bindings()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "send":
            return self.phase == "submission"
        if action == "delete":
            row = self.query_one("#form", FormList).current if self.is_mounted else None
            return row is not None and row.delete is not None
        if action == "upload":
            return any(step.sectionType == "upload" for step in self.steps)
        return True

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        row = self.query_one("#form", FormList).current
        if row and row.open:
            row.open()

    def action_delete(self) -> None:
        self.query_one("#form", FormList).current.delete()

    # Changing it

    async def save(self, function: Callable[..., Submission], *args: Any) -> None:
        """Do one change, after the ones before it."""
        async with self.saving:
            self.submission = await self.app.ask(function, self.submission, *args)
        self.show()

    def change(self, function: Callable[..., Submission], *args: Any) -> None:
        """The same, for a change that has no window to say what went wrong."""

        async def do() -> None:
            try:
                await self.save(function, *args)
            except ServerProblem as problem:
                self.notify(str(problem), title="Not saved", severity="error", markup=False)

        # Leaving a change in the middle would hide whether it was done
        self.run_worker(do(), group="change")

    def edit(self, step: SubmissionSection, field: FormField, values: fields.Values) -> None:
        async def send(new: fields.Values) -> None:
            patches = patches_of(f"/sections/{step.id}", self.submission.sections.get(step.id) or {}, new)
            if patches:
                await self.save(self.client.patch_submission, patches)

        self.app.push_screen(fields.editor(field, values, send))

    async def show_license(self, granted: bool, can_change: bool) -> None:
        try:
            text = (await self.app.ask(self.client.get_collection_license, self.collection)).text
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return
        if not can_change or self.phase != "submission":
            self.app.push_screen(Question("License", objects.clean(text), "Close"))
            return

        def answer(yes: bool | None) -> None:
            if yes:
                self.change(self.client.accept_submission_license, not granted)

        yes = "Take it back" if granted else "I grant this license"
        self.app.push_screen(Question("License", objects.clean(text), yes, loses_something=not granted), answer)

    # Files

    def action_upload(self) -> None:
        def upload(path: Path | None) -> None:
            if path:
                self.run_worker(self.upload(path), group="upload")

        self.app.push_screen(FileChooser(), upload)

    async def upload(self, path: Path) -> None:
        async with self.saving:
            try:
                with Upload(path) as file:
                    self.uploading = file
                    self.submission = await self.app.ask(
                        self.client.upload_submission_file, self.submission, file, path.name
                    )
            except (ServerProblem, OSError) as problem:
                self.notify(str(problem), title="Not uploaded", severity="error", markup=False)
            else:
                self.notify(path.name, title="Uploaded", markup=False)
            finally:
                self.uploading = None
        self.show()

    def show_upload(self) -> None:
        """How far the upload is."""
        text = ""
        if file := self.uploading:
            text = f"Uploading {file.path.name}  {file.part:.0%}"
        self.query_one("#form").border_subtitle = Content(text)

    def change_file(self, step: SubmissionSection, file: SubmissionFile) -> None:
        self.start(self.choose_change(step, file), "file")

    async def choose_change(self, step: SubmissionSection, file: SubmissionFile) -> None:
        try:
            form = await self.app.ask(self.client.get_submission_file_form, step.id)
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return
        content = self.submission.sections.get(step.id) or {}
        choices = {f"field {place}": f"{fields.name(field)}…" for place, field in enumerate(form.fields)}
        choices["access"] = "Who can open it…"
        # Before DSpace 8 a submission can't have one
        if "primary" in content:
            choices["primary"] = "Don't open it first" if content["primary"] == file.uuid else "Open it first"
        choices["remove"] = "Remove it…"

        def do(chosen: str | None) -> None:
            if chosen == "access":
                self.start(self.choose_file_access(step, file), "access")
            elif chosen == "primary":
                self.change(self.client.set_submission_primary_file, None if content["primary"] == file.uuid else file)
            elif chosen == "remove":
                self.remove_file(file)
            elif chosen:
                self.describe_file(step, file, form.fields[int(chosen.split()[1])])

        self.app.push_screen(Choice(self.file_name(file), choices), do)

    def describe_file(self, step: SubmissionSection, file: SubmissionFile, field: FormField) -> None:
        async def send(new: fields.Values) -> None:
            files = [found["uuid"] for found in self.submission.sections[step.id]["files"]]
            path = f"/sections/{step.id}/files/{files.index(file.uuid)}/metadata"
            if patches := patches_of(path, file.metadata, new):
                await self.save(self.client.patch_submission, patches)

        content = {metadata: [value.model_dump() for value in found] for metadata, found in file.metadata.items()}
        self.app.push_screen(fields.editor(field, fields.values_of(field, content), send))

    def remove_file(self, file: SubmissionFile) -> None:
        def remove(sure: bool | None) -> None:
            if sure:
                self.change(self.client.remove_submission_file, file)

        text = f"{self.file_name(file)}\n\nIt is deleted from the repository. The one on your computer stays."
        self.app.push_screen(Question("Remove this file", text, "Remove it", loses_something=True), remove)

    # Who can open it

    async def choose_file_access(self, step: SubmissionSection, file: SubmissionFile) -> None:
        options = await self.access_options(self.client.get_submission_upload_options, step)
        self.choose_access(
            options,
            file.accessConditions,
            "As the item",
            lambda conditions: self.save(self.client.set_submission_file_access, file, conditions),
        )

    async def choose_item_access(self, step: SubmissionSection) -> None:
        content = self.submission.sections.get(step.id) or {}
        options = await self.access_options(self.client.get_submission_access_options, step)
        self.choose_access(
            options,
            [AccessCondition(**found) for found in content.get("accessConditions") or []],
            "As in the collection",
            lambda conditions: self.save(self.client.set_submission_access, conditions),
        )

    async def access_options(self, get: Callable[..., Any], step: SubmissionSection) -> list[AccessConditionOption]:
        try:
            return (await self.app.ask(get, step.id)).accessConditionOptions or []
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return []

    def choose_access(
        self,
        options: list[AccessConditionOption],
        current: list[AccessCondition],
        default: str,
        send: Callable[[list[AccessCondition]], Any],
    ) -> None:
        by_name = {option.name: option for option in options}
        choices = {"": default} | {name: CONDITIONS.get(name) or objects.readable(name) for name in by_name}

        def choose(name: str | None) -> None:
            if name is None:
                return
            option = by_name.get(name)
            if option and (option.hasStartDate or option.hasEndDate):
                self.app.push_screen(DayEditor(choices[name], option, send))
            else:
                conditions = [AccessCondition(name=name)] if option else []
                self.run_worker(self.send_access(send, conditions), group="change")

        self.app.push_screen(Choice("Who can open it", choices, current[0].name if current else ""), choose)

    async def send_access(self, send: Callable[[list[AccessCondition]], Any], conditions: list) -> None:
        try:
            await send(conditions)
        except ServerProblem as problem:
            self.notify(str(problem), title="Not saved", severity="error", markup=False)

    # The end

    def action_leave(self) -> None:
        def leave(sure: bool | None) -> None:
            if sure:
                self.dismiss()

        if self.uploading:
            text = "The upload of a file is not finished. If you leave now, look here later whether it arrived."
            self.app.push_screen(Question("Leave", text, "Leave", loses_something=True), leave)
        else:
            self.dismiss()

    def action_send(self) -> None:
        form = self.query_one("#form", FormList)
        if not form.rows:
            return
        if self.uploading:
            self.notify("Wait until the file is uploaded.", severity="warning")
            return
        if self.submission.errors:
            wrong = form.first(lambda row: bool(row.problem))
            if wrong is None:
                heading = next((place for place, row in enumerate(form.rows) if row.problem), -1)
                wrong = min(heading + 1, len(form.rows) - 1)
            form.highlighted = wrong
            self.notify("Something is still missing. It is marked with ✕.", severity="warning")
            return

        def send(sure: bool | None) -> None:
            if sure:
                self.run_worker(self.send(), group="send", exclusive=True)

        title = next((objects.one_line(value.value) for value in self.submission.metadata.get("dc.title", [])), "")
        text = f"{title}\n\nIt goes to {objects.title(self.collection)}, and you can't change it after that."
        self.app.push_screen(Question("Send this submission", text, "Send it"), send)

    async def send(self) -> None:
        async with self.saving:
            try:
                in_review = await self.app.ask(self.client.submit, self.submission)
            except ServerProblem as problem:
                self.notify(str(problem), title="Not sent", severity="error", markup=False)
                self.action_reload()
                return
        self.notify("It waits for a review now." if in_review else "It is in the repository now.", title="Sent")
        self.dismiss()


class DayEditor(Editor):
    """The days when an access condition starts or ends."""

    def __init__(self, title: str, option: AccessConditionOption, send: Callable[[list[AccessCondition]], Any]):
        last = option.maxStartDate or option.maxEndDate
        super().__init__(title, f"The repository accepts until {last}." if last else "")
        self.option = option
        self.send = send

    def compose_fields(self) -> ComposeResult:
        if self.option.hasStartDate:
            yield Input(placeholder="From which day, such as 2030-01-31", id="start-day", classes="box")
        if self.option.hasEndDate:
            yield Input(placeholder="Until which day, such as 2030-01-31", id="end-day", classes="box")

    async def save(self) -> None:
        days: dict[str, date] = {}
        for widget in self.query(Input):
            most = self.option.maxStartDate if widget.id == "start-day" else self.option.maxEndDate
            try:
                day = date.fromisoformat(widget.value.strip())
            except ValueError:
                raise ValueError("Write the day as 2030-01-31.") from None
            if most and day > most:
                raise ValueError(f"The repository accepts until {most}.")
            days["startDate" if widget.id == "start-day" else "endDate"] = day
        await self.send([AccessCondition(name=self.option.name, **days)])


class Upload(io.FileIO):
    """A file that knows how much of it was read, to show how far its upload is."""

    def __init__(self, path: Path):
        super().__init__(path)
        self.path = path
        self.size = path.stat().st_size

    @property
    def part(self) -> float:
        try:
            return min(self.tell() / self.size, 1) if self.size else 1
        except ValueError:
            # It was closed just now
            return 1


def patches_of(path: str, content: dict[str, Any], new: fields.Values) -> list[MetadataPatch]:
    """What to tell the server so that the metadata fields have the new values."""
    patches = []
    for metadata, values in new.items():
        if values:
            sent = [value.model_dump(exclude_none=True, exclude={"place"}) for value in values]
            patches.append(MetadataPatch(op=PatchOperation.ADD, path=f"{path}/{metadata}", value=sent))
        elif content.get(metadata):
            patches.append(MetadataPatch(op=PatchOperation.REMOVE, path=f"{path}/{metadata}"))
    return patches


def item_of(submission: Submission) -> DSpaceObject:
    """What a submission says of its item, without another request."""
    return DSpaceObject(type="item", metadata=submission.metadata)
