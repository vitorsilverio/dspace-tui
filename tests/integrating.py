"""Quality assurance, suggestions, COAR Notify, harvesting, profiles and DOIs, as a real DSpace 10 answers them."""

import json
import re
from dataclasses import dataclass
from dataclasses import field
from typing import Any
from urllib.parse import unquote

SINCE = "2026-12-26T13:02:39.374Z"
FILTERS = ("type-equals-dataset_condition", "item-is-public_condition")
FORMATS = [
    {"id": "dc", "label": "Simple Dublin Core", "namespace": "http://www.openarchives.org/OAI/2.0/oai_dc/"},
    {"id": "qdc", "label": "Qualified Dublin Core", "namespace": "http://purl.org/dc/terms/"},
]
NEVER = {
    **{"harvest_type": "NONE", "oai_source": None, "oai_set_id": None, "metadata_config_id": None},
    **{"harvest_status": None, "harvest_message": None, "harvest_start_time": None, "last_harvested": None},
}
# Every name is in the message of an event, with null for the ones that it doesn't have
SAYS = ("type", "value", "pidHref", "openaireId", "acronym", "code", "funder", "title", "abstract")


@dataclass
class Integrating:
    """Nothing here answers before ``is_on``."""

    is_on: bool = False
    events: dict[str, dict] = field(default_factory=dict)
    # What was decided, by the id of the event
    decisions: dict[str, str] = field(default_factory=dict)
    # The project of an event
    projects: dict[str, dict] = field(default_factory=dict)
    # What the person can ask about any item
    asks: list[str] = field(default_factory=list)
    suggestions: dict[str, dict] = field(default_factory=dict)
    taken: list[str] = field(default_factory=list)
    services: dict[int, dict] = field(default_factory=dict)
    messages: dict[str, dict] = field(default_factory=dict)
    requests: list[dict] = field(default_factory=list)
    harvest: dict = field(default_factory=lambda: dict(NEVER))
    dois: list[str] = field(default_factory=list)
    has_profiles: bool = True
    profile: dict | None = None
    queue: dict[int, dict] = field(default_factory=dict)
    orcid_says: tuple[int, str] = (201, "")
    # The item of the person, and one about them that is not theirs yet
    person: dict = field(default_factory=dict)
    claimed: list[str] = field(default_factory=list)
    disconnection: str = "admin_and_owner"

    def start(self, person: dict) -> None:
        self.is_on = True
        self.person = person
        self.an_event("abstract", "ENRICH/MISSING/ABSTRACT", 0.9, abstract="[red]Corals grew slower.")
        self.an_event("doi", "ENRICH/MORE/PID", 0.8, type="doi", value="10.1000/1")
        self.an_event("project", "ENRICH/MISSING/PROJECT", 0.5, title="Reef watch", acronym="REEF")
        self.an_event("wrong", "REQUEST/WITHDRAWN", 1, source="DSpaceUsers", reason="The file is of another article")
        for number, title in enumerate(("Light in the sea", "Night in the sea"), 1):
            metadata = {"dc.title": [title], "dc.contributor.author": ["Doe, Jane"], "dc.date.issued": ["2020-01-31"]}
            self.suggestions[f"openaire:{person['uuid']}:{number}"] = {
                "id": f"openaire:{person['uuid']}:{number}",
                "display": title,
                "source": "openaire",
                "externalSourceUri": f"http://localhost/server/api/integration/externalsources/openaire/entryValues/{number}",
                "score": f"{100 - number}.00",
                "evidences": {"AuthorNamesScorer": {"score": "100.00", "notes": "The name matches"}},
                "metadata": {name: [{"value": one} for one in values] for name, values in metadata.items()},
                "type": "suggestion",
            }
        self.a_service(1, "Open Reviews", [{"pattern": "request-review", "constraint": None, "automatic": False}])
        self.a_message("offer", "Outgoing", "QUEUE_STATUS_FAILED", "Offer", target=1, object="item-25")
        self.a_message("answer", "Incoming", "QUEUE_STATUS_PROCESSED", "Accept", origin=1, context="item-25")

    def an_event(self, name: str, topic: str, trust: float, source: str = "openaire", **message: str) -> None:
        self.events[name] = {
            **{"id": name, "source": source, "originalId": "oai:1", "title": "Item number 25", "topic": topic},
            **{"trust": f"{trust:.3f}", "eventDate": SINCE, "status": "PENDING", "type": "qualityassuranceevent"},
            "message": {**dict.fromkeys(SAYS), **message} if source == "openaire" else message,
        }

    def a_service(self, number: int, name: str, patterns: list[dict]) -> dict:
        self.services[number] = {
            **{"id": number, "name": name, "description": "Peer reviews", "url": "https://reviews.example.org"},
            **{"ldnUrl": "https://reviews.example.org/inbox", "enabled": True, "score": 0.5, "type": "ldnservice"},
            **{"lowerIp": "192.0.2.1", "upperIp": "192.0.2.9", "notifyServiceInboundPatterns": patterns},
        }
        return self.services[number]

    def a_message(self, name: str, way: str, state: str, kind: str, **about: Any) -> None:
        self.messages[name] = {
            **{"id": name, "notificationId": name, "notificationType": way, "queueStatusLabel": state},
            **{"activityStreamType": kind, "coarNotifyType": "coar-notify:ReviewAction", "queueAttempts": 5},
            **{"queueLastStartTime": SINCE, "message": '{"type": ["Offer"]}', "type": "message", **about},
        }

    def sources(self, item: str = "") -> list[dict]:
        names = dict.fromkeys(["openaire", "DSpaceUsers"])
        counts = {name: sum(one["source"] == name for one in self.events.values()) for name in names}
        return [
            {"id": f"{name}:{item}" if item else name, "lastEvent": SINCE, "totalEvents": count}
            for name, count in counts.items()
            if count or not item
        ]

    def topics(self, source: str, item: str = "") -> list[dict]:
        found: dict[str, int] = {}
        for one in self.events.values():
            if one["source"] == source:
                found[one["topic"]] = found.get(one["topic"], 0) + 1
        return [
            {
                "id": f"{source}:{name.replace('/', '!')}{f':{item}' if item else ''}",
                **{"name": name, "lastEvent": SINCE, "totalEvents": count},
            }
            for name, count in found.items()
        ]

    @property
    def targets(self) -> list[dict]:
        total = len(self.suggestions)
        uuid = self.person["uuid"]
        found = [{"id": f"openaire:{uuid}", "display": "Doe, Jane", "source": "openaire", "total": total}]
        return found if total else []

    @staticmethod
    def page(name: str, found: list[Any]) -> tuple[int, dict]:
        page = {"number": 0, "size": 100, "totalPages": 1, "totalElements": len(found)}
        return 200, {"_embedded": {name: found}, "_links": {}, "page": page}

    def answer(self, method: str, path: str, query: dict[str, list[str]], body: bytes) -> tuple[int, Any] | None:
        """The answer to a request, or None when it is about something else."""
        if not self.is_on:
            return None
        path = unquote(path).removeprefix("/server/api/")
        if method != "GET":
            return self.change(method, path, query, body.decode())
        about = query.get("target", [""])[0]
        match path.split("/"):
            case ["integration", "qualityassurancesources", *_]:
                return self.page("qualityassurancesources", self.sources(about))
            case ["integration", "qualityassurancetopics", *_]:
                return self.page("qualityassurancetopics", self.topics(query["source"][0], about))
            case ["integration", "qualityassuranceevents", "search", _]:
                source, topic = query["topic"][0].split(":")[:2]
                wanted = (source, topic.replace("!", "/"))
                found = [one for one in self.events.values() if (one["source"], one["topic"]) == wanted]
                return self.page("qualityassuranceevents", found)
            case ["integration", "qualityassuranceevents", event, "related"]:
                return (200, self.projects[event]) if event in self.projects else (204, b"")
            case ["config", "correctiontypes", *_]:
                return self.page("correctiontypes", [{"id": name, "topic": "x"} for name in self.asks])
            case ["integration", "suggestionsources"]:
                return self.page("suggestionsources", [{"id": "openaire", "total": len(self.targets)}])
            case ["integration", "suggestiontargets", *_]:
                return self.page("suggestiontargets", self.targets)
            case ["integration", "suggestions", *_]:
                return self.page("suggestions", list(self.suggestions.values()))
            case ["ldn", "ldnservices"]:
                return self.page("ldnservices", list(self.services.values()))
            case ["ldn", "ldnservices", "search", "byLdnUrl"]:
                found = [one for one in self.services.values() if one["ldnUrl"] == query["ldnUrl"][0]]
                return (200, found[0]) if found else (204, b"")
            case ["ldn", "ldnservices", "search", _]:
                accepts = query["pattern"][0]
                found = [
                    one
                    for one in self.services.values()
                    if accepts in [each["pattern"] for each in one["notifyServiceInboundPatterns"]]
                ]
                return self.page("ldnservices", found)
            case ["ldn", "ldnservices", number]:
                return 200, self.services[int(number)]
            case ["ldn", "messages"]:
                return self.page("messages", list(self.messages.values()))
            case ["ldn", "messages", name]:
                return 200, self.messages[name]
            case ["ldn", "notifyrequests", _]:
                return 200, {"notifyStatus": self.requests}
            case ["config", "itemfilters"]:
                return self.page("itemfilters", [{"id": name} for name in FILTERS])
            case ["config", "submissioncoarnotifyconfigs", _]:
                patterns = [("request-review", True), ("request-ingest", False)]
                patterns = [{"pattern": name, "multipleRequest": many} for name, many in patterns]
                return 200, {"id": "coarnotify", "patterns": patterns}
            case ["core", "collections", _, "harvester"]:
                return 200, self.harvest
            case ["config", "harvestermetadata"]:
                return 200, {"configs": FORMATS}
            case ["core", "items", _, "identifiers"]:
                found = [{"value": "http://localhost/handle/1/25", "identifierType": "handle"}]
                found += [
                    {"value": f"https://doi.org/{one}", "identifierType": "doi", "identifierStatus": "TO_BE_REGISTERED"}
                    for one in self.dois
                ]
                return 200, {"identifiers": found}
            case ["config", "properties", "researcher-profile.entity-type"] if self.has_profiles:
                return 200, {"name": path, "values": ["Person"]}
            case ["config", "properties", "orcid.disconnection.allowed-users"]:
                return 200, {"name": path, "values": [self.disconnection]}
            case ["config", "properties", "orcid.authorize-url"]:
                return 200, {"name": path, "values": ["https://orcid.example.org/authorize"]}
            case ["config", "properties", "orcid.application-client-id"]:
                return 200, {"name": path, "values": ["APP-1"]}
            case ["config", "properties", "orcid.scope"]:
                return 200, {"name": path, "values": ["/authenticate", "/read-limited"]}
            case ["eperson", "profiles", _]:
                return (200, self.profile) if self.profile else (404, {"status": 404, "error": "Not Found"})
            case ["eperson", "profiles", _, "item"]:
                return 200, self.person
            case ["eperson", "orcidqueues", *_]:
                return self.page("orcidqueues", list(self.queue.values()))
        return None

    def change(self, method: str, path: str, query: dict[str, list[str]], text: str) -> tuple[int, Any] | None:
        sent = json.loads(text) if text[:1] in ("{", "[") else text
        match method, path.split("/"):
            case "PATCH", ["integration", "qualityassuranceevents", event]:
                self.decisions[event] = sent[0]["value"]
                return 200, {**self.events.pop(event), "status": sent[0]["value"]}
            case "DELETE", ["integration", "qualityassuranceevents", event]:
                del self.events[event]
                return 204, b""
            case "DELETE", ["integration", "qualityassuranceevents", event, "related"]:
                del self.projects[event]
                return 204, b""
            case "POST", ["integration", "qualityassuranceevents", event, "related"]:
                self.projects[event] = {**self.person, "uuid": query["item"][0]}
                return 201, b""
            case "POST", ["integration", "qualityassuranceevents"]:
                self.an_event("asked", "REQUEST/WITHDRAWN", 1, source="DSpaceUsers", reason=sent["reason"])
                self.asks = []
                return 201, self.events["asked"]
            case "DELETE", ["integration", "suggestions", name]:
                del self.suggestions[name]
                return 204, b""
            case "POST", ["submission", "workspaceitems"] if "externalsources" in text:
                self.taken.append(f"{text.rpartition('/')[2]} to {query['owningCollection'][0]}")
                # The part of the submissions answers it
                return None
            case "POST", ["ldn", "ldnservices"]:
                number = max(self.services, default=0) + 1
                self.services[number] = {**sent, "id": number}
                return 201, self.services[number]
            case "PATCH", ["ldn", "ldnservices", number]:
                service = self.services[int(number)]
                for patch in sent:
                    self.patch_service(service, patch["op"], patch["path"], patch.get("value"))
                return 200, service
            case "DELETE", ["ldn", "ldnservices", number]:
                del self.services[int(number)]
                return 204, b""
            case "POST", ["ldn", "messages", name, "enqueueretry"]:
                self.messages[name]["queueStatusLabel"] = "QUEUE_STATUS_QUEUED_FOR_RETRY"
                return 200, self.messages[name]
            case "PUT", ["core", "collections", _, "harvester"]:
                if sent.get("oai_set_id") == "wrong":
                    return 422, {"status": 422, "error": "Unprocessable or invalid entity"}
                self.harvest = {**NEVER, "harvest_status": "READY", **sent}
                return 200, self.harvest
            case "POST", ["pid", "identifiers"]:
                self.dois.append("10.5072/1")
                return 201, {"value": "https://doi.org/10.5072/1", "identifierType": "doi"}
            case _, ["eperson", "profiles", *_]:
                return self.change_profile(method, sent)
            case "DELETE", ["eperson", "orcidqueues", number]:
                del self.queue[int(number)]
                return 204, b""
            case "POST", ["eperson", "orcidhistories"]:
                status, why = self.orcid_says
                if status < 300:
                    del self.queue[int(text.rpartition("/")[2])]
                return 201, {"id": 1, "status": status, "responseMessage": why}
        return None

    @staticmethod
    def patch_service(service: dict, operation: str, path: str, value: Any) -> None:
        name = re.sub(r"^/|/-$", "", path)
        name = "ldnUrl" if name == "ldnurl" else name
        if name != "notifyServiceInboundPatterns":
            service[name] = None if operation == "remove" else value
        elif operation == "remove":
            service[name] = []
        else:
            service[name] = [*service[name], value]

    def change_profile(self, method: str, sent: Any) -> tuple[int, Any]:
        if method == "DELETE":
            self.profile = None
            return 204, b""
        if method == "POST":
            if sent:
                self.claimed.append(sent.rpartition("/")[2])
            self.profile = {"id": "jane", "visible": False}
            return 201, self.profile
        for patch in sent:
            name, value = patch["path"].rpartition("/")[2], patch.get("value")
            if name == "visible":
                self.profile["visible"] = value
            elif patch["op"] == "remove":
                self.profile |= {"orcid": None, "orcidSynchronization": None}
            elif name == "orcid":
                choices = {"mode": "MANUAL", "publicationsPreference": "DISABLED", "fundingsPreference": "DISABLED"}
                self.profile |= {"orcid": value, "orcidSynchronization": choices | {"profilePreferences": []}}
            else:
                names = {"mode": "mode", "profile": "profilePreferences"}
                choice = names.get(name, f"{name}Preference")
                value = [one for one in value.split(",") if one] if name == "profile" else value
                self.profile["orcidSynchronization"][choice] = value
        return 200, self.profile
