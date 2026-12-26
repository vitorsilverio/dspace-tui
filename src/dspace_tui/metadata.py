"""All the metadata of an object, to change any of it."""

from dspace import DSpaceMetadataSchema
from dspace import DSpaceObject
from dspace import Metadata
from dspace import MetadataPatch
from dspace import PatchOperation
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Input
from textual.widgets import OptionList
from textual.widgets import TextArea

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.connection import none_failed
from dspace_tui.connection import together
from dspace_tui.dialogs import Editor
from dspace_tui.dialogs import Question
from dspace_tui.manage import NOT_NOW
from dspace_tui.manage import ManageList
from dspace_tui.manage import ManageScreen
from dspace_tui.manage import attempt
from dspace_tui.manage import fetch
from dspace_tui.manage import update
from dspace_tui.manage import values_in
from dspace_tui.rows import FormList
from dspace_tui.rows import Row


def is_virtual(value: Metadata) -> bool:
    """Whether it comes from an item that is related to this one."""
    return (value.authority or "").startswith("virtual::")


class ValueEditor(Editor):
    """A value of a metadata field, with its language."""

    MOST = 8

    def __init__(self, obj: DSpaceObject, field: str = "", place: int | None = None):
        super().__init__(field or "New value", "" if field else "Which field it is, what it says, and its language.")
        self.obj = obj
        self.field = field
        self.place = place
        self.old = values_in(obj, field)[place] if place is not None else None
        self.names: list[str] = []
        self.found: list[str] = []
        self.saved: DSpaceObject | None = None

    def compose_fields(self) -> ComposeResult:
        if not self.field:
            yield Input(placeholder="Such as dc.subject", id="field", classes="box", select_on_focus=False)
            names = OptionList(classes="box", markup=False)
            names.border_title = "Fields"
            names.display = False
            yield names
        text = TextArea(objects.clean(self.old.value) if self.old else "", classes="box")
        text.border_title = "Value"
        yield text
        language = objects.one_line(self.old.language) if self.old else ""
        widget = Input(language, placeholder="Such as en, or nothing", id="language", classes="box")
        widget.border_title = "Language"
        yield widget

    def on_mount(self) -> None:
        self.start = self.written
        if self.old:
            area = self.query_one(TextArea)
            area.focus()
            area.move_cursor(area.document.end)
        else:
            self.query_one("#field").border_title = "Field"
            self.run_worker(self.load_names())

    @property
    def written(self) -> tuple[str, str]:
        return self.query_one(TextArea).text.strip(), self.query_one("#language", Input).value.strip()

    @property
    def changed(self) -> bool:
        return self.written != self.start

    async def load_names(self) -> None:
        """The names of all the fields, so that the suggestions come at once."""
        client = self.app.client

        async def names(schema: DSpaceMetadataSchema) -> list[str]:
            fields = await every(client, client.get_metadata_fields(schema.prefix, size=100))
            return [
                ".".join(part for part in (schema.prefix, field.element, field.qualifier) if part) for field in fields
            ]

        async def ask() -> list[str]:
            schemas = await every(client, client.get_metadata_schemas(size=100))
            return sorted(name for found in none_failed(await together(names, schemas)) for name in found)

        try:
            self.names = await self.app.ask(ask)
        except ServerProblem as problem:
            self.say(str(problem), "$text-error")
        else:
            self.suggest()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "field":
            self.suggest()

    def suggest(self) -> None:
        text = self.query_one("#field", Input).value.strip().lower()
        found = [name for name in self.names if text in name] if text and text not in self.names else []
        # The ones that start with it are more likely
        self.found = sorted(found, key=lambda name: not name.startswith(text))[: self.MOST]
        widget = self.query_one(OptionList)
        widget.display = bool(self.found)
        widget.set_options(objects.one_line(name) for name in self.found)
        widget.highlighted = 0 if self.found else None

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.query_one("#field", Input).value = self.found[event.option_index]
        self.query_one(TextArea).focus()

    def submitted(self) -> None:
        if self.query("#field") and self.query_one("#field").has_focus:
            (self.query_one(OptionList) if self.found else self.query_one(TextArea)).focus()
        else:
            self.action_save()

    async def save(self) -> None:
        text, language = self.written
        if not text:
            raise ValueError("Write a value first.")
        client = self.app.client
        if self.old is None:
            field = self.query_one("#field", Input).value.strip().lower()
            if self.names and field not in self.names:
                raise ValueError("The repository has no field with this name.")
            value = Metadata(value=text, language=language or None)
            patch = MetadataPatch(op=PatchOperation.ADD, path=f"/metadata/{field}/-", value=value)
            self.field = field
        else:
            now = values_in(await self.app.ask(fetch, client, self.obj), self.field)
            if self.place >= len(now) or now[self.place] != self.old:
                raise ValueError(NOT_NOW)
            same = text == objects.clean(self.old.value).strip()
            # An authority is about the text that it came with
            value = (
                self.old.model_copy(update={"language": language or None})
                if same
                else Metadata(value=text, language=language or None)
            )
            patch = MetadataPatch(op=PatchOperation.REPLACE, path=f"/metadata/{self.field}/{self.place}", value=value)
        self.saved = await self.app.change(update, client, self.obj, [patch])


