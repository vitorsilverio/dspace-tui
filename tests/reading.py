"""What the simulated server has for its readers, with answers in the shape of a real DSpace 10."""

import json
import re
from dataclasses import dataclass
from dataclasses import field
from typing import Any

from depositing import value
from managing import Managing

OWN = {"canRequestACopy", "canSendFeedback", "canChangePassword"}


@dataclass
class Reading:
    """Nothing here answers before ``start``."""

    person: dict | None = None
    # The features of OWN that the server allows
    may: set[str] = field(default_factory=lambda: set(OWN))
    # The files that nobody can open
    closed: set[str] = field(default_factory=set)
    subscriptions: dict[int, dict] = field(default_factory=dict)
    # The communities and collections, by their id
    places: dict[str, dict] = field(default_factory=dict)
    password: str = "secret"
    settings: dict[str, list[str]] = field(default_factory=dict)
    challenge: dict = field(default_factory=dict)
    # What came, as method, path and body
    changes: list[tuple[str, str, Any]] = field(default_factory=list)

    def start(self, person: dict, places: list[dict]) -> None:
        self.person = person
        self.places = {one["uuid"]: one for one in places}
        person["metadata"] = {"eperson.firstname": [value("Jane")], "eperson.lastname": [value("Doe")]}

    def subscribe(self, place: str, *times: str) -> dict:
        number = max(self.subscriptions, default=0) + 1
        times = [{"id": n, "name": "frequency", "value": one} for n, one in enumerate(times)]
        one = {"id": number, "type": "subscription", "subscriptionType": "content", "subscriptionParameterList": times}
        self.subscriptions[number] = one | {"_resource": place}
        return one

    def answer(self, method: str, path: str, query: dict[str, list[str]], body: bytes) -> tuple[int, Any] | None:
        """The answer to a request, or None when it is about something else."""
        path = path.removeprefix("/server/api/")
        if self.person is None:
            return None
        if method != "GET":
            sent = json.loads(body) if body[:1] in (b"[", b"{") else None
            answer = self.change(method, path, query, sent)
            if answer and answer[0] < 300:
                self.changes.append((method, path, sent))
            return answer
        if path == "authz/authorizations/search/objects" and set(query["feature"]) <= OWN:
            names = [name for name in query["feature"] if name in self.may]
            ids = [f"{name}_{query['type'][0]}_{uuid}" for name in names for uuid in query["uuid"]]
            # An item has it when one of its files is closed
            ids = [one for one in ids if "Copy" not in one or (self.closed if "item" in one else self.is_closed(one))]
            return Managing.a_list("authorizations", [{"id": f"jane_{one}"} for one in ids])
        if path.startswith("core/subscriptions/search/"):
            wanted = query.get("resource", [""])[0]
            found = [one for one in self.subscriptions.values() if wanted in ("", one["_resource"])]
            return Managing.a_list("subscriptions", [Managing.public(one) for one in found])
        if found := re.fullmatch(r"core/subscriptions/(\d+)/resource", path):
            place = self.places.get(self.subscriptions[int(found[1])]["_resource"])
            return (200, place) if place else (404, b"")
        if (name := path.removeprefix("config/properties/")) in self.settings:
            return 200, {"name": name, "values": self.settings[name], "type": "property"}
        if path == "captcha/challenge":
            return 200, self.challenge
        return (200, self.person) if path == f"eperson/epersons/{self.person['uuid']}" else None

    def is_closed(self, authorization: str) -> bool:
        return authorization.rsplit("_", 1)[1] in self.closed

    def change(self, method: str, path: str, query: dict[str, list[str]], sent: Any) -> tuple[int, Any] | None:
        if path in ("tools/itemrequests", "tools/feedbacks"):
            return 201, b""
        if path == "core/subscriptions":
            times = [one["value"] for one in sent["subscriptionParameterList"]]
            return 201, self.subscribe(query["resource"][0], *times)
        if found := re.fullmatch(r"core/subscriptions/(\d+)", path):
            number = int(found[1])
            if method == "DELETE":
                del self.subscriptions[number]
                return 204, b""
            self.subscriptions[number] |= {"subscriptionParameterList": sent["subscriptionParameterList"]}
            return 200, Managing.public(self.subscriptions[number])
        if path != f"eperson/epersons/{self.person['uuid']}":
            return None
        for one in sent:
            if one["path"] == "/password":
                if one["value"]["current_password"] != self.password:
                    return 403, b""
                if len(one["value"]["new_password"]) < 8:
                    return 422, b""
                self.password = one["value"]["new_password"]
                continue
            name, _, place = one["path"].removeprefix("/metadata/").partition("/")
            if one["op"] == "remove":
                del self.person["metadata"][name]
            elif place:
                self.person["metadata"][name] = [value("") | one["value"]]
            else:
                self.person["metadata"][name] = [value("") | new for new in one["value"]]
        names = (self.person["metadata"][f"eperson.{one}"][0]["value"] for one in ("firstname", "lastname"))
        self.person["name"] = " ".join(names)
        return 200, self.person
