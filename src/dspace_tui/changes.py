"""Changing the metadata of many items, with a record of what each one had, to put it back."""

import json
from collections import defaultdict
from collections.abc import Iterable
from collections.abc import Sequence
from dataclasses import asdict
from dataclasses import dataclass
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceItem
from dspace import DSpaceObject
from dspace import Metadata
from dspace import MetadataPatch
from dspace import PatchOperation
from platformdirs import user_data_path

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.manage import values_in

CHANGED_MEANWHILE = "Someone changed it meanwhile, so it stays as it is."


@dataclass(frozen=True)
class Change:
    """Another text for a value of a field, or none to remove the value."""

    field: str
    place: int
    old: Metadata
    new: str | None
    # Who can see it, which the server has as a number. Most values have none
    level: int | None = None


@dataclass
class Edit:
    """The changes in an item, and how its fields were after them."""

    item: str
    title: str
    changes: list[Change]
    after: dict[str, list[str | None]]


def texts_in(item: DSpaceObject, field: str) -> list[str | None]:
    return [value.value for value in values_in(item, field)]


def path_of(field: str, place: int | str) -> str:
    return f"/metadata/{field}/{place}"


def add_again(field: str, value: Metadata, level: int | None) -> MetadataPatch:
    """Add a value with the level of security that it had. Without it, everyone would see the value."""
    patch = MetadataPatch(op=PatchOperation.ADD, path=path_of(field, "-"), value=value)
    if level is None:
        return patch
    # The model of a value has no level, and drops it from one that is checked
    new = {**value.model_dump(mode="json", exclude_none=True), "securityLevel": level}
    return MetadataPatch.model_construct(op=patch.op, path=patch.path, value=new, from_field=None)


def with_text(value: Metadata, text: str | None) -> Metadata:
    """The same value with another text. Its place is not something to send."""
    return value.model_copy(update={"value": text, "place": None})


def plan(item: DSpaceObject, changes: Sequence[Change]) -> tuple[list[MetadataPatch], Edit]:
    """What to tell the server to do, which it does all or nothing."""
    # A value that goes away changes the place of the ones after it, so these are the last, from the end
    ordered = [change for change in changes if change.new is not None]
    ordered += sorted((change for change in changes if change.new is None), key=lambda one: -one.place)
    after = {change.field: texts_in(item, change.field) for change in changes}
    patches = []
    for change in ordered:
        path = path_of(change.field, change.place)
        if change.new is None:
            patches.append(MetadataPatch(op=PatchOperation.REMOVE, path=path))
            del after[change.field][change.place]
        else:
            value = with_text(change.old, change.new)
            patches.append(MetadataPatch(op=PatchOperation.REPLACE, path=path, value=value))
            after[change.field][change.place] = change.new
    return patches, Edit(item.uuid, objects.title(item), ordered, after)


def undo_plan(edit: Edit) -> list[MetadataPatch]:
    """The opposite of an edit."""
    replaces, adds, moves = [], [], []
    many = {field: len(texts) for field, texts in edit.after.items()}
    gone = sorted((change for change in edit.changes if change.new is None), key=lambda one: one.place)
    for change in edit.changes:
        if change.new is not None:
            # The values that went away from before this one
            place = change.place - sum(other.field == change.field and other.place < change.place for other in gone)
            path, value = path_of(change.field, place), with_text(change.old, change.old.value)
            replaces.append(MetadataPatch(op=PatchOperation.REPLACE, path=path, value=value))
    for change in gone:
        # The server only adds at the end, and loses the order when it adds after a move
        adds.append(add_again(change.field, with_text(change.old, change.old.value), change.level))
        end = many[change.field]
        many[change.field] += 1
        if change.place < end:
            path, end_path = path_of(change.field, change.place), path_of(change.field, end)
            moves.append(MetadataPatch(op=PatchOperation.MOVE, path=path, from_field=end_path))
    return [*replaces, *adds, *moves]


