"""The people, the groups and the registries of the simulated server, with answers in the shape of a real DSpace 10."""

import json
import re
from dataclasses import dataclass
from dataclasses import field
from typing import Any
from urllib.parse import urlsplit

from depositing import value

COLLECTION = "11111111-2222-3333-4444-555555555555"


@dataclass
class Administering:
    """Nothing here answers before ``start``, because the other tests have simpler answers for the same addresses."""

    is_on: bool = False
    # By their address after /api/
    objects: dict[str, dict] = field(default_factory=dict)
    # Who is in each group: the ids of people and of groups
    members: dict[str, list[str]] = field(default_factory=dict)
    # The group of each role of a collection or community, by its address
    roles: dict[str, str] = field(default_factory=dict)
    # What the groups with a role are for
    places: dict[str, dict] = field(default_factory=dict)
    emails: list[str] = field(default_factory=list)
    changes: list[tuple[str, str, Any]] = field(default_factory=list)

    def start(self, collection: dict, community: dict) -> None:
        self.is_on = True
        for name, email in (("Rita Reader", "rita@example.org"), ("Sam Student", "sam@example.org")):
            first, last = name.split()
            self.person(first, last, email)
        everyone = self.group("Anonymous", permanent=True)
        self.group("Administrator", permanent=True)
        librarians = self.group("Librarians", "They keep the collections")
        self.group("Students")
        role = self.group(f"COLLECTION_{COLLECTION}_WORKFLOW_ROLE_reviewer")
        self.members[librarians["uuid"]] = ["rita-reader", "students"]
        self.members[role["uuid"]] = ["rita-reader"]
        address = f"core/collections/{collection['uuid']}"
        self.roles[f"{address}/itemReadGroup"] = everyone["uuid"]
        self.roles[f"{address}/workflowGroups/reviewer"] = role["uuid"]
        self.places |= {role["uuid"]: collection, address: collection}
        self.places[f"core/communities/{community['uuid']}"] = community
        for number, (prefix, address) in enumerate({"dc": "http://dublincore.org/", "local": "http://local/"}.items()):
            self.put(f"core/metadataschemas/{number}", "metadataschema", prefix=prefix, namespace=address)
        for number, (schema, element, qualifier, note) in enumerate(
            [(0, "title", None, "The name"), (0, "date", "issued", None), (1, "subject", None, None)]
        ):
            self.put(
                f"core/metadatafields/{number}",
                "metadatafield",
                element=element,
                qualifier=qualifier,
                scopeNote=note,
                _schema=schema,
            )
        self.put("core/bitstreamformats/0", "bitstreamformat", **self.a_format("Adobe PDF", "application/pdf", ["pdf"]))
        self.put("core/bitstreamformats/1", "bitstreamformat", **self.a_format("PNG", "image/png", ["png"]))

    @staticmethod
    def a_format(name: str, mimetype: str, extensions: list[str]) -> dict:
        properties = {"shortDescription": name, "description": None, "mimetype": mimetype, "extensions": extensions}
        return properties | {"supportLevel": "KNOWN", "internal": False}

    def put(self, path: str, kind: str, **properties: Any) -> dict:
        number = int(path.rsplit("/", 1)[1])
        self.objects[path] = {"id": number, "type": kind, **properties}
        return self.objects[path]

    def person(self, first: str, last: str, email: str, **properties: Any) -> dict:
        uuid = f"{first}-{last}".lower()
        metadata = {"eperson.firstname": [value(first)], "eperson.lastname": [value(last)]}
        self.objects[f"eperson/epersons/{uuid}"] = {
            "id": uuid,
            "uuid": uuid,
            "name": f"{first} {last}",
            "handle": None,
            "metadata": metadata,
            "type": "eperson",
            "email": email,
            "netid": None,
            "lastActive": None,
            "canLogIn": True,
            "requireCertificate": False,
            **properties,
        }
        return self.objects[f"eperson/epersons/{uuid}"]

    def group(self, name: str, description: str = "", permanent: bool = False) -> dict:
        uuid = name.lower().replace(" ", "-")
        self.objects[f"eperson/groups/{uuid}"] = {
            "id": uuid,
            "uuid": uuid,
            "name": name,
            "handle": None,
            "metadata": {"dc.description": [value(description)]} if description else {},
            "type": "group",
            "permanent": permanent,
        }
        self.members[uuid] = []
        return self.objects[f"eperson/groups/{uuid}"]

    def inside(self, group: str, kind: str) -> list[dict]:
        found = (self.objects.get(f"eperson/{kind}/{uuid}") for uuid in self.members[group])
        return [one for one in found if one]

    def answer(self, method: str, path: str, query: dict[str, list[str]], body: bytes) -> tuple[int, Any] | None:
        """The answer to a request, or None when it is about something else."""
        path = path.removeprefix("/server/api/")
        if not self.is_on:
            return None
        if method != "GET":
            sent = json.loads(body) if body[:1] in (b"[", b"{") else body.decode(errors="replace")
            answer = self.change(method, path, query, sent)
            if answer:
                self.changes.append((method, path, sent))
            return answer
        if found := re.fullmatch(r"eperson/(epersons|groups)/search/(byMetadata|isNotMemberOf)", path):
            words = query.get("query", [""])[0].lower()
            kind = found[1]
            out = self.members[query["group"][0]] if found[2] == "isNotMemberOf" else []
            shown = [
                one
                for address, one in self.objects.items()
                if address.startswith(f"eperson/{kind}/")
                # As the real one, which looks in each part of a name
                and any(
                    words in part
                    for part in (
                        *one["name"].lower().split(),
                        one["name"].lower() * (kind == "groups"),
                        one.get("email", ""),
                    )
                )
                and one["uuid"] not in out
            ]
            return self.a_list(kind, shown, query)
        if path == "eperson/epersons/search/byEmail":
            people = [one for address, one in self.objects.items() if address.startswith("eperson/epersons/")]
            found = [one for one in people if one["email"] == query["email"][0]]
            return (200, found[0]) if found else (204, b"")
        if found := re.fullmatch(r"eperson/groups/([^/]+)/(epersons|subgroups|object)", path):
            if found[2] == "object":
                return (200, self.places[found[1]]) if found[1] in self.places else (204, b"")
            return self.a_list(found[2], self.inside(found[1], found[2].replace("sub", "")), query)
        if (found := re.fullmatch(r"eperson/epersons/([^/]+)/groups", path)) and found[1] != "jane":
            groups = [self.objects[f"eperson/groups/{group}"] for group, who in self.members.items() if found[1] in who]
            return self.a_list("groups", groups, query)
        if path == "core/metadatafields":
            schemas = {one["id"]: one for one in self.all("metadataschemas")}
            fields = [one | {"_embedded": {"schema": schemas[one["_schema"]]}} for one in self.all("metadatafields")]
            return self.a_list("metadatafields", fields, query)
        if path in ("core/metadataschemas", "core/bitstreamformats"):
            return self.a_list(path.split("/")[1], self.all(path.split("/")[1]), query)
        if re.search(r"/(adminGroup|submittersGroup|\w+ReadGroup|workflowGroups/\w+)$", path):
            uuid = self.roles.get(path)
            return (200, self.objects[f"eperson/groups/{uuid}"]) if uuid else (204, b"")
        return (200, self.objects[path]) if path in self.objects else None

    def all(self, kind: str) -> list[dict]:
        return [one for address, one in self.objects.items() if address.startswith(f"core/{kind}/")]

    @staticmethod
    def a_list(name: str, found: list[dict], query: dict[str, list[str]]) -> tuple[int, dict]:
        number, size = (int(query.get(what, [default])[0]) for what, default in (("page", 0), ("size", 20)))
        page = {"number": number, "size": size, "totalPages": -(-len(found) // size), "totalElements": len(found)}
        return 200, {"_embedded": {name: found[number * size : (number + 1) * size]}, "_links": {}, "page": page}

    def change(self, method: str, path: str, query: dict[str, list[str]], sent: Any) -> tuple[int, Any] | None:
        if path == "eperson/registrations":
            self.emails.append(f"{query['accountRequestType'][0]} {sent['email']}")
            return 201, b""
        if path == "eperson/epersons":
            names = [sent["metadata"][f"eperson.{name}"][0]["value"] for name in ("firstname", "lastname")]
            more = {name: sent[name] for name in ("canLogIn", "requireCertificate")}
            return 201, self.person(*names, sent["email"], **more)
        if path == "eperson/groups":
            about = sent["metadata"].get("dc.description", [{"value": ""}])[0]["value"]
            return 201, self.group(sent["name"], about)
        if found := re.fullmatch(r"eperson/groups/([^/]+)/(?:epersons|subgroups)(?:/(.+))?", path):
            if method == "DELETE":
                self.members[found[1]].remove(found[2])
            else:
                self.members[found[1]] += [urlsplit(line).path.rsplit("/", 1)[1] for line in sent.split()]
            return 204, b""
        if re.search(r"/(adminGroup|submittersGroup|\w+ReadGroup|workflowGroups/\w+)$", path):
            if method == "DELETE":
                gone = self.roles.pop(path)
                del self.objects[f"eperson/groups/{gone}"]
                return 204, b""
            place, _, role = path.partition("Groups/")
            place = "/".join(path.split("/")[:3])
            group = self.group(f"COLLECTION_{COLLECTION}_{'WORKFLOW_ROLE_' + role if role else 'ADMIN'}")
            self.roles[path] = group["uuid"]
            self.places[group["uuid"]] = self.places[place]
            return 201, group
        if method == "POST" and (found := re.fullmatch(r"core/(metadataschema|metadatafield|bitstreamformat)s", path)):
            address = f"{path}/{len(self.all(f'{found[1]}s')) + 10}"
            more = {"_schema": int(query["schemaId"][0])} if "schemaId" in query else {}
            return 201, self.put(address, found[1], **{**sent, "id": None} | more) | {"id": int(address.split("/")[2])}
        if path not in self.objects:
            return None
        if method == "DELETE":
            del self.objects[path]
            return 204, b""
        if method == "PUT":
            self.objects[path] |= sent
            return 200, self.objects[path]
        for change in sent:
            self.patch(self.objects[path], change)
        return 200, self.objects[path]

    @staticmethod
    def patch(obj: dict, change: dict) -> None:
        name, _, metadata = change["path"].strip("/").partition("/")
        if name != "metadata":
            obj[{"canLogin": "canLogIn", "certificate": "requireCertificate"}.get(name, name)] = change["value"]
        elif change["op"] == "remove":
            del obj["metadata"][metadata]
        else:
            obj["metadata"][metadata] = [value("") | one for one in change["value"]]
        if obj["type"] == "eperson":
            obj["name"] = " ".join(obj["metadata"][f"eperson.{one}"][0]["value"] for one in ("firstname", "lastname"))
