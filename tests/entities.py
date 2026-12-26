"""People and publications that are related, as a real DSpace 10 has them."""

import re
from typing import Any

MAJA, RAFA, UNIT, BOOK = (f"{number}0000000-0000-4000-8000-000000000000" for number in range(1, 5))
TYPES = {"Publication": 2, "Person": 3, "OrgUnit": 5}
RELATIONS = [
    ("isAuthorOfPublication", "isPublicationOfAuthor", 2, 3),
    ("isEditorOfPublication", "isPublicationOfEditor", 2, 3),
    ("isOrgUnitOfPerson", "isPersonOfOrgUnit", 3, 5),
]


def an_entity(uuid: str, kind: str, **metadata: Any) -> dict:
    fields = {"dspace.entity.type": [kind], "dc.date.accessioned": ["2026-01-01T10:00:00Z"]}
    fields |= {name.replace("_", "."): values for name, values in metadata.items()}
    found = {
        name: [value if isinstance(value, dict) else {"value": value} for value in values]
        for name, values in fields.items()
    }
    found = {name: [{**value, "place": place} for place, value in enumerate(values)] for name, values in found.items()}
    item = {"id": uuid, "uuid": uuid, "name": uuid, "handle": f"1/{uuid[0]}", "type": "item", "metadata": found}
    return {**item, "inArchive": True, "discoverable": True, "withdrawn": False, "entityType": kind, "_links": {}}


def virtual(value: str, relationship: int) -> dict:
    return {"value": value, "authority": f"virtual::{relationship}"}


def add_to(server) -> None:
    """Put them in the simulated server, which finds them as the search of DSpace does."""
    server.items = [
        an_entity(
            MAJA,
            "Person",
            person_familyName=["Lind"],
            person_givenName=["Maja"],
            person_jobTitle=["Glaciologist"],
            relation_isOrgUnitOfPerson=[virtual(UNIT, 9)],
        ),
        an_entity(RAFA, "Person", person_familyName=["Costa"], person_givenName=["Rafael"]),
        an_entity(UNIT, "OrgUnit", organization_legalName=["Institute of Ice"]),
        an_entity(
            BOOK,
            "Publication",
            dc_title=["Ice and people"],
            dc_date_issued=["2024-05"],
            dc_contributor_author=["Berg, Ida", virtual("Costa, Rafael", 7), virtual("Lind, Maja", 8)],
            dc_contributor_editor=[
                {"value": "Institute of Ice", "authority": UNIT},
                {"value": "Nobody", "authority": "90000000-0000-4000-8000-000000000000"},
            ],
            relation_isAuthorOfPublication=[virtual(RAFA, 7), virtual(MAJA, 8)],
        ),
    ]
    server.items += [
        an_entity(
            f"{number:08}-0000-4000-9000-000000000000",
            "Publication",
            dc_title=[f"Report {number}"],
            dc_date_issued=[f"20{number}"],
            relation_isAuthorOfPublication=[virtual(MAJA, 100 + number)],
        )
        for number in range(10, 17)
    ]
    core = "/server/api/core"
    none = {"_embedded": {"bundles": []}, "_links": {}, "page": {"number": 0, "size": 100, "totalPages": 0}}
    none["page"]["totalElements"] = 0
    for item in server.items:
        server.replies[f"{core}/items/{item['uuid']}"] = (200, item)
        server.replies[f"{core}/items/{item['uuid']}/bundles"] = (200, none)
    for name, number in TYPES.items():
        server.replies[f"{core}/entitytypes/label/{name}"] = (200, {"id": number, "label": name})
        found = [
            {
                "id": place,
                "leftwardType": leftward,
                "rightwardType": rightward,
                "_links": {
                    "leftType": {"href": f"{server.url}/api/core/entitytypes/{left}"},
                    "rightType": {"href": f"{server.url}/api/core/entitytypes/{right}"},
                },
            }
            for place, (leftward, rightward, left, right) in enumerate(RELATIONS)
            if number in (left, right)
        ]
        page = {"number": 0, "size": 100, "totalPages": 1, "totalElements": len(found)}
        server.replies[f"{core}/entitytypes/{number}/relationshiptypes"] = (
            200,
            {"_embedded": {"relationshiptypes": found}, "_links": {}, "page": page},
        )
    ends = {"leftItem": {"href": f"{server.url}{core[7:]}/items/{BOOK}"}}
    ends["rightItem"] = {"href": f"{server.url}{core[7:]}/items/{RAFA}"}
    server.replies[f"{core}/relationships/7"] = (200, {"id": 7, "_links": ends})


def matches(item: dict, words: str) -> bool | None:
    """Whether an item is found by the words that ask for relations, ids or kinds. None for other words."""
    asked = re.findall(r"(relation\.\w+|search\.\w+):(?:\(([^)]*)\)|\"?([\w-]+)\"?)", words)
    if not asked:
        return None
    found = []
    for name, many, one in asked:
        values = many.split(" OR ") if many else [one]
        if name == "search.resourceid":
            found.append(item["uuid"] in values)
        elif name == "search.entitytype":
            found.append(item["entityType"] in values)
        else:
            found.append(any(value["value"] in values for value in item["metadata"].get(name, [])))
    return any(found) if " OR relation" in words else all(found)