class History:
    """A file with a change of many items. Each line is written before the server is told, so nothing is lost."""

    def __init__(self, path: Path, server: str, what: str, when: str):
        self.path = path
        self.server = server
        self.what = what
        self.when = when
        self.edits: dict[str, Edit] = {}
        # What was done besides the metadata, by its number
        self.steps: dict[int, dict[str, Any]] = {}
        self.many = 0

    @staticmethod
    def folder() -> Path:
        return user_data_path("dspace-tui", appauthor=False) / "changes"

    @classmethod
    def start(cls, server: str, what: str) -> "History":
        now = datetime.now().astimezone()
        cls.folder().mkdir(parents=True, exist_ok=True)
        path = cls.folder() / f"{now:%Y-%m-%d-%H%M%S-%f}.jsonl"
        history = cls(path, server, what, now.isoformat(timespec="seconds"))
        history.write({"server": server, "what": what, "when": history.when})
        return history

    def write(self, line: dict[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(line, ensure_ascii=False) + "\n")

    def add(self, edit: Edit) -> None:
        changes = [asdict(change) | {"old": change.old.model_dump(exclude_none=True)} for change in edit.changes]
        self.write({"item": edit.item, "title": edit.title, "changes": changes, "after": edit.after})
        self.edits[edit.item] = edit

    def drop(self, item: str) -> None:
        """The change of an item was not done, or it was undone."""
        self.write({"dropped": item})
        self.edits.pop(item, None)

    def did(self, step: str, title: str, item: str, what: dict[str, Any]) -> int:
        """Something that is not only a change of values. The answer is its number."""
        line = {"step": step, "title": title, "item": item, "with": what}
        self.write(line)
        self.many += 1
        self.steps[self.many] = line
        return self.many

    def undid(self, number: int) -> None:
        self.write({"undone": number})
        self.steps.pop(number, None)

    @property
    def is_empty(self) -> bool:
        return not self.edits and not self.steps

    def forget_if_empty(self) -> None:
        """Nothing was done, so there is nothing to undo."""
        if self.is_empty:
            self.path.unlink(missing_ok=True)

    @classmethod
    def load(cls, path: Path) -> "History | None":
        """What a file has, or None when it is not one of these."""
        try:
            first, *lines = (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line)
            history = cls(path, first["server"], first["what"], first["when"])
            for line in lines:
                if "dropped" in line:
                    history.edits.pop(line["dropped"], None)
                    continue
                if "undone" in line:
                    history.steps.pop(line["undone"], None)
                    continue
                if "step" in line:
                    history.many += 1
                    history.steps[history.many] = line
                    continue
                changes = [
                    Change(
                        one["field"],
                        one["place"],
                        Metadata(**{"value": None, **one["old"]}),
                        one["new"],
                        one.get("level"),
                    )
                    for one in line["changes"]
                ]
                history.edits[line["item"]] = Edit(line["item"], line["title"], changes, line["after"])
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return history

    @classmethod
    def all_of(cls, server: str) -> "list[History]":
        """The ones of a server with something to undo, the last one first."""
        found = (cls.load(path) for path in sorted(cls.folder().glob("*.jsonl"), reverse=True))
        return [history for history in found if history and not history.is_empty and history.server == server]


def by_item(changes: Iterable[tuple[str, Change]]) -> dict[str, list[Change]]:
    """The changes of each item, which go to the server together."""
    found: dict[str, list[Change]] = defaultdict(list)
    for item, change in changes:
        found[item].append(change)
    return found


async def apply(client: AsyncDSpaceClient, history: History, uuid: str, changes: Sequence[Change]) -> DSpaceItem:
    """Change an item, if the values are still the ones that the person saw."""
    item = await client.get_item(uuid)
    for change in changes:
        now = values_in(item, change.field)[change.place : change.place + 1]
        if [same_part(value) for value in now] != [same_part(change.old)]:
            raise ServerProblem(CHANGED_MEANWHILE)
    if any(change.new is None for change in changes):
        levels = await client.levels_of(uuid)
        changes = [replace(change, level=levels.get((change.field, change.place))) for change in changes]
    patches, edit = plan(item, changes)
    history.add(edit)
    try:
        item = await client.update_item_metadata(item, patches)
    except Exception:
        history.drop(uuid)
        raise
    after = {field: texts_in(item, field) for field in edit.after}
    if after != edit.after:
        # The server can have its own ways, and this is what tells later whether someone else changed it
        history.add(replace(edit, after=after))
    return item


async def undo(client: AsyncDSpaceClient, history: History, edit: Edit) -> DSpaceItem:
    """Put back what an item had, if nobody changed these fields after."""
    item = await client.get_item(edit.item)
    if any(texts_in(item, field) != texts for field, texts in edit.after.items()):
        raise ServerProblem(CHANGED_MEANWHILE)
    item = await client.update_item_metadata(item, undo_plan(edit))
    history.drop(edit.item)
    return item


def same_part(value: Metadata) -> tuple[str | None, str | None, str | None]:
    """What makes a value be the same one as before."""
    return value.value, value.language or None, value.authority or None
