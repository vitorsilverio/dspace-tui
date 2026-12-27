"""The scripts, processes, alerts, reports and statistics of the simulated server, as a real DSpace 10 answers them."""

import json
import re
from dataclasses import dataclass
from dataclasses import field
from typing import Any

SCRIPTS = {
    "metadata-export": [
        ("-i", "String", False, "ID or handle of thing to export"),
        ("-a", "boolean", False, "all fields"),
    ],
    "metadata-export-search": [("-q", "String", False, "The discovery search string")],
    "metadata-import": [("-v", "boolean", False, "just validate"), ("-f", "InputStream", True, "source file")],
    "export": [("-t", "String", True, "type"), ("-i", "String", True, "ID")],
    "import": [("-z", "InputStream", False, "name of zip file")],
    "curate": [("-t", "String", False, "curation task name"), ("-h", "boolean", False, "help")],
    "bulk-access-control": [("-u", "String", True, "target"), ("-f", "InputStream", True, "file")],
    "metadata-deletion": [("-m", "String", True, "metadata field name"), ("-l", "boolean", False, "lists them")],
    "object-deletion": [("-i", "String", True, "UUID or handle of the object to delete")],
    "harvest": [("-r", "boolean", False, "run"), ("-o", "boolean", False, "start over"), ("-c", "String", False, "to")],
}
STARTED = "2026-12-26T12:06:07.748+00:00"
LOG = """2026-12-26T12:06:07.748957181Z INFO {name} - {number} @ The script has started
2026-12-26T12:06:07.752392463Z WARN {name} - {number} @ [red]One line is strange
2026-12-26T12:06:07.752392463Z INFO {name} - {number} @ The script has completed
"""
TASKS = "plugin.named.org.dspace.curate.CurationTask"


def a_file(uuid: str, name: str) -> dict:
    return {
        **{"id": uuid, "uuid": uuid, "name": name, "handle": None, "metadata": {}, "type": "bitstream"},
        **{"sizeBytes": 1500, "bundleName": None},
    }


