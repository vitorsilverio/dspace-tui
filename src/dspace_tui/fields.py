"""The fields of a submission form: what they have, and the ways to fill them in."""

import re
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Sequence
from datetime import date

from dspace import FormField
from dspace import Metadata
from dspace import VocabularyEntry
from textual.app import ComposeResult
from textual.content import Content
from textual.timer import Timer
from textual.widgets import Input
from textual.widgets import OptionList
from textual.widgets import TextArea
from textual.widgets.option_list import Option

from dspace_tui import objects
from dspace_tui.checks import is_virtual
from dspace_tui.connection import ServerProblem
from dspace_tui.dialogs import Editor

# The values of the metadata fields that a form field fills in, which are more than one when the person chooses among
# them, as with the kinds of identifier
Values = dict[str, list[Metadata]]
Save = Callable[[Values], Awaitable[None]]

# Goes between two values that have lines of their own
SEPARATOR = "---"
# What DSpace gives to a value that someone chose from an authority
ACCEPTED = 600


def is_long(field: FormField) -> bool:
    return field.input.get("type") == "textarea"


def name(field: FormField) -> str:
    fallback = field.selectableMetadata[0].metadata if field.selectableMetadata else "Relationship"
    return objects.one_line(field.label) or objects.one_line(fallback)


def is_for(field: FormField, types: Sequence[str]) -> bool:
    """Whether the field is for these types of publication."""
    return not field.typeBind or any(kind in field.typeBind for kind in types)


def access(scope: str | None, visibility: dict[str, str | None] | None, phase: str) -> str:
    """What people may do with a field or a step in this phase, which is submission or workflow.

    The answer is "", "readonly" or "hidden".
    """
    is_main = scope is None or scope.lower() == phase
    return ((visibility or {}).get("main" if is_main else "other") or "").lower().replace("-", "")


def takes_items(field: FormField) -> bool:
    """Whether the values can be other items, such as the people who wrote a publication."""
    return field.selectableRelationship is not None and len(field.selectableMetadata) < 2


def only_on_the_web(field: FormField, values: Values) -> bool:
    """Whether this app can't fill it in, because it has items beside several kinds of value."""
    if takes_items(field):
        return False
    return not field.selectableMetadata or any(is_virtual(value) for found in values.values() for value in found)


def values_of(field: FormField, section: dict) -> Values:
    """What a step of a submission already has for a field."""
    return {
        option.metadata: [Metadata(**value) for value in section[option.metadata]]
        for option in field.selectableMetadata
        if section.get(option.metadata)
    }


def one_of(field: FormField, values: Values) -> tuple[Values, Values]:
    """The value for a field where only one fits, and the others.

    An item can have more than the form expects, such as its title in another language. They stay as they are.
    """
    found = [(metadata, value) for metadata, some in values.items() for value in some]
    if field.repeatable or len(found) < 2:
        return values, {}
    first = found[0][0]
    return {first: values[first][:1]}, {**values, first: values[first][1:]}


def lines_of(field: FormField, values: Values) -> list[str]:
    """Each value as a person reads it."""
    labels = {option.metadata: objects.one_line(option.label) for option in field.selectableMetadata}
    several = len(labels) > 1
    return [
        (f"{labels[metadata] or metadata}: " if several else "") + objects.clean(value.value).strip()
        for metadata, found in values.items()
        for value in found
    ]


def read(field: FormField, texts: Sequence[str], known: dict[str, Metadata], old: Sequence[Metadata] = ()) -> Values:
    """The values that a person wrote, one in each text. The known ones keep what else the server said of them.

    When there are as many as before, the ones with another text are in the language of the old ones.
    """
    options = field.selectableMetadata
    language = field.languageCodes[0].get("code") if field.languageCodes else None
    values: Values = {option.metadata: [] for option in options}
    texts = [text.strip() for text in texts if text.strip()]
    if len(texts) > 1 and not field.repeatable:
        raise ValueError("Only one value fits here.")
    languages = [one.language for one in old] if len(old) == len(texts) else [language] * len(texts)
    for text, language in zip(texts, languages, strict=True):
        metadata = options[0].metadata
        if len(options) > 1:
            label, colon, rest = text.partition(":")
            found = [
                option.metadata
                for option in options
                if label.strip().lower() in (objects.one_line(option.label).lower(), option.metadata)
            ]
            if not colon or not found or not rest.strip():
                labels = ", ".join(objects.one_line(option.label) or option.metadata for option in options)
                raise ValueError(f"Write the kind and a colon before each value, such as ISSN: 1234-5678. {labels}")
            metadata = found[0]
            value = known.get(text) or Metadata(value=rest.strip(), language=language)
        else:
            value = known.get(text) or Metadata(value=text, language=language)
        if field.input.get("type") == "date" and text not in known:
            check_date(value.value)
        values[metadata].append(value)
    return values


