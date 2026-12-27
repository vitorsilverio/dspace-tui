"""Making one item of two that are the same: what goes from one to the other, step by step, and the way back."""

import re
import tempfile
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Iterable
from collections.abc import Sequence
from dataclasses import dataclass
from dataclasses import field
from datetime import date
from pathlib import Path
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceBitstream
from dspace import DSpaceObject
from dspace import Metadata
from dspace import MetadataPatch
from dspace import PatchOperation

from dspace_tui import objects
from dspace_tui.changes import History
from dspace_tui.changes import add_again
from dspace_tui.changes import path_of
from dspace_tui.changes import with_text
from dspace_tui.checks import OF_THE_SERVER
from dspace_tui.checks import is_virtual
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import every
from dspace_tui.connection import metadata_fields
from dspace_tui.files import MAIN
from dspace_tui.manage import values_in
from dspace_tui.same import plain_words

# An item can have many of these. Another title, date or way of writing an author would only be one too many
MANY = re.compile(r"dc\.(subject|identifier|relation|coverage|description\.sponsorship)\b")
ADDRESS = "dc.identifier.uri"
# What says in each of the items which one is the other
REPLACES, REPLACED = "dc.relation.replaces", "dc.relation.isreplacedby"


@dataclass
class Whole:
    """An item with its files and its collection."""

    item: DSpaceObject
    files: list[DSpaceBitstream]
    collection: DSpaceObject | None
    # The files that everyone can open
    opened: set[str]
    # The levels of security of the values that have one, by the field and the place
    levels: dict[tuple[str, int], int] = field(default_factory=dict)

    @property
    def uuid(self) -> str:
        return self.item.uuid

    @property
    def title(self) -> str:
        return objects.title(self.item)

    @property
    def address(self) -> str:
        return objects.first(self.item, ADDRESS) or self.item.handle or ""

    @property
    def values(self) -> list[tuple[str, Metadata]]:
        """What people wrote, which is what can go to another item."""
        return [
            (name, value)
            for name, values in (self.item.metadata or {}).items()
            if not OF_THE_SERVER.match(name) and name != ADDRESS
            for value in values
            if value.value and not is_virtual(value)
        ]


async def main_files(client: AsyncDSpaceClient, item: DSpaceObject) -> list[DSpaceBitstream]:
    bundles = await every(client, client.get_item_bundles(item, size=100))
    return [
        file
        for bundle in bundles
        if bundle.name == MAIN
        for file in await every(client, client.get_bundle_bitstreams(bundle, size=100))
    ]


async def read_whole(client: AsyncDSpaceClient, uuid: str) -> Whole:
    item = await client.get_item(uuid)
    files = await main_files(client, item)
    opened = {file.uuid for file in files if await everyone_opens(client, file)}
    return Whole(item, files, await client.get_item_owning_collection(item), opened, await client.levels_of(uuid))


def same_file(one: DSpaceBitstream, other: DSpaceBitstream) -> bool:
    if one.checkSum and other.checkSum:
        return one.checkSum.value == other.checkSum.value
    return one.name == other.name and one.sizeBytes == other.sizeBytes


def only_in(one: Whole, others: Iterable[Whole]) -> tuple[list[tuple[str, Metadata]], list[DSpaceBitstream]]:
    """What an item has and the others don't."""
    others = list(others)
    there = {(name, plain_words(value.value)) for other in others for name, value in other.values}
    values = [(name, value) for name, value in one.values if (name, plain_words(value.value)) not in there]
    files = [file for file in one.files if not any(same_file(file, had) for other in others for had in other.files)]
    return values, files


@dataclass(eq=False)
class Part:
    """Something of the other item that can go to the one that stays."""

    # value, file or collection
    kind: str
    label: str
    text: str
    # What it is: a field with its value, a file or a collection
    what: Any
    # Whether it is good to bring it, for most items
    is_usual: bool = True
    # Why it can't go
    problem: str = ""

    @property
    def uuid(self) -> str:
        return f"{self.kind} {self.label} {self.text}"


async def everyone_opens(client: AsyncDSpaceClient, file: DSpaceBitstream) -> bool:
    """Whether a file is open now, with no date to close."""
    for policy in await every(client, client.get_resource_policies(file, "READ", size=100)):
        starts = policy.startDate is None or policy.startDate <= date.today()
        if starts and policy.endDate is None and (group := await client.get_policy_group(policy)):
            if group.name == "Anonymous":
                return True
    return False


