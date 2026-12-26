"""What to show of the objects of a server.

All text from a server goes through ``clean`` here, so that nothing in a repository can send commands to the terminal.
"""

import re
import unicodedata
from urllib.parse import parse_qs
from urllib.parse import quote
from urllib.parse import urlsplit

from dspace import DSpaceObject
from dspace import FacetValue
from dspace import Metadata
from dspace import SearchFilter

FACETS = {
    "author": "Authors",
    "subject": "Subjects",
    "dateIssued": "Date issued",
    "has_content_in_original_bundle": "Has files",
    "entityType": "Kind of item",
    "access_status": "Access",
    "itemtype": "Type",
    "discoverable": "In the searches",
    "namedresourcetype": "State",
    "waiting": "Without a change for",
}


def clean(text: str | None) -> str:
    """Take out the control characters."""
    return "".join(char for char in text or "" if char in "\n\t" or unicodedata.category(char) != "Cc")


def one_line(text: str | None) -> str:
    """Clean text for a place where only one line fits."""
    return " ".join(clean(text).split())


def values(obj: DSpaceObject, *fields: str) -> list[str]:
    """The values of the metadata fields that the object has, in order."""
    metadata = obj.metadata or {}
    found = (one_line(value.value) for name in fields for value in metadata.get(name, []))
    return [value for value in found if value]


def first(obj: DSpaceObject, *fields: str) -> str:
    return next(iter(values(obj, *fields)), "")


def title(obj: DSpaceObject) -> str:
    """The name of an object. People and organizations have theirs in other fields."""
    person = ", ".join(name for name in (first(obj, "person.familyName"), first(obj, "person.givenName")) if name)
    return person or first(obj, "organization.legalName", "dc.title") or one_line(obj.name) or "Untitled"


def author_values(item: DSpaceObject) -> list[Metadata]:
    metadata = item.metadata or {}
    # The fields that the web interface shows as authors
    for fields in (("dc.contributor.author", "dc.creator"), ("dc.contributor",)):
        if found := [value for name in fields for value in metadata.get(name, []) if one_line(value.value)]:
            return found
    return []


def authors(item: DSpaceObject) -> list[str]:
    return [one_line(value.value) for value in author_values(item)]


def kind(item: DSpaceObject) -> str:
    """The kind that the repository gives to an item, such as Publication or Person. Many repositories have none."""
    found = one_line(getattr(item, "entityType", None)) or first(item, "dspace.entity.type")
    return "" if found == "none" else found


def kind_name(name: str) -> str:
    return "Organization" if name == "OrgUnit" else readable(name)


def about(item: DSpaceObject) -> str:
    """The few words that tell an item from others with almost the same name."""
    found = first(item, "dc.date.issued")[:10], first(item, "person.jobTitle", "person.affiliation.name", "dc.type")
    return " · ".join(fact for fact in found if fact)


def readable(text: str) -> str:
    """Make words of a name that a program has, such as itemAccessConditions."""
    words = re.sub(r"(?<=[a-z])(?=[A-Z])|[._-]+", " ", one_line(text)).strip()
    return words[:1].upper() + words[1:].lower()


def abstract(obj: DSpaceObject) -> str:
    """The abstract, with its paragraphs."""
    metadata = obj.metadata or {}
    found = metadata.get("dc.description.abstract") or metadata.get("dc.description") or []
    return "\n\n".join(clean(value.value).strip() for value in found if value.value)


def added(item: DSpaceObject) -> str:
    """The day when the item entered the repository."""
    return first(item, "dc.date.accessioned")[:10]


def state(item: DSpaceObject) -> str:
    """What is not usual about where the item is."""
    if getattr(item, "withdrawn", False):
        return "Withdrawn"
    return "" if getattr(item, "discoverable", True) else "Not in the searches"


def file_size(size: int | None) -> str:
    if size is None:
        return ""
    amount = float(size)
    for unit in ("B", "kB", "MB", "GB"):
        if amount < 1000:
            return f"{amount:.0f} {unit}" if unit == "B" or amount >= 100 else f"{amount:.1f} {unit}"
        amount /= 1000
    return f"{amount:.1f} TB"


def web_address(site: str, obj: DSpaceObject) -> str | None:
    """The page of an object in the web interface of its repository."""
    if not site.startswith(("http://", "https://")) or not obj.handle:
        return None
    return f"{one_line(site).rstrip('/')}/handle/{quote(obj.handle, safe='/.:')}"


def facet_name(name: str) -> str:
    """The name of a facet. Repositories can have their own, so the unknown ones are only made readable."""
    return FACETS.get(name) or readable(name)


def facet_label(facet: str, label: str) -> str:
    label = one_line(label)
    if facet in ("has_content_in_original_bundle", "discoverable", "withdrawn"):
        return {"true": "Yes", "false": "No"}.get(label, label)
    if facet == "namedresourcetype":
        return {"Workflow": "In the review", "Workspace": "Not sent"}.get(label, label)
    if facet == "access_status":
        return label.replace(".", " ").capitalize()
    if facet == "entityType":
        return kind_name(label)
    start, separator, end = label.partition(" - ")
    return start if separator and start == end else label


def facet_filter(facet: str, value: FacetValue) -> SearchFilter:
    """The filter that a value of a facet stands for.

    The server says it in the link of the value, which matters for dates (``[2010 TO 2019]``) and for authors with an
    authority.
    """

    link = (value.links or {}).get("search")
    found = parse_qs(urlsplit(link.href).query).get(f"f.{facet}") if link else None
    if found and "," in found[-1]:
        text, operator = found[-1].rsplit(",", 1)
        return SearchFilter(name=facet, value=text, operator=operator)
    return SearchFilter(name=facet, value=value.label)