def check_date(text: str) -> None:
    """The server takes any text as a date, and then nobody finds the item by it."""
    try:
        if not re.fullmatch(r"\d{4}(-\d\d(-\d\d)?)?", text):
            raise ValueError
        date.fromisoformat(text + "-01-01"[len(text) - 4 :])
    except ValueError:
        raise ValueError("Write the date as 2026, 2026-05 or 2026-05-31.") from None


class TextEditor(Editor):
    """The values of a field as text, with suggestions when it has a vocabulary."""

    # Long enough to type a word without asking on the way
    PAUSE = 0.3

    def __init__(self, field: FormField, values: Values, save: Save):
        self.field = field
        self.lines = lines_of(field, values)
        self.old = found = [value for of_field in values.values() for value in of_field]
        # What the server said of each value, by its text
        self.known = dict(zip(self.lines, found, strict=True))
        self.one_by_one = field.repeatable or len(field.selectableMetadata) > 1
        hints = [" ".join(objects.clean(re.sub(r"<[^>]*>", "", field.hints or "")).split())]
        if len(field.selectableMetadata) > 1:
            kinds = ", ".join(objects.one_line(option.label) or option.metadata for option in field.selectableMetadata)
            hints.append(f"Write the kind and a colon before each value. The kinds are {kinds}.")
        if is_long(field) and field.repeatable:
            hints.append(f"Put a line with {SEPARATOR} between two values.")
        elif self.one_by_one and field.repeatable:
            hints.append("Write one in each line.")
        if field.input.get("type") == "date":
            hints.append("Write it as 2026, 2026-05 or 2026-05-31.")
        super().__init__(name(field), "\n".join(hint for hint in hints if hint))
        self.send = save
        vocabularies = [option.controlledVocabulary for option in field.selectableMetadata]
        self.vocabulary = vocabularies[0] if len(vocabularies) == 1 else None
        self.suggestions: list[VocabularyEntry] = []
        self.timer: Timer | None = None

    @property
    def in_lines(self) -> bool:
        return self.one_by_one and not is_long(self.field)

    def compose_fields(self) -> ComposeResult:
        if self.in_lines:
            yield TextArea("\n".join(objects.one_line(line) for line in self.lines), classes="box")
        elif is_long(self.field):
            yield TextArea(f"\n{SEPARATOR}\n".join(self.lines), classes="box long")
        else:
            # Selecting the text would make the first key delete it
            text = "; ".join(objects.one_line(line) for line in self.lines)
            yield Input(text, classes="box", select_on_focus=False)
        suggestions = OptionList(classes="box", markup=False)
        suggestions.border_title = "Suggestions"
        suggestions.display = False
        yield suggestions

    def on_mount(self) -> None:
        self.known |= {objects.one_line(line): value for line, value in self.known.items()}
        self.start_text = self.text
        area = self.query(TextArea)
        if area:
            area.first().move_cursor(area.first().document.end)

    @property
    def text(self) -> str:
        area = self.query(TextArea)
        return area.first().text if area else self.query_one(Input).value

    @property
    def changed(self) -> bool:
        return self.text != self.start_text

    async def save(self) -> None:
        if self.in_lines:
            texts = self.text.split("\n")
        elif is_long(self.field) and self.field.repeatable:
            texts = re.split(rf"^{SEPARATOR}$", self.text, flags=re.MULTILINE)
        else:
            texts = [self.text]
        await self.send(read(self.field, texts, self.known, self.old))

    # Suggestions

    def on_input_changed(self) -> None:
        self.think()

    def on_text_area_changed(self) -> None:
        self.think()

    def think(self) -> None:
        """Ask for suggestions once the person stops typing."""
        if self.vocabulary:
            if self.timer:
                self.timer.stop()
            self.timer = self.set_timer(self.PAUSE, lambda: self.run_worker(self.suggest(), exclusive=True))

    @property
    def current(self) -> str:
        """The value that is being written."""
        area = self.query(TextArea)
        if not area:
            return self.text.strip()
        return area.first().document.get_line(area.first().cursor_location[0]).strip()

    async def suggest(self) -> None:
        widget = self.query_one(OptionList)
        text = self.current
        self.suggestions = []
        if len(text) > 1 and text not in self.known:
            try:
                page = await self.app.ask(
                    self.app.client.get_vocabulary_entries, self.vocabulary, text, exact=False, size=20
                )
                self.suggestions = [entry for entry in page.objects if entry.value]
            except ServerProblem:
                # Writing goes on without them
                pass
        widget.display = bool(self.suggestions)
        widget.set_options(entry_line(entry) for entry in self.suggestions)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        entry = self.suggestions[event.option_index]
        text = objects.one_line(entry.value)
        self.known[text] = value_of(entry)
        self.query_one(OptionList).display = False
        area = self.query(TextArea)
        if area:
            row = area.first().cursor_location[0]
            area.first().replace(text, (row, 0), (row, len(area.first().document.get_line(row))))
            area.first().focus()
        else:
            self.query_one(Input).value = text
            self.query_one(Input).focus()


