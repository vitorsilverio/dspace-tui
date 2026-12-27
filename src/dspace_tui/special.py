"""Steps of a submission that only some repositories have: the address of the page and what the publisher allows."""

from collections.abc import Awaitable
from collections.abc import Callable
from typing import Any

from dspace import MetadataPatch
from dspace import PatchOperation

from dspace_tui import objects
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Form
from dspace_tui.rows import Row

OLD = "redirected-urls"
VERSIONS = {
    "submitted": "Submitted version",
    "accepted": "Accepted version",
    "published": "Published version",
}


def page_address(site: str, kind: str, last: str) -> str:
    """Where the page of an item with an address of its own is, in the web interface."""
    place = f"entities/{kind.lower()}" if kind else "items"
    return f"{objects.one_line(site).rstrip('/')}/{place}/{last}" if site else last


def address_patches(path: str, content: dict, new: str, is_archived: bool) -> list[MetadataPatch]:
    """What to tell the server so that the page has another address. The one that people know goes on working."""
    old = content.get("url") or ""
    if new == old:
        return []
    if not new:
        return [MetadataPatch(op=PatchOperation.REMOVE, path=path)]
    patches = [MetadataPatch(op=PatchOperation.REPLACE, path=f"{path}/url", value=new)]
    if old and is_archived:
        patches.append(MetadataPatch(op=PatchOperation.ADD, path=f"{path}/{OLD}", value=old))
    return patches


def address_form(content: dict, page: str, send: Callable[[str], Awaitable[None]]) -> Form:
    async def save(new: dict[str, str]) -> None:
        await send(new["last"])

    box = Box("The last part of the address", content.get("url") or "", hint="Such as jane-doe")
    hint = f"The page of the item is in {page} and this. Without it, the repository uses a long identifier."
    return Form("Address of the page", {"last": box}, save, hint)


def journals_in(content: dict) -> list[dict]:
    """What Open Policy Finder said about the journals. It was Sherpa Romeo before DSpace 10."""
    answer = content.get("opfResponse") or content.get("sherpaResponse") or {}
    return answer.get("journals") or []


def policy_rows(content: dict) -> list[Row]:
    """What the publisher allows, for each version of the article."""
    answer = content.get("opfResponse") or content.get("sherpaResponse") or {}
    if answer.get("error"):
        return [Row("No answer", " ", help=objects.clean(answer.get("message") or "The service didn't answer."))]
    rows = []
    for journal in journals_in(content):
        name = objects.one_line(next(iter(journal.get("titles") or []), "")) or "The journal"
        publisher = objects.one_line((journal.get("publisher") or {}).get("name"))
        rows.append(Row("Journal", name, help="\n\n".join(filter(None, (name, publisher)))))
        for policy in journal.get("policies") or []:
            if policy.get("openAccessProhibited"):
                rows.append(Row("Open access", "The publisher doesn't allow it", help=links_of(policy)))
            rows += [version_row(version, policy) for version in policy.get("permittedVersions") or []]
    text = "Nothing yet. It needs the ISSN of the journal in the form."
    return rows or [Row("From the publisher", text, help=text)]


def version_row(version: dict, policy: dict) -> Row:
    """One version of the article, and when and where it can be open."""
    name = str(version.get("articleVersion") or "")
    name = VERSIONS.get(name.lower()) or objects.readable(name)
    embargo = version.get("embargo") or {}
    amount = embargo.get("amount")
    wait = f"After {amount} {objects.one_line(embargo.get('units'))}" if amount else "At once"
    places = [objects.one_line(place) for place in version.get("locations") or []]
    more = f" and {len(places) - 1} more" if len(places) > 1 else ""
    about = {
        "Where": places,
        "License": version.get("licenses"),
        "Conditions": version.get("conditions"),
        "Before it": version.get("prerequisites"),
    }
    parts = [f"{name}\n{wait}"]
    parts += [f"{title}\n" + "\n".join(objects.one_line(one) for one in some) for title, some in about.items() if some]
    parts.append(links_of(policy))
    return Row(name, " · ".join(filter(None, (wait, f"{places[0]}{more}" if places else ""))), help=joined(parts))


def links_of(policy: dict[str, Any]) -> str:
    links = {**(policy.get("urls") or {})}
    return "\n".join(f"{objects.one_line(text)}: {objects.one_line(address)}" for address, text in links.items())


def joined(parts: list[str]) -> str:
    return "\n\n".join(filter(None, parts))
