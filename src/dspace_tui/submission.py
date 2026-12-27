"""The form to describe an item, add its files and send it."""

import asyncio
import re
from collections.abc import Awaitable
from collections.abc import Callable
from contextlib import suppress
from datetime import date
from pathlib import Path
from typing import Any

from dspace import AccessCondition
from dspace import AccessConditionOption
from dspace import DSpaceApiError
from dspace import DSpaceCollection
from dspace import DSpaceObject
from dspace import FormField
from dspace import Metadata
from dspace import MetadataPatch
from dspace import PatchOperation
from dspace import Submission
from dspace import SubmissionFile
from dspace import SubmissionForm
from dspace import SubmissionSection
from dspace.dspace_objects import MetadataSecurity
from dspace.dspace_objects import NotifyService
from dspace.dspace_objects import SubmissionNotifyPattern
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.content import Content
from textual.widgets import Footer
from textual.widgets import Input
from textual.widgets import OptionList
from textual.widgets import Static

from dspace_tui import fields
from dspace_tui import grouped
from dspace_tui import notify
from dspace_tui import objects
from dspace_tui import special
from dspace_tui.commons import choose_license
from dspace_tui.connection import Refused
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import Upload
from dspace_tui.connection import every
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Editor
from dspace_tui.dialogs import FileChooser
from dspace_tui.dialogs import Question
from dspace_tui.linked import LinkEditor
from dspace_tui.linked import link
from dspace_tui.motion import uploading
from dspace_tui.relating import RelationsScreen
from dspace_tui.restricted import choose
from dspace_tui.restricted import keep_or_restrict
from dspace_tui.restricted import levels_for
from dspace_tui.restricted import levels_seen
from dspace_tui.restricted import restrictions
from dspace_tui.restricted import with_level
from dspace_tui.rows import FormList
from dspace_tui.rows import Row
from dspace_tui.session import Session
from dspace_tui.sources import choose_collection
from dspace_tui.widgets import QUIET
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
    "coarnotify": "Requests to other services",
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
    "error.validation.notRepeatable": "Only one value fits here",
    "error.validation.regex": "It doesn't have the right form",
    "error.validation.pattern": "It doesn't have the right form",
    "error.validation.custom-url.empty": "Missing",
    "error.validation.custom-url.invalid-characters": "It can only have letters, digits, - and _",
    "error.validation.custom-url.conflict": "Another item has it",
}
PHASES = {"workspaceitem": "submission", "workflowitem": "workflow", "edititem": "edit"}
TITLES = {"submission": "Submission", "workflow": "Edit", "edit": "Edit"}
CONDITIONS = {
    "openaccess": "Everyone",
    "embargo": "Everyone, from a day on",
    "lease": "Everyone, until a day",
    "administrator": "Only administrators",
}


def problem_name(message: str) -> str:
    return PROBLEMS.get(message) or objects.readable(message.removeprefix("error.validation."))


