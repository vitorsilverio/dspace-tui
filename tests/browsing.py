"""The lists of the simulated server to browse by, with answers in the shape of the ones of a real DSpace 10."""

from collections import Counter

LISTS = [
    ("dateissued", {"browseType": "flatBrowse", "dataType": "date"}),
    ("author", {"browseType": "valueList", "dataType": "text"}),
    ("title", {"browseType": "flatBrowse", "dataType": "title"}),
    ("journal_volume", {"browseType": "valueList", "dataType": "text"}),
    ("srsc", {"browseType": "hierarchicalBrowse", "dataType": None, "facetType": "subject", "vocabulary": "srsc"}),
    ("geo", {"browseType": "somethingNew", "dataType": None}),
]
TERMS = {"": ["LAW", "NATURAL SCIENCES"], "NATURAL SCIENCES": ["Physics"]}


def a_page(name: str, found: list, query: dict) -> tuple[int, dict]:
    number, size = int(query.get("page", ["0"])[0]), int(query["size"][0])
    page = {"number": number, "size": size, "totalPages": -(-len(found) // size), "totalElements": len(found)}
    return 200, {"_embedded": {name: found[number * size : (number + 1) * size]}, "_links": {}, "page": page}


def values_of(item: dict, field: str) -> list[str]:
    return [value["value"] for value in item["metadata"].get(field, [])]


def answer(items: list[dict], path: str, query: dict) -> tuple[int, dict] | None:
    parts = path.removeprefix("/server/api/").split("/")
    starts = query.get("startsWith", [""])[0].lower()
    backwards = query.get("sort", [""])[0].endswith("DESC")
    match parts:
        case ["discover", "browses"]:
            return a_page("browses", [{"id": name, "type": "browse", **what} for name, what in LISTS], query)
        case ["discover", "browses", "author", "entries"]:
            count = Counter(author for item in items for author in values_of(item, "dc.contributor.author"))
            found = sorted((name for name in count if name.lower().startswith(starts)), reverse=backwards)
            return a_page(
                "entries", [{"value": name, "count": count[name], "authority": None} for name in found], query
            )
        case ["discover", "browses", "author", "items"]:
            name = query["filterValue"][0]
            return a_page("items", [one for one in items if name in values_of(one, "dc.contributor.author")], query)
        case ["discover", "browses", "title" | "dateissued" as name, "items"]:
            field = "dc.title" if name == "title" else "dc.date.issued"
            found = sorted(items, key=lambda item: values_of(item, field), reverse=backwards)
            return a_page(
                "items", [one for one in found if (values_of(one, field) or [""])[0].lower().startswith(starts)], query
            )
        case ["submission", "vocabularyEntryDetails", "search", "top"]:
            return a_page("vocabularyEntryDetails", [term(name) for name in TERMS[""]], query)
        case ["submission", "vocabularyEntryDetails", name, "children"]:
            children = TERMS[name.replace("%20", " ")]
            return a_page("vocabularyEntryDetails", [term(child) for child in children], query)
    return None


def term(name: str) -> dict:
    more = {"hasChildren": "true" if name in TERMS else "false"}
    return {"id": name, "display": name, "value": f"Categories::{name}", "otherInformation": more}
