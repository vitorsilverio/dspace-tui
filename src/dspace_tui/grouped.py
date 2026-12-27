"""The fields of a submission that have other fields inside, such as an author with the institution of each."""

import re
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Sequence

from dspace import FormField
from dspace import Metadata
from dspace import SubmissionForm
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import OptionList

from dspace_tui import fields
from dspace_tui import objects
from dspace_tui.details import NOTHING
from dspace_tui.dialogs import Editor
from dspace_tui.rows import FormList
from dspace_tui.rows import Row

# What one of them has, by metadata field. The fields that are empty are not in it
Entry = dict[str, Metadata]


def is_group(field: FormField) -> bool:
    return field.input.get("type") in ("group", "inline-group") and len(field.selectableMetadata) == 1


def knows_groups(version: str | None) -> bool:
    """Whether a server takes the values of the fields inside. The ones before DSpace 10 say that they don't exist."""
    return not re.match(r"DSpace [789]\b", version or "")


def name_of_form(form: str, field: FormField) -> str:
    """The form with the fields inside, which has the name of the field in it."""
    return f"{form}-{field.selectableMetadata[0].metadata.replace('.', '-')}"


def fields_inside(form: SubmissionForm) -> list[FormField]:
    """Each one has a single value, since the place of a value says which entry it belongs to."""
    return [
        field.model_copy(update={"repeatable": False, "selectableMetadata": field.selectableMetadata[:1]})
        for field in form.fields
        if field.selectableMetadata
    ]


def metadata_of(field: FormField) -> str:
    return field.selectableMetadata[0].metadata


def entries_of(field: FormField, inside: Sequence[FormField], section: dict) -> list[Entry]:
    """What a step of a submission already has: the first values of all the fields are the first entry, and so on."""
    columns = {metadata_of(one): section.get(metadata_of(one)) or [] for one in inside}
    entries = []
    for place in range(len(section.get(metadata_of(field)) or [])):
        found = {name: Metadata(**values[place]) for name, values in columns.items() if place < len(values)}
        entries.append({name: value for name, value in found.items() if value.value != NOTHING})
    return entries


def values_of(inside: Sequence[FormField], entries: Sequence[Entry]) -> fields.Values:
    """The values of each field, with something in the place of the ones that an entry doesn't have."""
    return {
        metadata_of(one): [entry.get(metadata_of(one)) or Metadata(value=NOTHING) for entry in entries]
        for one in inside
    }


def line_of(field: FormField, inside: Sequence[FormField], entry: Entry) -> tuple[str, str]:
    """The name of an entry, and the rest of it."""
    main = metadata_of(field)
    rest = [entry[metadata_of(one)] for one in inside if metadata_of(one) in entry and metadata_of(one) != main]
    name = objects.one_line(entry[main].value) if main in entry else ""
    return name, " · ".join(objects.one_line(value.value) for value in rest)


def text_of(field: FormField, inside: Sequence[FormField], entries: Sequence[Entry]) -> str:
    lines = [line_of(field, inside, entry) for entry in entries]
    return "; ".join(f"{name} ({rest})" if rest else name for name, rest in lines)


class RowsEditor(Editor):
    """An editor with lines that open."""

    def compose_fields(self) -> ComposeResult:
        yield FormList(classes="box")

    def on_mount(self) -> None:
        self.show()

    def show(self) -> None:
        self.query_one(FormList).show(self.rows())
        self.refresh_bindings()

    def rows(self) -> list[Row]:
        return []

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if row := self.query_one(FormList).current:
            row.open()


class EntryEditor(RowsEditor):
    """One entry, with its fields. It is not on the server until the list is saved."""

    BINDINGS = [Binding("ctrl+s", "save", "Done", priority=True)]

    def __init__(self, field: FormField, inside: Sequence[FormField], entry: Entry, done: Callable[[Entry], None]):
        super().__init__(fields.name(field), "Press enter on each one to fill it in, and ctrl+s when it is done.")
        self.main = metadata_of(field)
        self.inside = inside
        self.before = entry
        self.entry = dict(entry)
        self.done = done

    @property
    def changed(self) -> bool:
        return self.entry != self.before

    def rows(self) -> list[Row]:
        return [
            Row(
                fields.name(field),
                objects.one_line(self.entry[metadata_of(field)].value) if metadata_of(field) in self.entry else "",
                mandatory=self.is_needed(field),
                open=lambda field=field: self.fill_in(field),
            )
            for field in self.inside
        ]

    def is_needed(self, field: FormField) -> bool:
        return field.mandatory or metadata_of(field) == self.main

    def fill_in(self, field: FormField) -> None:
        name = metadata_of(field)

        async def keep(new: fields.Values) -> None:
            self.entry.pop(name, None)
            if new[name]:
                self.entry[name] = new[name][0]
            self.show()

        self.app.push_screen(fields.editor(field, {name: [self.entry[name]]} if name in self.entry else {}, keep))

    async def save(self) -> None:
        for field in self.inside:
            if self.is_needed(field) and metadata_of(field) not in self.entry:
                raise ValueError(f"Fill in this one first: {fields.name(field)}.")
        self.done(self.entry)


class GroupEditor(RowsEditor):
    """All the entries of a field with others inside."""

    BINDINGS = [
        Binding("delete,backspace", "remove", "Remove", key_display="del"),
        Binding("shift+up", "move(-1)", "Move up"),
        Binding("shift+down", "move(1)", "Move down"),
    ]

    def __init__(
        self,
        field: FormField,
        inside: Sequence[FormField],
        entries: Sequence[Entry],
        save: Callable[[fields.Values], Awaitable[None]],
    ):
        super().__init__(fields.name(field), objects.one_line(field.hints))
        self.field = field
        self.inside = inside
        self.before = list(entries)
        self.entries = list(entries)
        self.send = save

    @property
    def changed(self) -> bool:
        return self.entries != self.before

    @property
    def place(self) -> int | None:
        """Which entry the cursor is on."""
        place = self.query_one(FormList).highlighted if self.query(FormList) else None
        return place if place is not None and place < len(self.entries) else None

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "remove":
            return self.place is not None
        if action == "move":
            return self.place is not None and 0 <= self.place + parameters[0] < len(self.entries)
        return super().check_action(action, parameters)

    def on_option_list_option_highlighted(self) -> None:
        self.refresh_bindings()

    def rows(self) -> list[Row]:
        rows = [
            Row(*line_of(self.field, self.inside, entry), open=lambda place=place: self.write(place))
            for place, entry in enumerate(self.entries)
        ]
        if self.field.repeatable or not self.entries:
            rows.append(Row("+ Add one", " ", open=lambda: self.write(len(self.entries))))
        return rows

    def write(self, place: int) -> None:
        def done(entry: Entry) -> None:
            self.entries[place : place + 1] = [entry]
            self.show()

        entry = self.entries[place] if place < len(self.entries) else {}
        self.app.push_screen(EntryEditor(self.field, self.inside, entry, done))

    def action_remove(self) -> None:
        del self.entries[self.place]
        self.show()

    def action_move(self, steps: int) -> None:
        place = self.place
        self.entries.insert(place + steps, self.entries.pop(place))
        self.show()
        self.query_one(FormList).highlighted = place + steps

    async def save(self) -> None:
        await self.send(values_of(self.inside, self.entries))
