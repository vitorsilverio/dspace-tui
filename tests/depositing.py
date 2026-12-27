"""The submissions and reviews of the simulated server, with answers in the shape of the ones of a real DSpace 10."""

import json
import re
from dataclasses import dataclass
from dataclasses import field
from typing import Any
from urllib.parse import parse_qs
from urllib.parse import unquote


def value(text: str, place: int = 0) -> dict:
    return {"value": text, "language": None, "authority": None, "confidence": -1, "place": place}


def form_field(label: str, *metadata: str, kind: str = "onebox", vocabulary: str | None = None, **properties) -> dict:
    """The metadata can have a label, as in ``ISSN=dc.identifier.issn``."""
    options = [name.rpartition("=") for name in metadata]
    return {
        "input": {"type": kind},
        "label": label,
        "mandatory": False,
        "repeatable": False,
        "hints": f"About the {label.lower()}.",
        "selectableMetadata": [
            {"metadata": name, "label": text or None, "controlledVocabulary": vocabulary, "closed": kind == "dropdown"}
            for text, _, name in options
        ],
        "languageCodes": [],
        **properties,
    }


FIELDS = [
    form_field("Author", "dc.contributor.author", repeatable=True),
    form_field("Title", "dc.title", mandatory=True),
    form_field("Date of Issue", "dc.date.issued", kind="date"),
    form_field("Identifiers", "ISSN=dc.identifier.issn", "ISBN=dc.identifier.isbn", repeatable=True),
    form_field("Type", "dc.type", kind="dropdown", vocabulary="types", repeatable=True),
    form_field("Language", "dc.language.iso", kind="dropdown", vocabulary="types"),
    form_field("Subject", "dc.subject", kind="tag", vocabulary="subjects", repeatable=True),
    form_field("Abstract", "dc.description.abstract", kind="textarea"),
    form_field("Edition", "dc.description.version", typeBind=["Book"]),
    form_field("Project", selectableRelationship={"relationshipType": "isProjectOfPublication"}),
]
STEPS = [
    ("collection", "collection", None, None),
    ("describe", "submission-form", None, None),
    ("access", "accessCondition", None, None),
    ("upload", "upload", None, None),
    ("license", "license", "SUBMISSION", {"main": None, "other": "READONLY"}),
    ("cc", "cclicense", None, None),
]
CONDITIONS = [
    {"name": "openaccess", "hasStartDate": False, "hasEndDate": False},
    {"name": "embargo", "hasStartDate": True, "hasEndDate": False, "maxStartDate": "2030-12-31"},
]


LICENSES = [
    {
        "id": "standard",
        "name": "Creative Commons",
        "fields": [
            {
                "id": "commercial",
                "label": "cc-license.commercial.label",
                "enums": [
                    {"id": "y", "label": "cc-license.commercial.option.yes.label"},
                    {"id": "n", "label": "cc-license.commercial.option.no.label"},
                ],
            },
            {"id": "jurisdiction", "label": "Where", "enums": [{"id": "us", "label": "US"}]},
            {"id": "extra", "label": "cc-license.new.label", "enums": [{"id": "a", "label": "A"}, {"id": "b"}]},
        ],
    },
    {"id": "zero", "name": "CC0", "fields": []},
]


def a_list(name: str, found: list[dict]) -> tuple[int, dict]:
    page = {"number": 0, "size": 100, "totalPages": 1, "totalElements": len(found)}
    return 200, {"_embedded": {name: found}, "_links": {}, "page": page}


