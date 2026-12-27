"""The administration of the repository: people, groups, metadata fields and file formats."""

from collections.abc import Awaitable
from collections.abc import Callable
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceBitstreamFormat
from dspace import DSpaceObject
from dspace.dspace_objects import SupportLevel
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.content import Content
from textual.timer import Timer
from textual.widgets import Footer
from textual.widgets import Input
from textual.widgets import OptionList
from textual.widgets.option_list import Option

from dspace_tui import notify
from dspace_tui import objects
from dspace_tui import system
from dspace_tui.checkup import CONFIGURATION
from dspace_tui.checkup import Checkups
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.connection import metadata_fields
from dspace_tui.connection import together
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Form
from dspace_tui.dialogs import Question
from dspace_tui.entities import NEWEST
from dspace_tui.item import ItemScreen
from dspace_tui.manage import attempt
from dspace_tui.people import GroupScreen
from dspace_tui.people import PersonScreen
from dspace_tui.people import find_people
from dspace_tui.people import group_boxes
from dspace_tui.people import person_boxes
from dspace_tui.people import with_names
from dspace_tui.quality import Quality
from dspace_tui.sections import Record
from dspace_tui.sections import Section
from dspace_tui.sections import pick
from dspace_tui.session import Session
from dspace_tui.suggestions import Suggestions
from dspace_tui.texts import Texts
from dspace_tui.waiting import Waiting
from dspace_tui.widgets import QUIET
from dspace_tui.widgets import ResultList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

SUPPORT = {
    SupportLevel.SUPPORTED: "Supported: files stay usable in the future",
    SupportLevel.KNOWN: "Known: files are kept as they are",
    SupportLevel.UNKNOWN: "Unknown",
}


class People(Section):
    """The users of the repository."""

    name = "People"
    one = "person"
    hint = "Type a name or an email"
    lost = "They lose their login and their permissions. What they submitted stays."

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        found, total = await find_people(client, text, page, size)
        return [
            Record(
                person,
                objects.one_line(person.name) or "Without a name",
                objects.one_line(person.email),
                "" if person.canLogIn else "can't log in",
            )
            for person in found
        ], total

    def form(self, client: AsyncDSpaceClient, record: Record | None) -> Form:
        async def create(new: dict[str, Any]) -> DSpaceObject:
            # Some versions of DSpace would create a second one, and then neither can log in
            if await client.find_eperson_by_email(new["email"]):
                raise ServerProblem(f"{new['email']} already belongs to someone.")
            return await client.create_eperson(
                new["email"], new["first"], new["last"], new["login"], new["certificate"]
            )

        return Form(
            "New person", person_boxes(), create, "They choose a password with the link that you can send next."
        )

    def screen(self, record: Record, tab: str) -> ServerScreen:
        return PersonScreen(record.obj, tab)

    async def delete(self, client: AsyncDSpaceClient, obj: DSpaceObject) -> None:
        await client.delete_eperson(obj)


class Groups(Section):
    """The groups of people, which get most of the permissions."""

    name = "Groups"
    one = "group"
    hint = "Type a name"
    lost = "The people in it stay, but lose what the group may do."

    def may(self, session: Session) -> bool:
        return session.is_administrator

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        found = await client.find_eperson_groups(text, page=page, size=size)
        return [
            Record(
                group,
                name,
                objects.first(group, "dc.description") or ("" if name == group.name else objects.one_line(group.name)),
                "of the system" if group.permanent else "",
                "DSpace needs this group." if group.permanent else "",
            )
            for group, name in await with_names(client, found.objects)
        ], found.page.totalElements

    def form(self, client: AsyncDSpaceClient, record: Record | None) -> Form:
        async def create(new: dict[str, str]) -> DSpaceObject:
            alike = await every(client, client.find_eperson_groups(new["name"], size=100))
            if any(group.name == new["name"] for group in alike):
                raise ServerProblem("There is a group with this name already.")
            metadata = {"dc.description": new["description"]} if new["description"] else None
            return await client.create_eperson_group(new["name"], metadata)

        return Form("New group", group_boxes(), create)

    def screen(self, record: Record, tab: str) -> ServerScreen:
        return GroupScreen(record.obj, tab)

    async def delete(self, client: AsyncDSpaceClient, obj: DSpaceObject) -> None:
        await client.delete_eperson_group(obj)


