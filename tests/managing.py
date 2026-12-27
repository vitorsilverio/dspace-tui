"""What administrators change in the simulated server, with answers in the shape of the ones of a real DSpace 10."""

import json
import re
from dataclasses import dataclass
from dataclasses import field
from typing import Any

from depositing import value


@dataclass
class Managing:
    """The objects are the same ones that the other answers have, so a change shows everywhere."""

    # By their address after /api/, such as core/items/item-25
    objects: dict[str, dict] = field(default_factory=dict)
    # What is in each one, as the address of a list with its objects
    lists: dict[str, list[dict]] = field(default_factory=dict)
    # The features that the server allows, for any object
    may: set[str] = field(default_factory=set)
    policies: dict[int, dict] = field(default_factory=dict)
    collection_of: dict[str, str] = field(default_factory=dict)
    primary: dict[str, str] = field(default_factory=dict)
    # What came, as method, path and body
    changes: list[tuple[str, str, Any]] = field(default_factory=list)
    schemas: dict[str, list[tuple[str, str | None]]] = field(
        default_factory=lambda: {
            "dc": [("title", None), ("subject", None), ("subject", "mesh"), ("contributor", "author")],
            "local": [("subject", None)],
        }
    )
    kinds: list[str] = field(default_factory=lambda: ["none"])

    def allow(self, resource: str, group: str = "", person: str = "", **properties: Any) -> dict:
        """Add a policy."""
        number = len(self.policies) + 1
        policy = {"id": number, "type": "resourcepolicy", "action": "READ", "policyType": "TYPE_INHERITED"}
        policy |= {"name": None, "description": None, "startDate": None, "endDate": None, **properties}
        self.policies[number] = policy | {"_resource": resource, "_group": group, "_person": person}
        return self.policies[number]

    def put(self, path: str, obj: dict, inside: str | None = None) -> dict:
        self.objects[path] = obj
        if inside:
            self.lists.setdefault(inside, []).append(obj)
        return obj

    def answer(self, method: str, path: str, query: dict[str, list[str]], body: bytes) -> tuple[int, Any] | None:
        """The answer to a request, or None when it is about something else."""
        path = path.removeprefix("/server/api/")
        if method != "GET":
            sent = json.loads(body) if body[:1] in (b"[", b"{") else body.decode(errors="replace")
            answer = self.change(method, path, query, sent)
            if answer:
                self.changes.append((method, path, sent))
            return answer
        if path == "authz/authorizations/search/objects":
            names = [name for name in query["feature"] if name in self.may]
            return self.a_list(
                "authorizations", [{"id": f"jane_{name}_core.item_{query['uuid'][0]}"} for name in names]
            )
        if path == "authz/resourcepolicies/search/resource":
            found = [policy for policy in self.policies.values() if policy["_resource"] == query["uuid"][0]]
            return self.a_list("resourcepolicies", [self.public(policy) for policy in found])
        if found := re.fullmatch(r"authz/resourcepolicies/(\d+)/(group|eperson)", path):
            name = self.policies[int(found[1])]["_group" if found[2] == "group" else "_person"]
            return (200, self.somebody(found[2], name)) if name else (204, b"")
        if found := re.fullmatch(r"eperson/(group|eperson)s/search/byMetadata", path):
            names = ["Anonymous", "Administrator"] if found[1] == "group" else ["Jane Doe", "Rita Reader"]
            words = query.get("query", [""])[0].lower()
            return self.a_list(
                f"{found[1]}s", [self.somebody(found[1], name) for name in names if words in name.lower()]
            )
        if path == "core/metadatafields":
            return self.a_list(
                "metadatafields",
                [self.a_field(schema, *names) for schema, fields in self.schemas.items() for names in fields],
            )
        if path == "core/entitytypes":
            return self.a_list(
                "entitytypes", [{"id": n, "label": kind, "type": "entitytype"} for n, kind in enumerate(self.kinds)]
            )
        if path.endswith("/primaryBitstream"):
            uuid = self.primary.get(path.split("/")[2])
            return (200, self.objects[f"core/bitstreams/{uuid}"]) if uuid else (204, b"")
        if path.endswith("/owningCollection") and path.split("/")[2] in self.collection_of:
            return 200, self.objects[f"core/collections/{self.collection_of[path.split('/')[2]]}"]
        if path in self.lists:
            name = (
                "communities"
                if path == TOP
                else "collections"
                if "Authorized" in path
                else "mappedCollections"
                if "mappedCollections" in path
                else path.rsplit("/", 1)[1]
            )
            return self.a_list(name, self.lists[path])
        return (200, self.objects[path]) if path in self.objects else None

    @staticmethod
    def a_field(schema: str, element: str, qualifier: str | None) -> dict:
        whose = {"prefix": schema, "namespace": schema, "type": "metadataschema"}
        return {"element": element, "qualifier": qualifier, "type": "metadatafield", "_embedded": {"schema": whose}}

    @staticmethod
    def a_list(name: str, found: list[dict]) -> tuple[int, dict]:
        page = {"number": 0, "size": 100, "totalPages": 1, "totalElements": len(found)}
        return 200, {"_embedded": {name: found}, "_links": {}, "page": page}

    @staticmethod
    def public(policy: dict) -> dict:
        return {name: found for name, found in policy.items() if not name.startswith("_")}

    @staticmethod
    def somebody(kind: str, name: str) -> dict:
        uuid = name.lower().replace(" ", "-")
        found = {"id": uuid, "uuid": uuid, "name": name, "type": kind, "metadata": {}, "handle": None}
        more = {"email": "rita@example.org", "canLogIn": True, "requireCertificate": False}
        return found | (more if kind == "eperson" else {"permanent": True})

    def change(self, method: str, path: str, query: dict[str, list[str]], sent: Any) -> tuple[int, Any] | None:
        kind, _, rest = path.removeprefix("core/").partition("/")
        if path.startswith("authz/resourcepolicies"):
            return self.change_policy(method, path, query, sent)
        if method == "PUT" and path.endswith("/content"):
            old = self.objects.pop(f"core/bitstreams/{rest.split('/')[0]}")
            name = re.search(r'filename="([^"]+)"', sent)[1] if query["replaceName"] == ["true"] else old["name"]
            obj = self.new("bitstream", {"dc.title": [name]}) | {"sizeBytes": 10}
            for found in self.lists.values():
                if old in found:
                    found[found.index(old)] = obj
            return 200, self.put(f"core/bitstreams/{obj['uuid']}", obj)
        if method == "PATCH" and path in self.objects:
            for change in sent:
                self.patch(path, change)
            return 200, self.objects[path]
        if method == "DELETE" and path in self.objects:
            gone = self.objects.pop(path)
            for found in self.lists.values():
                if gone in found:
                    found.remove(gone)
            return 204, b""
        if method == "POST" and path in ("core/communities", "core/collections"):
            parent = query.get("parent", [""])[0]
            name = {"communities": "community", "collections": "collection"}[kind]
            inside = f"core/communities/{parent}/{'sub' * (kind == 'communities')}{kind}" if parent else TOP
            obj = self.new(name, {field: [one["value"] for one in found] for field, found in sent["metadata"].items()})
            for what in ("subcommunities", "collections"):
                self.lists[f"{path}/{obj['uuid']}/{what}"] = []
            return 201, self.put(f"{path}/{obj['uuid']}", obj | {"archivedItemsCount": -1}, inside)
        if method == "POST" and path.endswith("/bundles"):
            obj = self.new("bundle", {"dc.title": [sent["name"]]})
            self.lists[f"core/bundles/{obj['uuid']}/bitstreams"] = []
            return 201, self.put(f"core/bundles/{obj['uuid']}", obj, path)
        if method == "POST" and path.endswith("/bitstreams"):
            name = re.search(r'filename="([^"]+)"', sent)[1]
            obj = self.new("bitstream", {"dc.title": [name]}) | {"sizeBytes": 10}
            return 201, self.put(f"core/bitstreams/{obj['uuid']}", obj, path)
        if "/mappedCollections" in path:
            address, _, uuid = path.partition("/mappedCollections")
            uuid = uuid.strip("/") or sent.rsplit("/", 1)[1]
            mapped = self.lists.setdefault(f"{address}/mappedCollections", [])
            mapped[:] = [one for one in mapped if one["uuid"] != uuid]
            if method == "POST":
                mapped.append(self.objects[f"core/collections/{uuid}"])
            return 204, b""
        if path.endswith("/primaryBitstream"):
            self.primary.pop(rest.split("/")[0], None)
            if method != "DELETE":
                self.primary[rest.split("/")[0]] = sent.rsplit("/", 1)[1]
            return 204, b""
        if method == "PUT" and path.endswith("/owningCollection"):
            self.collection_of[rest.split("/")[0]] = sent.rsplit("/", 1)[1]
            return 200, b""
        return None

    def new(self, kind: str, metadata: dict[str, list[str]]) -> dict:
        uuid = f"{kind}-new-{len(self.objects)}"
        found = {name: [value(text, place) for place, text in enumerate(texts)] for name, texts in metadata.items()}
        return {"id": uuid, "uuid": uuid, "name": metadata["dc.title"][0], "handle": "123/9", "type": kind} | {
            "metadata": found
        }

    def patch(self, path: str, change: dict) -> None:
        obj = self.objects[path]
        name, _, rest = change["path"].strip("/").partition("/")
        if name == "_links":
            files = self.lists[f"{path}/bitstreams"]
            files.insert(int(rest.split("/")[1]), files.pop(int(change["from"].split("/")[3])))
            return
        if name != "metadata":
            obj[name] = change["value"]
            return
        metadata, _, place = rest.partition("/")
        found = obj["metadata"].setdefault(metadata, [])
        new = change.get("value") and value("") | change["value"]
        if change["op"] == "add":
            found.append(new)
        elif change["op"] == "remove":
            del found[int(place)]
        elif change["op"] == "move":
            found.insert(int(place), found.pop(int(change["from"].rsplit("/", 1)[1])))
        else:
            found[int(place)] = new
        if not found:
            del obj["metadata"][metadata]
        if metadata == "dc.title":
            obj["name"] = found[0]["value"]

    def change_policy(self, method: str, path: str, query: dict[str, list[str]], sent: Any) -> tuple[int, Any]:
        if method == "POST":
            who = {
                name: query.get(old, [""])[0].replace("-", " ").title()
                for name, old in (("group", "group"), ("person", "eperson"))
            }
            sent = {name: found for name, found in sent.items() if name not in ("id", "type")}
            return 201, self.public(self.allow(query["resource"][0], **who, **sent))
        policy = self.policies[int(path.rsplit("/", 1)[1])]
        if method == "DELETE":
            del self.policies[policy["id"]]
            return 204, b""
        for change in sent:
            policy[change["path"].strip("/")] = change.get("value")
        return 200, self.public(policy)


TOP = "core/communities/search/top"