@dataclass
class Running:
    """Nothing here answers before ``is_on``, except the scripts, which every login asks for."""

    is_on: bool = False
    processes: dict[int, dict] = field(default_factory=dict)
    # What was sent to start each one, as it is
    sent: list[str] = field(default_factory=list)
    # The new processes stay in this state
    state: str = "COMPLETED"
    alerts: list[dict] = field(default_factory=list)
    settings: dict[str, list[str]] = field(default_factory=dict)
    # Whether the person may see the processes of everyone
    sees_all: bool = True
    refuses: bool = False
    # How many times what a process wrote is not there yet
    late: int = 0
    before: str = ""
    events: list[dict] = field(default_factory=list)
    reports: dict[str, list[dict]] = field(default_factory=dict)
    health: dict = field(default_factory=dict)
    items: list[dict] = field(default_factory=list)

    def start(self) -> None:
        self.is_on = True
        self.settings = {
            TASKS: ["org.dspace.ctask.general.NoOp = noop", "org.example.Mine = my_task"],
            "audit.enabled": ["true"],
            "contentreport.enable": ["true"],
        }
        self.health = {
            "status": "DOWN",
            "components": {
                "db": {"status": "UP", "details": {"database": "PostgreSQL"}},
                "seo": {"status": "UP_WITH_ISSUES", "details": {"sitemap": "Sitemaps are missing."}},
                "solrSearchCore": {"status": "DOWN", "details": {"error": "No answer from [red]Solr"}},
            },
        }
        self.a_process("metadata-export", [{"name": "-i", "value": "collection-1"}], "COMPLETED")
        self.a_process("curate", [{"name": "-t", "value": "noop"}], "FAILED")

    def a_process(self, name: str, parameters: list[dict], state: str) -> dict:
        number = len(self.processes) + 1
        over = state in ("COMPLETED", "FAILED")
        self.processes[number] = {
            **{"processId": number, "scriptName": name, "userId": "jane", "processStatus": state, "type": "process"},
            **{"creationTime": STARTED, "startTime": STARTED, "parameters": parameters},
            "endTime": "2026-12-26T12:07:12.748+00:00" if over else None,
        }
        return self.processes[number]

    def page(self, name: str, found: list[Any], query: dict[str, list[str]]) -> tuple[int, dict]:
        number, size = (int(query.get(key, [usual])[0]) for key, usual in (("page", "0"), ("size", "20")))
        page = {"number": number, "size": size, "totalPages": -(-len(found) // size), "totalElements": len(found)}
        return 200, {"_embedded": {name: found[number * size : (number + 1) * size]}, "_links": {}, "page": page}

    def answer(self, method: str, path: str, query: dict[str, list[str]], body: bytes) -> tuple[Any, ...] | None:
        """The answer to a request, or None when it is about something else."""
        path = path.removeprefix("/server/").removeprefix("api/")
        if path == "system/scripts":
            return self.page("scripts", [self.a_script(name) for name in SCRIPTS] if self.is_on else [], query)
        if not self.is_on:
            return None
        if method != "GET":
            return self.change(method, path, body)
        if path.startswith("system/processes"):
            return self.process(path, query)
        if found := re.fullmatch(r"system/scripts/([^/]+)", path):
            return 200, self.a_script(found[1])
        if found := re.fullmatch(r"config/properties/(.+)", path):
            values = self.settings.get(found[1])
            return (
                (200, {"name": found[1], "values": values}) if values else (404, {"status": 404, "error": "Not Found"})
            )
        if path.startswith("system/systemwidealerts"):
            shown = [one for one in self.alerts if one["active"] or not path.endswith("active")]
            return self.page("systemwidealerts", shown, query)
        if path.startswith("system/auditevents"):
            wanted = query.get("object", [""])[0]
            return self.page("auditevents", [one for one in self.events if wanted in one["subjectUUID"]], query)
        if path == "pid/find":
            return 302, b"", {"Location": "/server/api/core/collections/collection-1"}
        if found := re.fullmatch(r"core/bitstreams/log-(\d+)/content", path):
            number = int(found[1])
            return 200, self.before.encode() + LOG.format(
                name=self.processes[number]["scriptName"], number=number
            ).encode()
        if path == "actuator/health":
            return 200, self.health
        if path == "actuator/info":
            return 200, {"app": {"name": "Test repository", "version": "10.2"}, "java": {"version": "21"}}
        if path == "contentreport/filteredcollections":
            line = {"label": "[red]Physics", "handle": "123456789/103", "community_label": "Theses", "values": {}}
            line |= {"nb_total_items": 5, "all_filters_value": len(self.items)}
            return 200, {"collections": [line], "summary": {**line, "label": None}}
        if path == "contentreport/filtereditems":
            return 200, {"items": self.items, "itemCount": 5}
        if path == "statistics/usagereports/search/object":
            uuid = query["uri"][0].rpartition("/")[2]
            return self.page("usagereports", self.reports.get(uuid, []), query)
        if path == "config/bulkaccessconditionoptions/default":
            options = [{"name": "openaccess"}, {"name": "embargo", "hasStartDate": True}]
            options = {f"{one}AccessConditionOptions": options for one in ("item", "bitstream")}
            return 200, {"id": "default", **options}
        return None

    @staticmethod
    def a_script(name: str) -> dict:
        parameters = [
            {"name": one, "nameLong": f"-{one}", "type": kind, "mandatory": needed, "description": about}
            for one, kind, needed, about in SCRIPTS[name]
        ]
        about = f"What {name} does"
        return {"id": name, "name": name, "description": about, "parameters": parameters, "type": "script"}

    def process(self, path: str, query: dict[str, list[str]]) -> tuple[int, Any]:
        newest = [self.processes[number] for number in sorted(self.processes, reverse=True)]
        if path == "system/processes":
            return (
                self.page("processes", newest, query) if self.sees_all else (403, {"status": 403, "error": "Forbidden"})
            )
        if path.endswith("/search/own"):
            return self.page("processes", newest[:1], query)
        number, _, what = path.removeprefix("system/processes/").partition("/")
        process = self.processes.get(int(number))
        if process is None:
            return 404, {"status": 404, "error": "Not Found"}
        name = process["scriptName"]
        if what == "output":
            if self.late > 0:
                self.late -= 1
                return 204, b""
            return 200, a_file(f"log-{number}", f"{number}-{name}.log")
        if what == "files":
            made = [a_file("made", "[red]export.csv")] if name == "metadata-export" else []
            return self.page("files", [*made, a_file(f"log-{number}", f"{number}-{name}.log")], query)
        return 200, process

    def change(self, method: str, path: str, body: bytes) -> tuple[int, Any] | None:
        text = body.decode(errors="replace")
        if found := re.fullmatch(r"system/scripts/([^/]+)/processes", path):
            if self.refuses:
                return 400, {"status": 400, "error": "Bad Request", "message": "Request is invalid or incorrect"}
            self.sent.append(text)
            parameters = json.loads(re.search(r"^\[.*\]", text, re.M)[0])
            return 202, self.a_process(found[1], parameters, self.state)
        if found := re.fullmatch(r"system/processes/(\d+)", path):
            del self.processes[int(found[1])]
            return 204, b""
        if path.startswith("system/systemwidealerts"):
            self.alerts = [{"alertId": 1, "type": "systemwidealert", **json.loads(text)}]
            return (201 if method == "POST" else 200), self.alerts[0]
        return None