class Fields(Section):
    """Every metadata field, from all the schemas."""

    name = "Metadata fields"
    group = "registries"
    one = "metadata field"
    lost = "The server refuses it while some item still uses it."

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        records = [
            Record(field, objects.one_line(field.full_name), objects.one_line(field.scopeNote))
            for field in await metadata_fields(client)
        ]
        return pick(records, text, page, size)

    def form(self, client: AsyncDSpaceClient, record: Record | None) -> Form:
        note = Box("What it is for", record.about if record else "")
        if record:

            async def update(new: dict[str, str]) -> DSpaceObject:
                return await client.update_metadata_field(record.obj.model_copy(update={"scopeNote": new["note"]}))

            return Form(record.title, {"note": note}, update, "The name of a field can't change.")

        async def create(new: dict[str, str]) -> DSpaceObject:
            parts = new["name"].split(".")
            schemas = {schema.prefix: schema for schema in await every(client, client.get_metadata_schemas(size=100))}
            return await client.create_metadata_field(
                schemas[parts[0]], parts[1], *parts[2:], scope_note=new["note"] or None
            )

        name = Box("Name, starting with its schema", hint="Such as dc.subject.local", required=True)
        return FieldForm("New metadata field", {"name": name, "note": note}, create)

    async def delete(self, client: AsyncDSpaceClient, obj: DSpaceObject) -> None:
        await client.delete_metadata_field(obj)


class FieldForm(Form):
    """A new metadata field, which needs a schema that exists."""

    async def save(self) -> None:
        parts = self.written["name"].split(".")
        if self.written["name"]:
            if len(parts) not in (2, 3) or not all(parts):
                raise ValueError("Write it as schema.element or schema.element.qualifier.")
            client = self.app.client
            schemas = await self.app.ask(every, client, client.get_metadata_schemas(size=100))
            if parts[0] not in {schema.prefix for schema in schemas}:
                raise ValueError(f"There is no schema {parts[0]}. Create it first, in Metadata schemas.")
        await super().save()


class Schemas(Section):
    """The sets of metadata fields."""

    name = "Metadata schemas"
    group = "registries"
    one = "metadata schema"
    lost = "All its fields are deleted with it."

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        found = await every(client, client.get_metadata_schemas(size=100))
        records = [Record(one, objects.one_line(one.prefix), objects.one_line(one.namespace)) for one in found]
        return pick(records, text, page, size)

    def form(self, client: AsyncDSpaceClient, record: Record | None) -> Form:
        namespace = Box(
            "Namespace, the address that identifies it",
            record.about if record else "",
            hint="Such as http://example.org/terms/",
            required=True,
        )
        if record:

            async def update(new: dict[str, str]) -> DSpaceObject:
                return await client.update_metadata_schema(
                    record.obj.model_copy(update={"namespace": new["namespace"]})
                )

            return Form(record.title, {"namespace": namespace}, update)
        prefix = Box("Prefix, which goes before the names of its fields", hint="Such as local", required=True)
        return Form(
            "New metadata schema",
            {"prefix": prefix, "namespace": namespace},
            lambda new: client.create_metadata_schema(new["prefix"], new["namespace"]),
        )

    async def delete(self, client: AsyncDSpaceClient, obj: DSpaceObject) -> None:
        await client.delete_metadata_schema(obj)


class Formats(Section):
    """The kinds of file that the repository recognizes."""

    name = "File formats"
    group = "registries"
    one = "file format"
    lost = "Its files stay, with an unknown format."

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        records = [
            Record(
                one,
                objects.one_line(one.shortDescription),
                " · ".join(
                    part
                    for part in (objects.one_line(one.mimetype), ", ".join(one.extensions), "internal" * one.internal)
                    if part
                ),
                one.supportLevel.lower(),
            )
            for one in await every(client, client.get_bitstream_formats(size=100))
        ]
        return pick(sorted(records, key=lambda one: one.title.lower()), text, page, size)

    def form(self, client: AsyncDSpaceClient, record: Record | None) -> Form:
        old = record.obj if record else DSpaceBitstreamFormat(shortDescription="", mimetype="")
        boxes = {
            "name": Box("Name", objects.one_line(old.shortDescription), required=True),
            "mimetype": Box("MIME type", objects.one_line(old.mimetype), hint="Such as image/png", required=True),
            "extensions": Box(
                "Extensions, with commas between them", ", ".join(old.extensions), hint="Such as jpg, jpeg"
            ),
            "description": Box("Description", objects.one_line(old.description)),
            "support": Box("Support", old.supportLevel, options={level.value: text for level, text in SUPPORT.items()}),
            "internal": Box("Internal, so readers don't see its files", old.internal),
        }

        async def send(new: dict[str, Any]) -> DSpaceObject:
            changed = old.model_copy(
                update={
                    "shortDescription": new["name"],
                    "mimetype": new["mimetype"],
                    "extensions": [text.strip(" .") for text in new["extensions"].split(",") if text.strip(" .")],
                    "description": new["description"] or None,
                    "supportLevel": SupportLevel(new["support"]),
                    "internal": new["internal"],
                }
            )
            return (
                await client.update_bitstream_format(changed)
                if record
                else await client.create_bitstream_format(changed)
            )

        return Form(record.title if record else "New file format", boxes, send)

    async def delete(self, client: AsyncDSpaceClient, obj: DSpaceObject) -> None:
        await client.delete_bitstream_format(obj)