@dataclass
class Depositing:
    """What is not in the repository yet. Everything belongs to the only user of the server."""

    url: str = ""
    # By the type and the id
    submissions: dict[tuple[str, int], dict] = field(default_factory=dict)
    # The submission in the review of each task, by the type and the id
    tasks: dict[tuple[str, int], int] = field(default_factory=dict)
    options: list[str] = field(
        default_factory=lambda: ["submit_approve", "submit_reject", "submit_edit_metadata", "return_to_pool"]
    )
    info: dict = field(default_factory=dict)
    history: list[str] = field(default_factory=list)
    has_review: bool = True
    steps: list[tuple] = field(default_factory=lambda: list(STEPS))
    fields: list[dict] = field(default_factory=lambda: list(FIELDS))
    # The kind of the items, on a server that has kinds
    kind: str = ""
    # What the person can bring from other services, by the kind of item
    sources: dict[str, list[str]] = field(default_factory=lambda: {"none": ["crossref", "myService"]})
    entries: list[dict] = field(default_factory=list)
    licenses: list[dict] = field(default_factory=lambda: list(LICENSES))
    # The ones of others that a group of the person follows
    followed: list[dict] = field(default_factory=list)
    # What the reviewer sent
    decisions: list[dict[str, list[str]]] = field(default_factory=list)
    # What was looked for in each service
    asked: list[tuple[str, str]] = field(default_factory=list)
    # How many times the server still mixes up the forms
    mixed_up: int = 0
    # The ways to edit an item with a form, which only DSpace 10 has
    modes: list[str] = field(default_factory=list)

    def add(self, number: int | str, kind: str = "workspaceitem", **metadata: str) -> dict:
        """A submission. ``dc_title`` is its title."""
        content = {name.replace("_", "."): [value(text)] for name, text in metadata.items()}
        ready = kind != "workspaceitem"
        self.submissions[kind, number] = {
            "id": number,
            "type": kind,
            "sections": {
                "collection": "collection-1",
                "describe": content,
                "access": {"discoverable": True, "accessConditions": []},
                "upload": {"primary": None, "files": [self.a_file("thesis.pdf")] if ready else []},
                "license": {"url": None, "acceptanceDate": None, "granted": ready},
            },
            "_links": {},
            "_embedded": {"submissionDefinition": {"id": "traditional", "name": "traditional"}},
        }
        return self.submissions[kind, number]

    def add_review(self, number: int, title: str, taken: bool = False) -> None:
        self.add(number, "workflowitem", dc_title=title)
        self.tasks["claimedtask" if taken else "pooltask", number] = number

    @staticmethod
    def a_file(name: str) -> dict:
        return {"uuid": f"file-{name}", "metadata": {"dc.title": [value(name)]}, "accessConditions": [], "sizeBytes": 9}

    def with_errors(self, submission: dict) -> dict:
        sections, missing = submission["sections"], []
        if not sections["describe"].get("dc.title"):
            missing.append(("error.validation.required", "/sections/describe/dc.title"))
        if not sections["upload"]["files"]:
            missing.append(("error.validation.filerequired", "/sections/upload"))
        if not sections["license"]["granted"]:
            missing.append(("error.validation.license.required", "/sections/license"))
        return {**submission, "errors": [{"message": message, "paths": [path]} for message, path in missing]}

    def mine(self) -> list[dict]:
        """What the search for the submissions of the user finds."""
        return [self.with_errors(submission) for submission in self.submissions.values()]

    def answer(self, method: str, path: str, query: dict[str, list[str]], body: bytes) -> tuple[int, Any] | None:
        """What a request to change or read these answers, or None when it is about something else."""
        path = path.removeprefix("/server/api/")
        if found := re.fullmatch(r"\w+/(workspaceitem|workflowitem)s/(\d+)(/\w+)?", path):
            kind, number, part = found[1], int(found[2]), found[3]
            if submission := self.submissions.get((kind, number)):
                return self.change(method, submission, part, body)
            return 404, b""
        if self.modes and path == "core/edititems/search/findModesById":
            return a_list("edititemmodes", [{"id": name, "name": name, "label": None} for name in self.modes])
        if found := re.fullmatch(r"core/edititems/([\w-]+:\w+)(/\w+)?", unquote(path)):
            return self.change(method, self.submissions["edititem", found[1]], found[2], body)
        if found := re.fullmatch(r"workflow/(\w+)s/(\d+)(/\w+)?", path):
            return self.review(method, (found[1], int(found[2])), found[3], body)
        if found := re.fullmatch(r"integration/externalsources/(\w+)/entries", path):
            self.asked.append((found[1], query["query"][0]))
            return a_list("externalSourceEntries", self.entries)
        match method, path:
            case "GET", "core/entitytypes/search/findAllByAuthorizedExternalSource":
                return a_list("entitytypes", [{"id": n, "label": kind} for n, kind in enumerate(self.sources)])
            case "GET", "integration/externalsources" | "integration/externalsources/search/findByEntityType":
                names = self.sources[query.get("entityType", ["none"])[0]]
                return a_list("externalsources", [{"id": name, "name": name} for name in names])
            case "GET", "config/submissioncclicenses":
                return a_list("submissioncclicenses", self.licenses)
            case "GET", "config/submissioncclicenseUrls/search/rightsByQuestions":
                answers = "-".join(query[name][0] for name in sorted(query) if name.startswith("answer_"))
                address = f"https://creativecommons.org/{query['license'][0]}/{answers}"
                return 200, {"url": address, "type": "submissioncclicenseUrl"}
            case "POST", "submission/workspaceitems" if b"filename=" in body:
                name = re.search(rb'filename="([^"]+)"', body)[1].decode()
                if name == "many.bib":
                    return 422, {"status": 422, "message": "Unprocessable or invalid entity"}
                new = self.add(100, dc_title="What the file says")
                new["sections"]["upload"]["files"].append(self.a_file(name))
                return 200, {"_embedded": {"workspaceitems": [self.with_errors(new)]}}
            case "POST", "submission/workspaceitems" if b"entryValues" in body:
                self.asked.append(("start", body.decode().rsplit("/", 1)[1]))
                return 201, self.with_errors(self.add(100, dc_title="What the service says"))
            case "POST", "submission/workspaceitems":
                return 201, self.with_errors(self.add(100))
            case "POST", "workflow/workflowitems":
                number = int(body.decode().rstrip("/").rpartition("/")[2])
                submission = self.submissions.pop(("workspaceitem", number))
                if not self.has_review:
                    return 201, b""
                sent = self.submissions["workflowitem", number] = {**submission, "type": "workflowitem"}
                return 201, sent
            case "POST", "workflow/claimedtasks":
                number = int(body.decode().rstrip("/").rpartition("/")[2])
                self.tasks["claimedtask", number] = self.tasks.pop(("pooltask", number))
                return 201, {"id": number, "type": "claimedtask"}
            case "GET", "workflow/pooltasks/search/findByUser" | "workflow/claimedtasks/search/findByUser":
                kind = path.split("/")[1][:-1]
                tasks = [{"id": number, "type": kind} for name, number in self.tasks if name == kind]
                size, page = int(query["size"][0]), int(query.get("page", ["0"])[0])
                total = {
                    "number": page,
                    "size": size,
                    "totalPages": -(-len(tasks) // size),
                    "totalElements": len(tasks),
                }
                shown = tasks[page * size : (page + 1) * size]
                return 200, {"_embedded": {f"{kind}s": shown}, "_links": {}, "page": total}
            case "GET", "config/submissiondefinitions/traditional":
                steps = [
                    {"id": name, "sectionType": kind, "mandatory": True, "scope": scope, "visibility": visibility}
                    for name, kind, scope, visibility in self.steps
                ]
                embedded = {"sections": {"_embedded": {"sections": steps}}}
                return 200, {"id": "traditional", "name": "traditional", "isDefault": True, "_embedded": embedded}
            case "GET", "config/submissionforms/describe" if self.mixed_up:
                self.mixed_up -= 1
                return 200, {"id": "other", "name": "other", "rows": [{"fields": [form_field("Wrong", "dc.wrong")]}]}
            case "GET", "config/submissionforms/describe-dc-contributor-editor":
                inside = [
                    form_field("Editor", "dc.contributor.editor"),
                    form_field("Affiliation", "oairecerif.editor.affiliation", repeatable=True),
                    form_field("Role", "local.role", kind="dropdown", vocabulary="types"),
                ]
                return 200, {"id": "describe-dc-contributor-editor", "name": "x", "rows": [{"fields": inside}]}
            case "GET", "config/submissionforms/describe":
                return 200, {"id": "describe", "name": "describe", "rows": [{"fields": [one]} for one in self.fields]}
            case "GET", "config/submissionuploads/upload":
                return 200, {"id": "upload", "name": "upload", "accessConditionOptions": CONDITIONS}
            case "GET", "config/submissionuploads/upload/metadata":
                fields = [form_field("Title", "dc.title"), form_field("Description", "dc.description")]
                return 200, {"id": "file", "name": "file", "rows": [{"fields": fields}]}
            case "GET", "config/submissionaccessoptions/access":
                return 200, {"id": "access", "canChangeDiscoverable": True, "accessConditionOptions": CONDITIONS}
            case "GET", "core/collections/collection-1/license":
                return 200, {
                    "custom": False,
                    "text": "\n".join(f"Line {number} of the license" for number in range(1, 60)),
                }
        return None

    def change(self, method: str, submission: dict, part: str | None, body: bytes) -> tuple[int, Any]:
        sections = submission["sections"]
        if part == "/item":
            metadata = {**sections["describe"]}
            if self.kind:
                metadata["dspace.entity.type"] = [value(self.kind)]
            if self.history:
                metadata["dc.description.provenance"] = [value(text) for text in self.history]
            item = {"id": "item-25", "uuid": "item-25", "type": "item", "metadata": metadata, "handle": None}
            return 200, {**item, "inArchive": False, "discoverable": True, "withdrawn": False}
        if part == "/collection":
            name = {"dc.title": [value("Physics papers")]}
            return 200, {"uuid": "collection-1", "type": "collection", "metadata": name, "archivedItemsCount": 2}
        if method == "DELETE":
            del self.submissions[submission["type"], submission["id"]]
            return 204, b""
        if method == "POST":
            name = re.search(rb'filename="([^"]+)"', body)[1].decode()
            sections["upload"]["files"].append(self.a_file(name))
        if method == "PATCH":
            if any(" " in str(patch.get("value")) for patch in json.loads(body) if patch["path"].endswith("/url")):
                old = {"message": "error.validation.required", "paths": ["/sections/describe/dc.title"]}
                new = {"message": "error.validation.custom-url.invalid-characters", "paths": ["/sections/page/url"]}
                return 422, [old, new]
            for patch in json.loads(body):
                self.patch(sections, patch["path"].split("/")[2:], patch["op"], patch.get("value"))
            if address := sections.get("cc", {}).get("uri"):
                sections["cc"]["rights"] = f"License {address.rsplit('/', 2)[1]}"
        return 200, self.with_errors(submission)

    @staticmethod
    def patch(sections: dict, path: list[str], operation: str, new: Any) -> None:
        *way, last = path
        target: Any = sections
        for name in way:
            # What other services are asked for is not there before the first one
            new_one = [] if name.startswith("request-") else {}
            target = target[int(name)] if isinstance(target, list) else target.setdefault(name, new_one)
        if last == "-":
            target += new
        elif last == "redirected-urls" and operation == "add":
            target.setdefault(last, []).append(new)
        elif operation == "remove":
            del target[int(last) if isinstance(target, list) else last]
        else:
            target[last] = new

    def review(self, method: str, task: tuple[str, int], part: str | None, body: bytes) -> tuple[int, Any]:
        if task not in self.tasks:
            return 404, b""
        if part == "/workflowitem":
            return 200, self.with_errors(self.submissions["workflowitem", self.tasks[task]])
        if part == "/action":
            action = {"id": "action", "options": self.options, "advanced": bool(self.info)}
            return 200, {**action, "advancedInfo": [self.info] if self.info else None}
        number = self.tasks.pop(task)
        if method == "DELETE":
            self.tasks["pooltask", number] = number
        else:
            self.decisions.append(parse_qs(body.decode()))
        return 204, b""