class SubmissionScreen(ServerScreen):
    """A submission that is not finished, one that a reviewer may edit, or an item that is in the repository.

    Each change is saved at once.
    """

    AUTO_FOCUS = "#form"
    BINDINGS = [
        Binding("escape", "leave", "Back"),
        Binding("u", "upload", "Add a file"),
        Binding("m", "move", "Move"),
        Binding("v", "restrict", "Who sees it"),
        Binding("delete,backspace", "delete", "Remove", key_display="del"),
        Binding("ctrl+s", "send", "Send"),
        *QUIET,
    ]

    def __init__(self, submission: Submission, tab: str = "mine"):
        super().__init__()
        self.tab = tab
        self.submission = submission
        self.steps: list[SubmissionSection] = []
        self.forms: dict[str, SubmissionForm] = {}
        self.collection: DSpaceCollection | None = None
        self.item: DSpaceObject | None = None
        self.sent_back = ""
        # Who the server lets choose for each field, and who sees each value now
        self.settings: MetadataSecurity | None = None
        self.levels: dict[str, list[int | None]] = {}
        # What can be asked from other services, each with who does it
        self.services: list[tuple[SubmissionNotifyPattern, list[NotifyService]]] = []
        # The answer to each change has the whole submission, so they go one after the other
        self.saving = asyncio.Lock()
        self.uploading: Upload | None = None

    @property
    def phase(self) -> str:
        return PHASES[self.submission.type]

    def compose(self) -> ComposeResult:
        yield TopBar(self.tab)
        with Horizontal():
            yield FormList(id="form", classes="box")
            with Vertical(classes="side"):
                yield Static(id="state", classes="box", markup=False)
                yield Static(id="help", classes="box", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#form").border_title = TITLES[self.phase]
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

    async def find(
        self,
    ) -> tuple[Submission, list[SubmissionSection], dict[str, SubmissionForm], DSpaceCollection, str]:
        """Everything that the form needs, from the server."""
        client = self.client
        submission = await self.get(self.submission.id)
        definition, item, collection = await asyncio.gather(
            client.get_submission_definition(submission.embedded["submissionDefinition"]["id"]),
            client.get_submission_item(submission),
            client.get_submission_collection(submission),
        )
        self.item = item
        steps = definition.sections
        with_form = [step.id for step in steps if step.sectionType == "submission-form"]
        forms = {name: await self.find_form(name) for name in with_form}
        for name, form in list(forms.items()) if grouped.knows_groups(client.api_info.dspaceVersion) else ():
            for field in filter(grouped.is_group, form.fields):
                # A field whose form is not in the settings of the server stays as one that can't be changed here
                with suppress(DSpaceApiError):
                    forms[grouped.name_of_form(name, field)] = await self.find_form(grouped.name_of_form(name, field))
        self.settings = await restrictions(client, item)
        await self.read_levels()
        if any(step.sectionType == "coarnotify" for step in steps):
            self.services = await self.find_services()
        # An item in the repository keeps it, and nobody waits for a change any more
        history = objects.values(item, "dc.description.provenance") if self.phase != "edit" else []
        # DSpace only writes down there why a reviewer sent it back
        reason = history[-1].partition("reason: ")[2] if history and "Rejected by" in history[-1] else ""
        reason = re.sub(r" on \d{4}-\d\d-\d\dT\S+ \(GMT\)$", "", reason)
        return submission, steps, forms, collection, reason

    async def read_levels(self) -> None:
        self.levels = await levels_seen(self.client, self.item) if self.settings else {}

    async def get(self, number: int | str) -> Submission:
        """The submission as it is now."""
        client = self.client
        if self.phase == "edit":
            return await client.get_edit_item(*number.split(":"))
        return await (client.get_submission if self.phase == "submission" else client.get_workflow_item)(number)

    async def find_form(self, name: str) -> SubmissionForm:
        """The fields of a step.

        DSpace can answer with another form when it is asked for two at the same time, by this app or by someone else.
        """
        for _ in range(3):
            form = await self.client.get_submission_form(name)
            if form.id == name:
                break
        return form

    async def find_services(self) -> list[tuple[SubmissionNotifyPattern, list[NotifyService]]]:
        client = self.client
        patterns = (await client.get_submission_notify_options()).patterns
        found = await together(lambda one: every(client, client.find_notify_services(one.pattern, size=100)), patterns)
        return [(pattern, some) for pattern, some in zip(patterns, none_failed(found), strict=True) if some]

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
            case "cclicense":
                return [heading, self.commons_row(content or {}, can_change)]
            case "accessCondition":
                return [heading, *self.access_rows(step, content or {}, can_change)]
            case "duplicates":
                found = (content or {}).get("potentialDuplicates") or []
                names = [objects.one_line(duplicate.get("title")) for duplicate in found]
                return [heading, *(Row("Has almost the same title", name) for name in names)] if names else []
            case "coarnotify":
                return [heading, *self.request_rows(content or {}, can_change)] if self.services else []
            case "custom-url":
                return [heading, *self.address_rows(step, content or {}, can_change)]
            case "opfPolicy" | "sherpaPolicy":
                return [heading, *self.policy_rows(step, content or {}, can_change)]
            case "identifiers":
                found = (content or {}).get("identifiers") or []
                values = [(entry.get("identifierType"), entry.get("value")) for entry in found]
                rows = [Row(objects.one_line(kind).upper(), objects.one_line(value)) for kind, value in values if value]
                return [heading, *rows] if rows else []
        return [heading, Row(ON_THE_WEB, "" if not content else "Has something")] if step.mandatory or content else []

    def address_rows(self, step: SubmissionSection, content: dict, can_change: bool) -> list[Row]:
        path = f"/sections/{step.id}"
        page = special.page_address(self.client.api_info.dspaceUI, objects.kind(self.item), "")

        async def send(new: str) -> None:
            if patches := special.address_patches(path, content, new, self.phase == "edit"):
                await self.save(self.client.patch_submission, patches)

        def edit() -> None:
            self.app.push_screen(special.address_form(content, page, send))

        def forget(place: int) -> None:
            patch = MetadataPatch(op=PatchOperation.REMOVE, path=f"{path}/{special.OLD}/{place}")
            self.change(self.client.patch_submission, [patch])

        now = objects.one_line(content.get("url"))
        old = [objects.one_line(one) for one in content.get(special.OLD) or []]
        return [
            Row(
                "Last part of the address",
                now,
                help=f"{page}{now}" if now else "People find the item in an address that is easy to remember.",
                problem=self.problem(f"{path}/url"),
                open=edit if can_change else None,
            ),
            *(
                Row(
                    "An old one",
                    one,
                    help=f"{page}{one}\n\nIt goes to the new address. Press del to let it go.",
                    delete=(lambda place=place: forget(place)) if can_change else None,
                )
                for place, one in enumerate(old)
            ),
        ]

    def policy_rows(self, step: SubmissionSection, content: dict, can_change: bool) -> list[Row]:
        patch = MetadataPatch(op=PatchOperation.REMOVE, path=f"/sections/{step.id}/retrievalTime")
        again = Row(
            "Ask again",
            f"Last time on {str(content['retrievalTime'])[:10]}" if content.get("retrievalTime") else " ",
            help="Ask Open Policy Finder again, after the publisher changed something.",
            open=lambda: self.change(self.client.patch_submission, [patch]),
        )
        return [*special.policy_rows(content), *([again] if can_change and content else [])]

    def commons_row(self, content: dict, can_change: bool) -> Row:
        address, name = content.get("uri"), objects.one_line(content.get("rights"))

        def chosen(new: str | None) -> None:
            self.change(self.client.set_submission_cc_license, new)

        return Row(
            "License for the readers",
            (name or objects.one_line(address)) if address else "None",
            help="What others may do with your work, such as sharing or changing it."
            + (f"\n\n{objects.one_line(address)}" if address else ""),
            open=(lambda: self.start(choose_license(self, bool(address), chosen), "license")) if can_change else None,
        )

    def step_name(self, step: SubmissionSection) -> str:
        same = [other for other in self.steps if other.sectionType == step.sectionType]
        name = STEPS.get(step.sectionType) or objects.readable(step.id)
        return f"{name} ({same.index(step) + 1} of {len(same)})" if len(same) > 1 else name

    def problem(self, path: str) -> str:
        """What the server says that is wrong with a part of the submission."""
        for error in self.submission.errors:
            if any(found == path or found.startswith(f"{path}/") and path.count("/") > 2 for found in error.paths):
                return problem_name(error.message)
        return ""

    def field_rows(self, step: SubmissionSection, content: dict, can_change: bool) -> list[Row]:
        types = [value.value for value in self.submission.metadata.get("dc.type", [])]
        rows = []
        for field in self.forms[step.id].fields:
            mode = fields.access(field.scope, field.visibility, self.phase)
            if mode == "hidden" or not fields.is_for(field, types):
                continue
            values = fields.values_of(field, content)
            inside = self.fields_inside(step, field)
            text = "; ".join(objects.one_line(line) for line in fields.lines_of(field, values))
            if inside:
                text = grouped.text_of(field, inside, grouped.entries_of(field, inside, content))
            if fields.takes_items(field) and not field.selectableMetadata:
                name = f"relation.{field.selectableRelationship.relationshipType}"
                count = len((self.item.metadata or {}).get(name, []))
                text = "" if not count else "1 item" if count == 1 else f"{count:,} items"
            names = [option.metadata for one in (field, *inside) for option in one.selectableMetadata]
            if text and any(self.levels.get(name, [None])[:1][0] for name in names if content.get(name)):
                text += "  · restricted"
            problems = [self.problem(f"/sections/{step.id}/{name}") for name in names]
            row = {
                "label": fields.name(field),
                "value": text,
                "problem": next((found for found in problems if found), ""),
                "help": objects.one_line(field.hints),
                "mandatory": field.mandatory,
            }
            restricted = [name for name in names if levels_for(self.settings, name)]
            if can_change and restricted and any(content.get(name) for name in restricted):
                row["what"] = (step.id, restricted)
            if fields.only_on_the_web(field, values) or (grouped.is_group(field) and not inside):
                row["help"] = f"{row['help']} {ON_THE_WEB}.".strip()
            elif can_change and mode != "readonly":
                row["open"] = lambda field=field, values=values: self.edit(step, field, values)
            rows.append(Row(**row))
        return rows

    def fields_inside(self, step: SubmissionSection, field: FormField) -> list[FormField]:
        """The fields that a field has inside, which only a few have."""
        form = self.forms.get(grouped.name_of_form(step.id, field)) if grouped.is_group(field) else None
        return grouped.fields_inside(form) if form else []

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

    def request_rows(self, content: dict, can_change: bool) -> list[Row]:
        """What other services are asked for when the item is in the repository, such as a review."""
        rows = []
        for pattern, services in self.services:
            chosen = content.get(pattern.pattern) or []
            names = [objects.one_line(one.name) for one in services if one.id in chosen]
            rows.append(
                Row(
                    notify.pattern_name(pattern.pattern),
                    ", ".join(names) or "Don't ask for it",
                    help="Another service gets the request when the item is in the repository.\n\n"
                    + "\n\n".join(f"{one.name}\n{one.description or ''}".strip() for one in services),
                    open=(lambda one=pattern, all=services, ids=chosen: self.choose_service(one, all, ids))
                    if can_change
                    else None,
                )
            )
        return rows

    def choose_service(self, pattern: SubmissionNotifyPattern, services: list[NotifyService], ids: list[int]) -> None:
        choices = {str(one.id): f"{'✓' if one.id in ids else ' '} {objects.one_line(one.name)}" for one in services}

        def chosen(which: str | None) -> None:
            if which is None:
                return
            one = int(which)
            # Choosing it again takes it out
            others = [other for other in ids if other != one] if pattern.multipleRequest else []
            new = others if one in ids else [*others, one]
            self.change(self.client.set_submission_notify_services, pattern.pattern, new)

        self.app.push_screen(Choice(notify.pattern_name(pattern.pattern), choices), chosen)

    def show_state(self) -> None:
        missing = sum(len(error.paths) or 1 for error in self.submission.errors)
        lines = [Content.styled(objects.title(self.collection), "$text-secondary")]
        if self.phase == "edit":
            lines.append(Content("In the repository. What you change is saved at once, and everyone sees it."))
            if missing:
                lines.append(Content.styled("○ Something is missing. It is marked with ✕", "$text-warning"))
        elif self.phase == "workflow":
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
        if action in ("send", "move"):
            return self.phase == "submission"
        if action == "delete":
            row = self.query_one("#form", FormList).current if self.is_mounted else None
            return row is not None and row.delete is not None
        if action == "upload":
            return any(step.sectionType == "upload" for step in self.steps)
        if action == "restrict":
            row = self.query_one("#form", FormList).current if self.is_mounted else None
            return row is not None and row.what is not None
        return True

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        row = self.query_one("#form", FormList).current
        if row and row.open:
            row.open()

    def action_delete(self) -> None:
        self.query_one("#form", FormList).current.delete()

    # Changing it

    def action_move(self) -> None:
        """Submit it to another collection, whose form can have other fields."""

        async def move(submission: Submission, collection: DSpaceCollection) -> Submission:
            step = next(step.id for step in self.steps if step.sectionType == "collection")
            patch = MetadataPatch(op=PatchOperation.REPLACE, path=f"/sections/{step}", value=collection.uuid)
            return await self.client.patch_submission(submission, [patch])

        async def do(collection: DSpaceCollection) -> None:
            try:
                await self.save(move, collection)
            except ServerProblem as problem:
                self.notify(str(problem), title="Not moved", severity="error", markup=False)
            else:
                self.action_reload()

        choose_collection(self, "Submit to", "", lambda one: self.run_worker(do(one), group="change"))

    def action_restrict(self) -> None:
        """Choose who sees the values of a field."""
        step, names = self.query_one("#form", FormList).current.what
        content = self.submission.sections.get(step) or {}
        names = [name for name in names if content.get(name)]

        def chosen(level: int) -> None:
            patches = []
            for name in names:
                values = [Metadata(**value) for value in content[name]]
                patch = MetadataPatch(op=PatchOperation.ADD, path=f"/sections/{step}/{name}", value=values)
                patches.append(with_level(patch, *[level] * len(values)))
            self.change(self.client.patch_submission, patches)

        now = next(iter(self.levels.get(names[0], [])), None)
        choose(self.app, names[0], levels_for(self.settings, names[0]), now, chosen)

    def restricting(self, patches: list[MetadataPatch], content: dict[str, Any]) -> list[MetadataPatch]:
        """The same changes, with who sees each value in the fields where the server lets choose it."""
        found = []
        for patch in patches:
            name = patch.path.rsplit("/", 1)[1]
            before = [value["value"] for value in content.get(name) or []]
            found.append(keep_or_restrict(patch, levels_for(self.settings, name), before, self.levels.get(name, [])))
        return found

    async def save(self, function: Callable[..., Awaitable[Submission]], *args: Any) -> None:
        """Do one change, after the ones before it."""
        async with self.saving:
            try:
                self.submission = await self.app.change(function, self.submission, *args)
            except Refused as refused:
                # It also says what was wrong before
                old = {(error.message, path) for error in self.submission.errors for path in error.paths}
                new = dict.fromkeys(problem_name(name) for name, path in refused.problems if (name, path) not in old)
                raise ServerProblem(". ".join(new) or str(refused)) from refused
            if self.settings:
                await self.app.ask(self.read_levels)
        self.show()

    def change(self, function: Callable[..., Awaitable[Submission]], *args: Any) -> None:
        """The same, for a change that has no window to say what went wrong."""

        async def do() -> None:
            try:
                await self.save(function, *args)
            except ServerProblem as problem:
                self.notify(str(problem), title="Not saved", severity="error", markup=False)

        # Leaving a change in the middle would hide whether it was done
        self.run_worker(do(), group="change")

    def edit(self, step: SubmissionSection, field: FormField, values: fields.Values) -> None:
        if fields.takes_items(field):
            self.edit_items(step, field, values)
            return

        inside = self.fields_inside(step, field)
        values, others = (values, {}) if inside else fields.one_of(field, values)

        async def send(new: fields.Values) -> None:
            content = self.submission.sections.get(step.id) or {}
            if others:
                new = {name: [*new.get(name, []), *others.get(name, [])] for name in {**new, **others}}
            patches = self.restricting(patches_of(f"/sections/{step.id}", content, new), content)
            if patches:
                await self.save(self.client.patch_submission, patches)

        if inside:
            entries = grouped.entries_of(field, inside, self.submission.sections.get(step.id) or {})
            self.app.push_screen(grouped.GroupEditor(field, inside, entries, send))
        else:
            note = "The other values stay as they are." if others else ""
            self.app.push_screen(fields.editor(field, values, send, note))

    def edit_items(self, step: SubmissionSection, field: FormField, values: fields.Values) -> None:
        """A field whose values can be other items."""
        if not field.selectableMetadata:
            # It has nothing to write
            screen = RelationsScreen(self.item, "mine", field.selectableRelationship.relationshipType)
            self.app.push_screen(screen, lambda _: self.action_reload())
            return
        metadata = field.selectableMetadata[0].metadata

        async def change(submission: Submission, new: fields.Values) -> Submission:
            client = self.client
            before = fields.values_of(field, (await self.get(submission.id)).sections.get(step.id) or {})
            wanted = await link(client, self.item, field, before.get(metadata, []), new[metadata])
            submission = await self.get(submission.id)
            content = submission.sections.get(step.id) or {}
            patches = self.restricting(patches_of(f"/sections/{step.id}", content, {metadata: wanted}), content)
            return await client.patch_submission(submission, patches) if patches else submission

        async def send(new: fields.Values) -> None:
            await self.save(change, new)

        self.app.push_screen(LinkEditor(field, values, send, objects.kind(self.item)))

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
        client = self.client

        async def send(file: Upload) -> Submission:
            # Closed here, because this goes on when the person leaves the screen
            with file:
                return await client.upload_submission_file(self.submission, file, path.name)

        async with self.saving:
            try:
                self.uploading = Upload(path)
                self.submission = await self.app.change(send, self.uploading)
            except (ServerProblem, OSError) as problem:
                self.notify(str(problem), title="Not uploaded", severity="error", markup=False)
            else:
                self.notify(path.name, title="Uploaded", markup=False)
            finally:
                self.uploading = None
        self.show()

    def show_upload(self) -> None:
        """How far the upload is."""
        file = self.uploading
        self.query_one("#form").border_subtitle = uploading(self, file) if file else ""

    def change_file(self, step: SubmissionSection, file: SubmissionFile) -> None:
        self.start(self.choose_change(step, file), "file")

    async def choose_change(self, step: SubmissionSection, file: SubmissionFile) -> None:
        try:
            form = await self.app.ask(self.client.get_submission_file_form, step.id)
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return
        content = self.submission.sections.get(step.id) or {}
        choices = {
            f"field {place}": f"{fields.name(field)}…"
            for place, field in enumerate(form.fields)
            if not grouped.is_group(field)
        }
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
                in_review = await self.app.change(self.client.submit, self.submission)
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