class MetadataList(ManageList):
    """The values of every field."""

    LABEL = 34


class MetadataScreen(ManageScreen):
    """Every field of an object with its values."""

    BINDINGS = [Binding("a", "add", "Add a value")]
    NAME = "Metadata"
    LIST = MetadataList

    async def load(self) -> None:
        obj = await self.fill(self.query_one("#form", FormList), fetch, self.client, self.obj)
        if obj:
            self.obj = obj
            self.show()

    def show(self) -> None:
        rows = [
            self.row(field, place, value)
            for field, found in sorted((self.obj.metadata or {}).items())
            for place, value in enumerate(found)
        ]
        self.show_rows(rows, "It has no metadata yet. Press a to add some.")

    def row(self, field: str, place: int, value: Metadata) -> Row:
        language = objects.one_line(value.language)
        # The list has no room for the longest names
        about = [f"{objects.one_line(field)}\n{objects.clean(value.value)}"]
        if language:
            about.append(f"Language: {language}")
        if value.authority:
            about.append(f"Authority: {objects.one_line(value.authority)}")
        can_change = not is_virtual(value)
        if not can_change:
            about.append("It comes from a related item, so change it there.")
        return Row(
            objects.one_line(field),
            objects.one_line(value.value) + (f"  [{language}]" if language else ""),
            help="\n\n".join(about),
            open=(lambda: self.edit(field, place)) if can_change else None,
            delete=(lambda: self.ask_remove(field, place)) if can_change else None,
        )

    def edit(self, field: str, place: int) -> None:
        self.write(ValueEditor(self.obj, field, place))

    def action_add(self) -> None:
        self.write(ValueEditor(self.obj))

    def write(self, editor: ValueEditor) -> None:
        def saved(done: bool | None) -> None:
            if done:
                self.obj = editor.saved
                self.show()
                if editor.place is None:
                    widget = self.query_one("#form", FormList)
                    names = [row.label for row in widget.rows]
                    # A new value goes after the others of its field
                    widget.highlighted = len(names) - 1 - names[::-1].index(editor.field)

        self.app.push_screen(editor, saved)

    def ask_remove(self, field: str, place: int) -> None:
        value = values_in(self.obj, field)[place]

        def remove(sure: bool | None) -> None:
            if sure:
                self.run_worker(self.do_remove(field, place, value), group="change")

        text = f"{objects.one_line(field)}\n\n{objects.clean(value.value)}"
        self.app.push_screen(Question("Remove this value", text, "Remove it", loses_something=True), remove)

    async def do_remove(self, field: str, place: int, value: Metadata) -> None:
        now: list[DSpaceObject] = []

        async def do() -> None:
            now.append(await fetch(self.client, self.obj))
            if values_in(now[0], field)[place : place + 1] == [value]:
                patch = MetadataPatch(op=PatchOperation.REMOVE, path=f"/metadata/{field}/{place}")
                now.append(await update(self.client, self.obj, [patch]))

        if await attempt(self, do):
            self.obj = now[-1]
            self.show()
            if len(now) == 1:
                self.notify("Someone else changed this field, so nothing was removed.", severity="warning")