class ListEditor(Editor):
    """The values of a field from a vocabulary, when the server accepts no others."""

    PAUSE = 0.3
    # A vocabulary can have thousands of values, and nobody reads so many
    MOST = 500

    def __init__(self, field: FormField, values: Values, save: Save):
        hint = " ".join(objects.clean(re.sub(r"<[^>]*>", "", field.hints or "")).split())
        if field.repeatable:
            hint += "\nPress enter to mark or unmark one, and ctrl+s to save."
        super().__init__(name(field), hint.strip())
        self.field = field
        self.metadata = field.selectableMetadata[0]
        self.chosen = list(values.get(self.metadata.metadata, []))
        self.before = [value.value for value in self.chosen]
        self.send = save
        self.scrollable = True
        self.entries: list[VocabularyEntry] = []
        self.shown: list[VocabularyEntry | None] = []
        self.timer: Timer | None = None

    def compose_fields(self) -> ComposeResult:
        yield Input(placeholder="Type to find one", classes="box")
        yield OptionList(classes="box", markup=False)

    def on_mount(self) -> None:
        self.run_worker(self.load(), exclusive=True)

    @property
    def changed(self) -> bool:
        return [value.value for value in self.chosen] != self.before

    async def load(self) -> None:
        self.wait("Loading…")
        client = self.app.client
        vocabulary = self.metadata.controlledVocabulary

        async def ask() -> tuple[bool, list[VocabularyEntry]]:
            if not (await client.get_vocabulary(vocabulary)).scrollable:
                return False, []
            entries: list[VocabularyEntry] = []
            async for entry in client.iterate(await client.get_vocabulary_entries(vocabulary, size=100)):
                entries.append(entry)
                if len(entries) == self.MOST:
                    # The person types to find the others
                    return False, entries
            return True, entries

        try:
            self.scrollable, self.entries = await self.app.ask(ask)
        except ServerProblem as problem:
            self.say(str(problem), "$text-error")
            return
        self.say("")
        self.show()
        places = [place for place, entry in enumerate(self.shown) if entry and entry.value in self.before]
        self.query_one(OptionList).highlighted = places[0] if places else 0

    def show(self) -> None:
        """List what fits what was typed, after an option to leave it empty."""
        text = self.query_one(Input).value.strip().lower()
        found = [
            entry for entry in self.entries if not self.scrollable or text in f"{entry.display} {entry.value}".lower()
        ]
        self.shown = [] if self.field.repeatable or text else [None]
        self.shown += found
        chosen = {value.value for value in self.chosen}
        widget = self.query_one(OptionList)
        highlighted = widget.highlighted
        widget.set_options(
            Option(Content("  (none)"))
            if entry is None
            else Option(Content.assemble(("● " if entry.value in chosen else "  ", "$text-accent"), entry_line(entry)))
            for entry in self.shown
        )
        widget.highlighted = min(highlighted or 0, len(self.shown) - 1) if self.shown else None

    def on_input_changed(self) -> None:
        self.query_one(OptionList).highlighted = None
        if self.scrollable:
            self.show()
            return
        if self.timer:
            self.timer.stop()
        self.timer = self.set_timer(self.PAUSE, lambda: self.run_worker(self.find(), exclusive=True))

    async def find(self) -> None:
        text = self.query_one(Input).value.strip()
        try:
            page = await self.app.ask(
                self.app.client.get_vocabulary_entries, self.metadata.controlledVocabulary, text, exact=False, size=50
            )
        except ServerProblem as problem:
            self.say(str(problem), "$text-error")
            return
        self.entries = page.objects
        self.show()

    def submitted(self) -> None:
        self.query_one(OptionList).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        entry = self.shown[event.option_index]
        if not self.field.repeatable:
            self.chosen = [value_of(entry)] if entry else []
            self.action_save()
        elif entry:
            others = [value for value in self.chosen if value.value != entry.value]
            self.chosen = others if len(others) < len(self.chosen) else [*others, value_of(entry)]
            self.show()

    async def save(self) -> None:
        await self.send({self.metadata.metadata: self.chosen})


def entry_line(entry: VocabularyEntry) -> Content:
    """A value of a vocabulary as people read it, and where it is in a tree."""
    label = objects.one_line(entry.display) or objects.one_line(entry.value)
    parent = objects.one_line((entry.otherInformation or {}).get("parent")).replace("::", " / ")
    return Content.assemble(label, (f"  {parent}" if parent else "", "$foreground 60%"))


def value_of(entry: VocabularyEntry) -> Metadata:
    authority = entry.authority or None
    return Metadata(value=entry.value, authority=authority, confidence=ACCEPTED if authority else None)


def editor(field: FormField, values: Values, save: Save, note: str = "") -> Editor:
    """The way to fill in a field."""
    if note:
        field = field.model_copy(update={"hints": f"{field.hints or ''} {note}".strip()})
    options = field.selectableMetadata
    if (
        len(options) == 1
        and options[0].controlledVocabulary
        and (options[0].closed or field.input.get("type") == "dropdown")
    ):
        return ListEditor(field, values, save)
    return TextEditor(field, values, save)