class Hidden(Section):
    """The items that readers don't find. The usual searches don't have them, not even for an administrator."""

    name = "Withdrawn or hidden"
    group = "content"
    one = "item"
    hint = "Type words from the item"
    lost = "The item and its files are gone, and nobody can bring them back."
    creates = False

    async def find(self, client: AsyncDSpaceClient, text: str, page: int, size: int) -> tuple[list[Record], int]:
        words = "withdrawn:true OR discoverable:false"
        found = await client.search(
            query=f"({words}) AND ({text})" if text else words,
            configuration=CONFIGURATION,
            dso_type="item",
            sort=NEWEST,
            page=page,
            size=size,
        )
        return [
            Record(
                hit.object,
                objects.title(hit.object),
                "; ".join(objects.authors(hit.object)) or objects.about(hit.object),
                "withdrawn" if hit.object.withdrawn else "not in the searches",
            )
            for hit in found.hits
        ], found.page.totalElements

    def screen(self, record: Record, tab: str) -> ServerScreen:
        return ItemScreen(record.obj, tab)

    async def delete(self, client: AsyncDSpaceClient, obj: DSpaceObject) -> None:
        await client.delete_item(obj)


SECTIONS: list[Section] = [
    People(),
    Groups(),
    Fields(),
    Schemas(),
    Formats(),
    Waiting(),
    Checkups(),
    Hidden(),
    system.Processes(),
    system.Parts(),
    system.Alerts(),
    Texts(),
    system.Audit(),
    system.Reports(),
    Quality(),
    Suggestions(),
    notify.Services(),
    notify.Messages(),
]


class RecordList(ResultList):
    """What a section has, two lines each."""

    BINDINGS = [Binding("enter", "select", "Open")]

    def two_lines(self, item: Record, width: int) -> Content:
        name = Content.styled(item.title, "bold")
        name = name.truncate(width - len(item.note) - 1, ellipsis=True, pad=True)
        line = Content.assemble(name, " ", (item.note, item.note_style))
        about = Content.styled(item.about, "$foreground 60%").truncate(width, ellipsis=True)
        return Content.assemble(line, "\n", about) if item.about else line


