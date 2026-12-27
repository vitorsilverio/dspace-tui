"""Versions, relationships, logos and item templates of the simulated server, as a real DSpace 10 has them."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field
from typing import Any

import entities
from depositing import value


@dataclass
class Linking:
    # What the other parts of the server have in a path, and what starts a submission
    find: Callable[[str], dict] = lambda path: {}
    submit: Callable[[], dict] = dict
    # Each version with its number, its item and what is different, the newest first
    versions: list[dict] = field(default_factory=list)
    # The submission of a new version, whose item is item-draft
    draft: dict | None = None
    # Whether the items are of different kinds
    has_kinds: bool = False
    relationships: list[dict] = field(default_factory=list)
    # The ones that were deleted, with which items kept what they had from them
    removed: list[tuple[int, str]] = field(default_factory=list)
    templates: dict[str, dict] = field(default_factory=dict)
    # The name and the content of the logo of each community or collection
    logos: dict[str, tuple[str, bytes]] = field(default_factory=dict)
    refuses_logo: str = ""

    def relate(self, kind: int, left: str, right: str) -> None:
        number = 1 + max((one["id"] for one in self.relationships), default=0)
        places = {
            "leftPlace": sum(one["left"] == left for one in self.relationships),
            "rightPlace": sum(one["right"] == right for one in self.relationships),
        }
        self.relationships.append({"id": number, "kind": kind, "left": left, "right": right, **places})

    def answer(self, method: str, path: str, query: dict[str, list[str]], body: bytes) -> tuple[int, Any] | None:
        path = path.removeprefix("/server/api/")
        for part in (self.answer_version, self.answer_relationship, self.answer_template, self.answer_logo):
            if answer := part(method, path, query, body):
                return answer
        return None

    @staticmethod
    def a_list(name: str, found: list[dict], total: int | None = None) -> tuple[int, dict]:
        page = {"number": 0, "size": 100, "totalPages": 1, "totalElements": len(found) if total is None else total}
        return 200, {"_embedded": {name: found}, "_links": {}, "page": page}

    # Versions

    def a_version(self, one: dict) -> dict:
        found = {name: one.get(name) for name in ("version", "summary")}
        return {"id": one["version"], "created": "2026-02-03T10:00:00Z", "submitterName": "Jane Doe", **found}

    def answer_version(self, method: str, path: str, query: dict, body: bytes) -> tuple[int, Any] | None:
        if found := re.fullmatch(r"core/items/([\w-]+)/version", path):
            this = next((one for one in self.versions if one["item"] == found[1]), None)
            return (200, self.a_version(this)) if this else (204, b"")
        if method == "POST" and path == "versioning/versions":
            source = body.decode().rsplit("/", 1)[1]
            if not self.versions:
                self.versions.append({"version": 1, "item": source, "summary": None})
            self.draft = self.submit()
            new = {"version": len(self.versions) + 1, "item": "item-draft"}
            self.versions.insert(0, new | {"summary": query.get("summary", [None])[0]})
            return 201, self.a_version(self.versions[0])
        if found := re.fullmatch(r"versioning/versions/(\d+)(/\w+)?", path):
            this = next(one for one in self.versions if one["version"] == int(found[1]))
            if found[2] == "/item":
                return (403, {"status": 403}) if this.get("hidden") else (200, self.find(f"core/items/{this['item']}"))
            if found[2] == "/versionhistory":
                return self.history()
            if method == "PATCH":
                this["summary"] = json.loads(body)[0].get("value")
            return 200, self.a_version(this)
        if path == "versioning/versionhistories/1/versions":
            return self.a_list("versions", [self.a_version(one) for one in self.versions])
        if path == "versioning/versionhistories/1/draftVersion":
            return (200, self.draft) if self.draft else (204, b"")
        return None

    def history(self) -> tuple[int, dict]:
        return 200, {"id": 1, "draftVersion": self.draft is not None}

    # Relationships

    def a_relationship(self, one: dict) -> dict:
        links = {"leftItem": one["left"], "rightItem": one["right"]}
        return {name: one[name] for name in ("id", "leftPlace", "rightPlace")} | {
            "_links": {name: {"href": f"http://localhost/server/api/core/items/{uuid}"} for name, uuid in links.items()}
        }

    def answer_relationship(self, method: str, path: str, query: dict, body: bytes) -> tuple[int, Any] | None:
        if path == "core/relationshiptypes/search/byEntityType":
            number = entities.TYPES[query["type"][0]]
            found = self.find(f"core/entitytypes/{number}/relationshiptypes")["_embedded"]["relationshiptypes"]
            return self.a_list("relationshiptypes", found)
        if path == "core/entitytypes" and self.has_kinds:
            return self.a_list(
                "entitytypes", [{"id": number, "label": name} for name, number in entities.TYPES.items()]
            )
        if path == "core/relationships/search/byLabel":
            uuid, label = query["dso"][0], query["label"][0]
            found = []
            for one in self.relationships:
                leftward, rightward, *_ = entities.RELATIONS[one["kind"]]
                if (one["left"], leftward) == (uuid, label) or (one["right"], rightward) == (uuid, label):
                    found.append(self.a_relationship(one))
            return self.a_list("relationships", found[: int(query["size"][0])], len(found))
        if path == "core/relationships/search/byItemsAndType":
            ends = {query["focusItem"][0], *query["relatedItem"]}
            kind = int(query["typeId"][0])
            found = [one for one in self.relationships if {one["left"], one["right"]} == ends and one["kind"] == kind]
            return self.a_list("relationships", [self.a_relationship(one) for one in found])
        if method == "POST" and path == "core/relationships":
            left, right = (line.rsplit("/", 1)[1] for line in body.decode().split())
            self.relate(int(query["relationshipType"][0]), left, right)
            return 201, self.a_relationship(self.relationships[-1])
        if (found := re.fullmatch(r"core/relationships/(\d+)", path)) and self.relationships:
            this = next(one for one in self.relationships if one["id"] == int(found[1]))
            if method == "DELETE":
                self.relationships.remove(this)
                self.removed.append((this["id"], query["copyVirtualMetadata"][0]))
                return 204, b""
            if method == "PUT":
                place = json.loads(body)["leftPlace"]
                same = sorted((one for one in self.relationships if one is not this), key=lambda one: one["leftPlace"])
                same.insert(place, this)
                for number, one in enumerate(same):
                    one["leftPlace"] = number
            return 200, self.a_relationship(this)
        return None

    # Templates

    def answer_template(self, method: str, path: str, query: dict, body: bytes) -> tuple[int, Any] | None:
        if found := re.fullmatch(r"core/collections/([\w-]+)/itemtemplate", path):
            if method == "POST":
                uuid = f"template-of-{found[1]}"
                self.templates[found[1]] = {"id": uuid, "uuid": uuid, "type": "itemtemplate", "metadata": {}}
            return (200, self.templates[found[1]]) if found[1] in self.templates else (404, {"status": 404})
        if found := re.fullmatch(r"core/itemtemplates/template-of-([\w-]+)", path):
            if method == "DELETE":
                del self.templates[found[1]]
                return 204, b""
            template = self.templates[found[1]]
            for change in json.loads(body) if method == "PATCH" else []:
                name, _, place = change["path"].removeprefix("/metadata/").partition("/")
                if change["op"] == "add":
                    template["metadata"].setdefault(name, []).append(value("") | change["value"])
                else:
                    del template["metadata"][name][int(place)]
            return 200, template
        return None

    # Logos

    def answer_logo(self, method: str, path: str, query: dict, body: bytes) -> tuple[int, Any] | None:
        if found := re.fullmatch(r"core/((?:communities|collections)/[\w-]+)/logo", path):
            if method == "POST":
                name = re.search(rb'filename="([^"]+)"', body)[1].decode()
                if found[1] in self.logos or name == self.refuses_logo:
                    return 422, {"status": 422, "message": "Not this one"}
                self.logos[found[1]] = name, body.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n--", 1)[0]
            if found[1] not in self.logos:
                return 204, b""
            name, content = self.logos[found[1]]
            uuid = "logo-of-" + found[1].replace("/", "-of-")
            return 200, {"id": uuid, "uuid": uuid, "name": name, "type": "bitstream", "sizeBytes": len(content)}
        if found := re.fullmatch(r"core/bitstreams/logo-of-(\w+)-of-([\w-]+)(/content)?", path):
            owner = f"{found[1]}/{found[2]}"
            if method == "DELETE":
                del self.logos[owner]
                return 204, b""
            return 200, self.logos[owner][1]
        return None
