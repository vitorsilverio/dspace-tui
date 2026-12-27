"""Who sees each value of the metadata. DSpace calls it a level of security, and has it since DSpace 10."""

from collections.abc import Callable
from typing import Any

from dspace import AsyncDSpaceClient
from dspace import DSpaceApiError
from dspace import DSpaceObject
from dspace import Metadata
from dspace import MetadataPatch
from dspace.dspace_objects import MetadataSecurity
from textual.app import App

from dspace_tui import objects
from dspace_tui.dialogs import Choice

LEVELS = {
    0: "Everyone",
    1: "Administrators, the owner and the group Trusted",
    2: "Administrators and the owner of the item",
}


def who_sees(level: int | None) -> str:
    return "" if level is None else LEVELS.get(level, f"Level {level} of the repository")


async def restrictions(client: AsyncDSpaceClient, item: DSpaceObject) -> MetadataSecurity | None:
    """What the settings of the server let choose for a kind of item. None when there is nothing to choose."""
    if item.type != "item" or not getattr(client, "knows_all", False):
        return None
    try:
        found = await client.get_metadata_security(objects.kind(item) or "none")
    except DSpaceApiError:
        return None
    return found if found.metadataSecurityDefault or found.metadataCustomSecurity else None


def levels_for(settings: MetadataSecurity | None, field: str) -> list[int]:
    """The levels to choose from. With only the one that everyone sees, there is no choice."""
    if settings is None:
        return []
    found = sorted(settings.metadataCustomSecurity.get(field, settings.metadataSecurityDefault))
    return [] if found == [0] else found


def with_level(patch: MetadataPatch, *levels: int | None) -> MetadataPatch:
    """The same change, which also says who sees the value, or each one of several."""
    if all(level is None for level in levels):
        return patch

    def add(value: Metadata, level: int | None) -> dict[str, Any]:
        found = value.model_dump(mode="json", exclude_none=True, exclude={"place"})
        return found if level is None else {**found, "securityLevel": level}

    values = [patch.value] if isinstance(patch.value, Metadata) else patch.value
    new = [add(value, level) for value, level in zip(values, levels, strict=True)]
    # The model of a value has no level, and drops it from one that is checked
    is_one = isinstance(patch.value, Metadata)
    return MetadataPatch.model_construct(op=patch.op, path=patch.path, value=new[0] if is_one else new, from_field=None)


async def levels_seen(client: AsyncDSpaceClient, item: DSpaceObject) -> dict[str, list[int | None]]:
    """The level of each value that the person sees, by the field. Most values have none."""
    found = (await client._request("GET", f"api/core/items/{item.uuid}")).json().get("metadata") or {}
    return {field: [value.get("securityLevel") for value in values] for field, values in found.items()}


def keep_or_restrict(
    patch: MetadataPatch, levels: list[int], before: list[str | None], seen: list[int | None]
) -> MetadataPatch:
    """The same change of a whole field, where each value keeps who sees it, and the fewest people see a new one.

    Who writes a value may not see it after. Then nobody says its level, and it gets the highest.
    """
    if not levels or not isinstance(patch.value, list):
        return patch
    known = seen if len(seen) >= len(before) else [levels[-1]] * len(before)
    found = []
    for place, value in enumerate(patch.value):
        # The same text, or another text in the same place
        old = before.index(value.value) if value.value in before else place
        found.append(known[old] if old < len(before) else levels[-1])
    return with_level(patch, *found)


def choose(app: App, field: str, levels: list[int], now: int | None, chosen: Callable[[int], Any]) -> None:
    """Ask who sees a value."""

    def answer(level: str | None) -> None:
        if level is not None and int(level) != now:
            chosen(int(level))

    choices = {str(level): who_sees(level) for level in levels}
    app.push_screen(Choice(f"Who sees {objects.one_line(field)}", choices, None if now is None else str(now)), answer)