class AdminScreen(ServerScreen):
    """The sections at the left side, and what the chosen one has at the right."""

    AUTO_FOCUS = "#sections"
    BINDINGS = [
        Binding("a", "add", "New"),
        Binding("f", "find", "Find"),
        Binding("delete", "delete", "Delete", key_display="del"),
        *QUIET,
    ]
    SIZE = 20
    # Long enough to type a word without asking on the way
    PAUSE = 0.3
    # How often to load what changes by itself
    AGAIN = 3

    def __init__(self):
        super().__init__()
        self.sections: list[Section] = []
        self.section: Section | None = None
        self.timer: Timer | None = None

    def compose(self) -> ComposeResult:
        yield TopBar("admin")
        with Horizontal():
            yield OptionList(id="sections", classes="box")
            with Vertical():
                yield Input(id="find", classes="box")
                yield RecordList(id="records", classes="box")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#sections").border_title = "Administration"
        self.show_sections()

    def show_session(self, session: Session | None) -> None:
        self.query_one(TopBar).show()
        self.show_sections()

    def show_sections(self) -> None:
        session = self.app.session
        allowed = [section for section in SECTIONS if session and section.may(session)]
        # What was there stays, so that it doesn't come and go
        self.sections = [section for section in allowed if not section.optional or section in self.sections]
        if any(section.optional for section in allowed):
            self.start(self.load_optional(allowed), "sections")
        self.draw_sections()

    async def load_optional(self, allowed: list[Section]) -> None:
        """Ask the server for the sections that not every server has."""
        optional = [section for section in allowed if section.optional]
        answers = await together(lambda section: self.app.ask(section.available, self.client), optional)
        has = {section for section, answer in zip(optional, answers, strict=True) if answer is True}
        sections = [section for section in allowed if not section.optional or section in has]
        if sections != self.sections:
            self.sections = sections
            self.draw_sections()

    def draw_sections(self) -> None:
        widget = self.query_one("#sections", OptionList)
        options: list[Option | None] = []
        for before, section in zip([None, *self.sections], self.sections, strict=False):
            # A line between the groups
            options += [None] if before and before.group != section.group else []
            options.append(Option(section.name))
        widget.set_options(options)
        if not self.sections:
            self.section = None
            self.query_one("#records", RecordList).say("Press l to log in as someone who may administer.")
            return
        # The highlight says which one to load
        widget.highlighted = self.sections.index(self.section) if self.section in self.sections else 0
        if self.section in self.sections:
            self.action_reload()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.id == "sections" and self.section is not self.sections[event.option_index]:
            self.section = self.sections[event.option_index]
            records = self.query_one("#records")
            records.border_title = self.section.name
            # What is there is something else, so it doesn't stay while this loads
            self.filled.discard(records)
            find = self.query_one("#find", Input)
            find.placeholder = self.section.hint
            with self.prevent(Input.Changed):
                find.value = ""
            self.start(self.load(), "records")

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == "sections":
            self.query_one("#records").focus()

    def on_input_changed(self) -> None:
        if self.timer:
            self.timer.stop()
        self.timer = self.set_timer(self.PAUSE, lambda: self.start(self.load(), "records"))

    def on_input_submitted(self) -> None:
        self.query_one("#records").focus()

    def action_reload(self) -> None:
        if self.section:
            self.start(self.load(self.query_one("#records", RecordList).page), "records")

    def on_result_list_page_turned(self, event: ResultList.PageTurned) -> None:
        self.start(self.load(event.page), "records")

    async def load(self, page: int = 0) -> None:
        widget, section = self.query_one("#records", RecordList), self.section
        text = self.query_one("#find", Input).value.strip()
        highlighted = widget.highlighted if page == widget.page else 0
        found = await self.fill(widget, section.find, self.client, text, page, self.SIZE)
        if found is None:
            return
        records, total = found
        if not records and page:
            # The last one of the last page is gone
            await self.load(page - 1)
            return
        widget.show(records, page, self.SIZE, total, "Nothing here with this name." if text else "Nothing here yet.")
        if records:
            widget.highlighted = min(highlighted or 0, len(records) - 1)
        self.refresh_bindings()
        if section.moves_on(records):
            self.timer = self.set_timer(self.AGAIN, self.look_again)

    def look_again(self) -> None:
        """For what changes by itself."""
        if self.is_current:
            self.action_reload()

    # Changing them

    @property
    def current(self) -> Record | None:
        widget = self.query_one("#records", RecordList)
        return widget.items[widget.highlighted] if widget.items and widget.highlighted is not None else None

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "delete":
            here = self.is_mounted and self.query_one("#records").has_focus and self.current is not None
            return here and self.section.deletes
        if action == "add":
            return self.section is not None and self.section.creates
        return self.section is not None if action == "find" else True

    def on_descendant_focus(self) -> None:
        self.refresh_bindings()

    def action_find(self) -> None:
        self.query_one("#find").focus()

    def on_result_list_item_chosen(self, event: ResultList.ItemChosen) -> None:
        self.open(event.item)

    def open(self, record: Record) -> None:
        if screen := self.section.screen(record, "admin"):
            self.app.push_screen(screen, lambda _: self.action_reload())
        else:
            self.app.push_screen(self.section.form(self.client, record), self.after_form)

    def after_form(self, done: bool | None) -> None:
        if done:
            self.action_reload()

    def action_add(self) -> None:
        def created(new: Any) -> None:
            record = Record(new, "", "")
            # A new person or group still needs who belongs to what, and a process has something to say
            if self.section.screen(record, "admin"):
                self.open(record)
            else:
                self.action_reload()

        self.section.add(self, created)

    def action_delete(self) -> None:
        record, section = self.current, self.section
        if record.stays:
            self.notify(record.stays, severity="warning")
            return

        def answer(yes: bool | None) -> None:
            if yes:
                self.run_worker(self.delete(section.delete, record), group="change")

        text = f"{record.title}\n\n{section.lost}"
        self.app.push_screen(Question(f"Delete this {section.one}", text, "Delete it", loses_something=True), answer)

    async def delete(self, function: Callable[..., Awaitable[None]], record: Record) -> None:
        await attempt(self, function, self.client, record.obj, done=f"{record.title} was deleted")
        self.action_reload()
