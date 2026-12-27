"""The submissions of everyone in the simulated server, with answers in the shape of the ones of a real DSpace 10."""

import re
from dataclasses import dataclass
from dataclasses import field
from datetime import UTC
from datetime import datetime
from datetime import timedelta
from typing import Any

# The type of a submission of each state in the filter of the server
STATES = {"workflowitem": "Workflow", "workspaceitem": "Workspace"}


def value(text: str) -> dict:
    return {"value": text, "language": None, "authority": None, "confidence": -1, "place": 0}


def a_page(name: str, found: list[dict]) -> tuple[int, dict]:
    page = {"number": 0, "size": 100, "totalPages": 1, "totalElements": len(found)}
    return 200, {"_embedded": {name: found}, "_links": {}, "page": page}


def person(name: str) -> dict:
    first, last = name.split()
    metadata = {"eperson.firstname": [value(first)], "eperson.lastname": [value(last)]}
    about = {"canLogIn": True, "requireCertificate": False, "email": f"{first.lower()}@example.org", "netid": None}
    uuid = first.lower()
    return {"id": uuid, "uuid": uuid, "name": name, "type": "eperson", "handle": None, "metadata": metadata, **about}


def group(name: str) -> dict:
    return {"id": name, "uuid": name, "name": name, "type": "group", "handle": None, "metadata": {}, "permanent": False}