def parts_of(keep: Whole, others: Sequence[Whole]) -> list[Part]:
    """What the other items have and the one that stays doesn't."""
    parts: dict[str, Part] = {}
    has = {name for name, _ in keep.values}
    for other in others:
        values, files = only_in(other, [keep])
        for name, value in values:
            is_usual = name not in has or bool(MANY.match(name))
            level = other.levels.get((name, values_in(other.item, name).index(value)))
            part = Part("value", objects.one_line(name), objects.one_line(value.value), (name, value, level), is_usual)
            parts.setdefault(part.uuid, part)
        for file in other.files:
            size = objects.file_size(file.sizeBytes)
            part = Part("file", "File", " · ".join(filter(None, (objects.one_line(file.name), size))), file)
            is_open = file.uuid in other.opened
            if file not in files:
                # The one that stays has it. Readers would lose it when only the copy that goes away is open
                if not is_open or any(had.uuid in keep.opened for had in keep.files if same_file(file, had)):
                    continue
                part.is_usual, part.problem = False, "The one that stays has it too, but not open to everyone"
            elif not is_open:
                # The other item gives it permissions of its own, which can be more than the ones that it has
                part.is_usual, part.problem = False, "Not open to everyone, so it has to be brought by hand"
            parts.setdefault(part.uuid, part)
        there = other.collection
        if there and keep.collection and there.uuid != keep.collection.uuid:
            part = Part("collection", "Also in the collection", objects.title(there), there)
            parts.setdefault(part.uuid, part)
    return list(parts.values())


@dataclass
class Step:
    """One thing to do, with what is needed to undo it."""

    kind: str
    # What is said when it goes wrong
    title: str
    item: str
    what: dict[str, Any] = field(default_factory=dict)


async def steps_of(
    client: AsyncDSpaceClient, keep: Whole, others: Sequence[Whole], parts: Sequence[Part]
) -> list[Step]:
    """Everything to do. Withdrawing the others is the last, when all that they had is in the one that stays."""
    known = {one.full_name for one in await metadata_fields(client)}
    values = [
        {"field": name, "value": with_text(value, value.value).model_dump(exclude_none=True), "level": level}
        for name, value, level in (part.what for part in parts if part.kind == "value")
    ]
    if REPLACES in known:
        values += [{"field": REPLACES, "value": {"value": other.address}} for other in others if other.address]
    steps = [
        Step("file", part.text, keep.uuid, {"from": part.what.uuid, "name": part.what.name or "file"})
        for part in parts
        if part.kind == "file"
    ]
    if values:
        steps.append(Step("values", keep.title, keep.uuid, {"values": values}))
    steps += [
        Step("collection", part.text, keep.uuid, {"collection": part.what.uuid})
        for part in parts
        if part.kind == "collection"
    ]
    for other in others:
        if REPLACED in known and keep.address:
            note = [{"field": REPLACED, "value": {"value": keep.address}}]
            steps.append(Step("values", other.title, other.uuid, {"values": note}))
        steps.append(Step("withdraw", other.title, other.uuid))
    return steps


async def do_step(client: AsyncDSpaceClient, history: History, step: Step) -> None:
    what = step.what
    match step.kind:
        case "file":
            with tempfile.TemporaryDirectory(prefix="dspace-tui-") as folder:
                file = await client.download_bitstream(what["from"], Path(folder) / "file")
                bundles = await every(client, client.get_item_bundles(step.item, size=100))
                bundle = next((one for one in bundles if one.name == MAIN), None)
                bundle = bundle or await client.create_bundle(step.item, MAIN)
                new = await client.upload_bitstream(bundle, file, name=what["name"])
            # Only now the file has an id to write down
            history.did(step.kind, step.title, step.item, {**what, "file": new.uuid})
            return
        case "values":
            patches = [
                add_again(one["field"], Metadata(**{"value": "", **one["value"]}), one.get("level"))
                for one in what["values"]
            ]
            do = lambda: client.update_item_metadata(step.item, patches)  # noqa: E731
        case "collection":
            do = lambda: client.map_item(step.item, what["collection"])  # noqa: E731
        case _:
            do = lambda: client.withdraw_item(step.item)  # noqa: E731
    await with_history(history, step, do)


async def with_history(history: History, step: Step, do: Callable[[], Awaitable[Any]]) -> None:
    """Write it down first, so that nothing is done without a way back."""
    number = history.did(step.kind, step.title, step.item, step.what)
    try:
        await do()
    except Exception:
        history.undid(number)
        raise


async def undo_step(client: AsyncDSpaceClient, history: History, number: int) -> None:
    """Put one thing back as it was. What someone else undid already is fine."""
    done = history.steps[number]
    item, what = done["item"], done["with"]
    match done["step"]:
        case "file":
            files = await main_files(client, await client.get_item(item))
            if any(file.uuid == what["file"] for file in files):
                await client.delete_bitstream(what["file"])
        case "values":
            now = await client.get_item(item)
            places = []
            for one in what["values"]:
                texts = [value.value for value in values_in(now, one["field"])]
                if one["value"]["value"] in texts:
                    # The last one that says it, because it was added after the others
                    places.append((one["field"], len(texts) - 1 - texts[::-1].index(one["value"]["value"])))
            patches = [
                MetadataPatch(op=PatchOperation.REMOVE, path=path_of(name, place))
                for name, place in sorted(set(places), key=lambda one: -one[1])
            ]
            if patches:
                await client.update_item_metadata(item, patches)
        case "collection":
            mapped = await every(client, client.get_item_mapped_collections(item, size=100))
            if any(one.uuid == what["collection"] for one in mapped):
                await client.unmap_item(item, what["collection"])
        case "withdraw":
            await client.reinstate_item(item)
        case other:
            raise ServerProblem(f"This version of dspace-tui can't undo {other}.")
    history.undid(number)