@dataclass
class Queue:
    """What waits. The numbers start at 900, so that they are not the ones of the submissions of the user."""

    submissions: dict[int, dict] = field(default_factory=dict)
    groups: dict[str, list[str]] = field(
        default_factory=lambda: {"editors": ["Eve Editor", "Max Muster"], "more-editors": ["Ann Lee"]}
    )
    # What was done: the method, the path and as whom
    changes: list[tuple[str, str, str | None]] = field(default_factory=list)
    acting_as: str | None = None
    # The people who the server lets nobody act as
    administrators: set[str] = field(default_factory=lambda: {"max"})
    # The groups that follow each submission, with what they may do
    followed: dict[int, tuple[str, str]] = field(default_factory=dict)
    # The numbers of the submissions that can't change
    stuck: set[int] = field(default_factory=set)

    def add(self, title: str, days: int, step: str | None = "editstep", owner: str | None = None, **more: str) -> int:
        """A submission without a step was not sent."""
        number = 900 + len(self.submissions)
        about = {"title": title, "days": days, "step": step, "owner": owner, "submitter": "Sue Submitter", **more}
        self.submissions[number] = {"kind": "workflowitem" if step else "workspaceitem", **about}
        return number

    def search(self, query: dict[str, list[str]]) -> tuple[list[dict], list[dict]]:
        """The submissions, and the facets."""
        found = dict(self.submissions)
        words = query.get("query", [""])[0]
        if age := re.search(r"lastModified_dt:[\[{](\*|NOW-(\d+)DAYS) TO (\*|NOW-(\d+)DAYS)\]", words):
            most, least = int(age[2] or 100_000), int(age[4] or -1)
            found = {number: one for number, one in found.items() if least <= one["days"] < most}
            words = words.replace(age[0], "").replace("()", "").replace(" AND ", "")
        words = words.strip("() ").lower()
        found = {number: one for number, one in found.items() if words in one["title"].lower()}
        for state in query.get("f.namedresourcetype", []):
            found = {number: one for number, one in found.items() if state == f"{STATES[one['kind']]},equals"}
        states = [STATES[one["kind"]] for one in found.values()]
        values = [
            {
                "label": state,
                "count": states.count(state),
                "_links": {"search": {"href": f"https://x.org/?f.namedresourcetype={state},equals"}},
            }
            for state in sorted(set(states))
        ]
        facet = {"name": "namedresourcetype", "_links": {}, "_embedded": {"values": values}}
        return [self.a_submission(number) for number in found], [facet]

    def a_submission(self, number: int) -> dict:
        return {"id": number, "type": self.submissions[number]["kind"], "sections": {}, "errors": [], "_links": {}}

    def item(self, number: int) -> dict:
        one = self.submissions[number]
        changed = datetime.now(UTC) - timedelta(days=one["days"], hours=1)
        metadata = {"dc.title": [value(one["title"])], "dc.contributor.author": [value("Sousa, Ana")]}
        about = {"inArchive": False, "discoverable": True, "withdrawn": False, "lastModified": changed.isoformat()}
        uuid = f"waiting-{number}"
        return {"id": uuid, "uuid": uuid, "type": "item", "handle": None, "metadata": metadata, **about}

    def answer(self, method: str, path: str, query: dict[str, list[str]], body: bytes) -> tuple[int, Any] | None:
        path = path.removeprefix("/server/api/")
        if path.startswith("core/supervisionorders") or "waiting-" in query.get("uuid", [""])[0]:
            answer = self.supervise(method, path, query)
            if answer:
                return answer
        if method != "GET":
            return self.change(method, path, query, body)
        if found := re.fullmatch(r"\w+/(?:workspace|workflow)items/(\d+)/(\w+)", path):
            number = int(found[1])
            if one := self.submissions.get(number):
                return self.part(number, one, found[2])
        if found := re.fullmatch(r"workflow/(claimed|pool)tasks/search/findAllByItem", path):
            number = int(query["uuid"][0].removeprefix("waiting-"))
            is_there = bool(self.submissions[number]["owner"]) == (found[1] == "claimed")
            return a_page(f"{found[1]}tasks", [{"id": number, "type": f"{found[1]}task"}] if is_there else [])
        if found := re.fullmatch(r"workflow/claimedtasks/(9\d\d)/owner", path):
            return 200, person(self.submissions[int(found[1])]["owner"])
        if found := re.fullmatch(r"authz/resourcepolicies/70(\d\d)/group", path):
            return 200, group(self.followed[int(found[1])][0])
        if re.fullmatch(r"workflow/pooltasks/9\d\d/group|core/collections/theses/workflowGroups/editor", path):
            return 200, group("editors")
        if (found := re.fullmatch(r"eperson/groups/([\w-]+)/(epersons|subgroups)", path)) and found[1] in self.groups:
            if found[2] == "epersons":
                return a_page("epersons", [person(name) for name in self.groups[found[1]]])
            # Each of them is in the other one, which has to end somewhere
            return a_page("subgroups", [group(name) for name in self.groups if name != found[1]])
        if path == "authz/authorizations/search/object" and "/epersons/" in query["uri"][0]:
            who = query["uri"][0].rpartition("/")[2]
            return a_page("authorizations", [] if who in self.administrators else [{"id": "loginOnBehalfOf"}])
        return None

    def supervise(self, method: str, path: str, query: dict[str, list[str]]) -> tuple[int, Any] | None:
        """A real server doesn't say what an order is for."""
        orders = [{"id": number, "type": "supervisionorder", "_links": {}} for number in self.followed]
        if path == "core/supervisionorders":
            self.followed[len(self.followed) + 1] = (query["group"][0], query["type"][0])
            return 201, orders[0] if orders else {"id": 1, "type": "supervisionorder", "_links": {}}
        if path == "core/supervisionorders/search/byItem":
            return a_page("supervisionorders", orders)
        if path == "authz/resourcepolicies/search/resource":
            about = {"type": "resourcepolicy", "action": "WRITE", "policyType": "TYPE_SUBMISSION", "name": None}
            found = [{"id": 7000 + number, **about} for number, one in self.followed.items() if one[1] == "EDITOR"]
            return a_page("resourcepolicies", found)
        if found := re.fullmatch(r"core/supervisionorders/(\d+)(/group)?", path):
            if method == "DELETE":
                del self.followed[int(found[1])]
                return 204, b""
            return 200, group(self.followed[int(found[1])][0])
        return None

    def part(self, number: int, one: dict, name: str) -> tuple[int, Any] | None:
        match name:
            case "item":
                return 200, self.item(number)
            case "collection":
                metadata = {"dc.title": [value("Theses")]}
                about = {"type": "collection", "metadata": metadata, "archivedItemsCount": 2}
                return 200, {"id": "theses", "uuid": "theses", **about}
            case "submitter":
                return 200, person(one["submitter"])
            case "step":
                return 200, {"id": one["step"], "type": "workflowstep"}

    def change(self, method: str, path: str, query: dict[str, list[str]], body: bytes) -> tuple[int, Any] | None:
        place = body.decode(errors="replace") if method == "POST" else path
        number = int(found[0]) if (found := re.search(r"9\d\d$", place)) else 0
        if number not in self.submissions:
            return None
        if number in self.stuck:
            return 403, {"status": 403, "error": "Forbidden", "message": "No", "path": path, "timestamp": ""}
        self.changes.append((method, path + "?expunge" * ("expunge" in query), self.acting_as))
        one = self.submissions[number]
        if path == "workflow/claimedtasks":
            who = self.acting_as or "jane"
            one["owner"] = next(
                (name for some in self.groups.values() for name in some if name.lower().startswith(who)), "Jane Doe"
            )
            return 201, {"id": number, "type": "claimedtask"}
        if path.startswith("workflow/claimedtasks/"):
            one["owner"] = None
        elif path.startswith("workflow/workflowitems/") and "expunge" not in query:
            one |= {"kind": "workspaceitem", "step": None, "owner": None}
        else:
            del self.submissions[number]
        return 204, b""
