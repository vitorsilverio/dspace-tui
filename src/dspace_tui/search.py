"""Finding items."""

from collections.abc import Sequence
from typing import Any

from dspace import DSpaceObject
from dspace import Facet
from dspace import SearchConfiguration
from dspace import SearchFilter
from dspace import SearchResults
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.content import Content
from textual.widgets import Footer
from textual.widgets import Input

from dspace_tui import batch
from dspace_tui import objects
from dspace_tui import processes
from dspace_tui.browse import choose_list
from dspace_tui.connection import ServerProblem
from dspace_tui.details import Details
from dspace_tui.dialogs import Box
from dspace_tui.dialogs import Choice
from dspace_tui.dialogs import Form
from dspace_tui.dialogs import Question
from dspace_tui.entities import NEWEST
from dspace_tui.entities import Group
from dspace_tui.settings import Bookmark
from dspace_tui.settings import place_of
from dspace_tui.widgets import QUIET
from dspace_tui.widgets import FacetList
from dspace_tui.widgets import MarkList
from dspace_tui.widgets import ResultList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

# The script that writes what was found to a file
EXPORT = "metadata-export-search"
# The one that changes who opens the files of several items
ACCESS = "bulk-access-control"
EMPTY = "Nothing found. Try other words or fewer filters."
# The facet with the kinds
KIND = "entityType"
# What a search can bring, with how the server calls it
WHAT: dict[str, tuple[str, str | list[str]]] = {
    "items": ("Items", "item"),
    "places": ("Communities and collections", ["community", "collection"]),
    "everything": ("Everything", ["item", "community", "collection"]),
}
# How a value is compared, as the server calls it and as it reads after the name of the field
OPERATORS = {
    "contains": "has",
    "notcontains": "doesn't have",
    "equals": "is",
    "notequals": "is not",
    "authority": "has the authority",
    "notauthority": "doesn't have the authority",
    "query": "matches",
}
SORTS = {
    "score": "Most relevant",
    "dc.title": "Title",
    "dc.date.issued": "Date issued",
    "dc.date.accessioned": "Date added",
    "person.familyName": "Last name",
    "person.givenName": "First name",
    "person.birthDate": "Date of birth",
    "organization.legalName": "Name",
    "organization.foundingDate": "Founding date",
    "organization.address.addressCountry": "Country",
    "organization.address.addressLocality": "City",
}


class FoundList(MarkList):
    """What a search found. Only who can do something about several items at once marks them."""

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in ("mark", "mark_all"):
            return self.can_mark and super().check_action(action, parameters)
        return super().check_action(action, parameters)

    @property
    def can_mark(self) -> bool:
        session = self.app.session
        return session is not None and ACCESS in session.scripts and all(one.type == "item" for one in self.items)

    def two_lines(self, item: Any, width: int) -> Content:
        mark = self.mark_of(item)
        lines = super().two_lines(item, width - len(mark and mark[0]))
        return Content.assemble(mark, lines) if mark else lines


class SearchScreen(ServerScreen):
    """The search, with its filters at the left side and the item under the cursor at the right."""

    AUTO_FOCUS = "#query"
    # The kind of its bookmarks
    KEPT_AS = "search"
    BINDINGS = [
        Binding("f", "field", "Field"),
        Binding("w", "what", "What"),
        Binding("s", "sort", "Sort"),
        Binding("b", "browse", "Browse"),
        Binding("x", "clear", "Clear"),
        Binding("e", "manage", "Manage"),
        Binding("asterisk", "app.bookmark", "Bookmark", key_display="*"),
        Binding("escape", "results", "Results", show=False),
        *QUIET,
    ]
    SIZE = 20
    # How many values "more…" brings
    MORE = 50

    def __init__(self):
        super().__init__()
        self.tab = "search"
        self.heading = "Items"
        self.what = "items"
        # The words to start with
        self.words = ""
        # What every search here has, besides the words
        self.within = ""
        # The kind of item, such as Person, and the filters and orders that the repository has for it
        self.kind = ""
        self.configuration: str | None = None
        self.configurations: dict[str, SearchConfiguration] = {}
        self.scope: DSpaceObject | None = None
        self.filters: list[tuple[SearchFilter, str]] = []
        self.sort: str | None = None
        self.facets: list[Facet] = []
        # How many the last search found, and what it asked
        self.total = 0
        self.last: dict[str, Any] = {}

    def compose(self) -> ComposeResult:
        yield TopBar(self.tab)
        yield Input(self.words, placeholder="Search by title, author, subject or any word", id="query", classes="box")
        with Horizontal():
            yield FacetList(id="filters", classes="box side")
            yield FoundList(date=lambda item: objects.first(item, "dc.date.issued")[:10], id="results", classes="box")
            yield Details(id="preview", classes="box")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#query").border_title = "Search"
        self.query_one("#filters").border_title = "Narrow by"
        self.query_one("#results").border_title = self.heading
        self.query_one("#preview").border_title = "Item"
        self.action_reload()

    def action_reload(self) -> None:
        self.start(self.search(self.query_one("#results", ResultList).page))

    async def search(self, page: int = 0, focus: bool = False) -> None:
        """Show a page of what was asked, and optionally go to it."""
        results = self.query_one("#results", ResultList)
        filters = self.query_one("#filters", FacetList)
        self.begin(filters)
        found = await self.fill(results, self.find_items, page)
        self.end(filters, failed=found is None)
        if found is None:
            return
        results.show(
            self.shown(found),
            page,
            self.SIZE,
            found.page.totalElements,
            "Nothing found. Try other words or fewer filters.",
        )
        self.facets = found.facets
        self.total = found.page.totalElements
        self.show_filters()
        self.refresh_bindings()
        if focus:
            results.focus()

    async def find_items(self, page: int) -> SearchResults:
        await self.configure()
        self.last = self.asked()
        return await self.client.search(page=page, size=self.SIZE, sort=self.sort, **self.last)

    def shown(self, found: SearchResults) -> Sequence[Any]:
        """What goes in the list."""
        return [hit.object for hit in found.hits]

    async def configure(self) -> None:
        """Use the filters and orders that the repository has for a kind of item.

        A server that has none for it answers with the ones for everything.
        """
        name = self.kind.lower()
        if not name and not self.configuration:
            return
        if name not in self.configurations:
            self.configurations[name] = await self.client.get_search_configuration(configuration=name or None)
        accepted = self.configurations[name]
        known = {option.filter for option in accepted.filters}
        # The server refuses a search with a filter or an order that it doesn't know
        if name and not {search_filter.name for search_filter, _ in self.filters} <= known:
            self.configuration = None
            return
        self.configuration = name or None
        self.filters = [one for one in self.filters if one[0].name in known]
        if self.sort and self.sort.split(",")[0] not in {option.name for option in accepted.sortOptions}:
            self.sort = None
            self.show_heading()

    def asked(self) -> dict:
        words = [
            self.query_one("#query", Input).value.strip(),
            f'search.entitytype:"{self.kind}"' if self.kind else "",
            self.within,
        ]
        words = [some for some in words if some]
        return {
            "query": " AND ".join(f"({some})" for some in words) if len(words) > 1 else next(iter(words), None),
            "dso_type": WHAT[self.what][1],
            "scope": self.scope,
            "filters": [search_filter for search_filter, _ in self.filters],
            "configuration": self.configuration,
        }

    def show_filters(self) -> None:
        labels = [f"In: {objects.title(self.scope)}"] if self.scope else []
        labels += [f"{objects.facet_name(KIND)}: {objects.kind_name(self.kind)}"] if self.kind else []
        self.query_one("#filters", FacetList).show(self.facets, labels + [label for _, label in self.filters])

    def find(
        self,
        search_filter: SearchFilter | None = None,
        label: str = "",
        scope: DSpaceObject | None = None,
        words: str = "",
    ) -> None:
        """Start a new search with only a filter or some words, or only in a community or collection."""
        self.query_one("#query", Input).value = words
        self.scope = scope
        self.kind = ""
        self.look_for("items")
        self.filters = [(search_filter, label)] if search_filter else []
        self.start(self.search(focus=scope is None))
        if scope:
            self.query_one("#query").focus()

    def bookmark(self) -> Bookmark:
        words = self.query_one("#query", Input).value.strip()
        where = {
            "words": words,
            "what": self.what if self.what != "items" else "",
            "type": self.kind,
            "within": self.within,
            "heading": self.heading if self.KEPT_AS != "search" else "",
            "filters": [
                {"field": one.name, "how": one.operator, "value": one.value, "label": label}
                for one, label in self.filters
            ],
            "sort": self.sort,
            "in": place_of(self.scope) if self.scope else None,
        }
        parts = [
            self.heading if self.KEPT_AS != "search" else "",
            objects.one_line(words),
            objects.kind_name(self.kind) if self.kind else "",
            *(label for _, label in self.filters),
            objects.title(self.scope) if self.scope else "",
        ]
        name = " · ".join(part for part in parts if part) or self.heading
        return Bookmark(name, self.KEPT_AS, {key: value for key, value in where.items() if value})

    def prepare(self, where: dict[str, Any], scope: DSpaceObject | None) -> None:
        """Take what a bookmark says, before the search starts."""
        filters = [
            (SearchFilter(name=one["field"], value=one["value"], operator=one["how"]), objects.one_line(one["label"]))
            for one in where.get("filters", [])
        ]
        what = where.get("what", "items")
        self.words, self.scope, self.filters = str(where.get("words", "")), scope, filters
        self.what = what if what in WHAT else "items"
        self.kind, self.sort = str(where.get("type", "")), where.get("sort")

    def come_back_to(self, where: dict[str, Any], scope: DSpaceObject | None) -> None:
        """The same, in the search that is already open."""
        self.prepare(where, scope)
        self.query_one("#query", Input).value = self.words
        self.look_for(self.what)
        self.start(self.search(focus=True))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.start(self.search(focus=True))

    def on_result_list_page_turned(self, event: ResultList.PageTurned) -> None:
        self.start(self.search(event.page))

    def on_result_list_item_highlighted(self, event: ResultList.ItemHighlighted) -> None:
        self.show_preview(event.item)

    def show_preview(self, item: Any) -> None:
        self.query_one("#preview", Details).show(item)

    def on_result_list_item_chosen(self, event: ResultList.ItemChosen) -> None:
        self.open(event.item)

    def open(self, item: Any) -> None:
        self.app.open_object(item)

    def on_facet_list_chosen(self, event: FacetList.Chosen) -> None:
        self.narrow(event.filter, event.label)

    def narrow(self, search_filter: SearchFilter, label: str) -> None:
        if search_filter.name == KIND and search_filter.operator == "equals":
            self.kind = search_filter.value
            self.start(self.search())
        elif search_filter not in [one for one, _ in self.filters]:
            self.filters.append((search_filter, label))
            self.start(self.search())

    def on_facet_list_filter_removed(self, event: FacetList.FilterRemoved) -> None:
        # In the order that they are shown
        first = [name for name in ("scope", "kind") if getattr(self, name)]
        if event.index >= len(first):
            del self.filters[event.index - len(first)]
        elif first[event.index] == "scope":
            self.scope = None
        else:
            self.kind = ""
        self.start(self.search())

    def on_facet_list_more_wanted(self, event: FacetList.MoreWanted) -> None:
        self.start(self.load_more(event.facet), "more")

    async def load_more(self, name: str) -> None:
        widget = self.query_one("#filters", FacetList)
        try:
            more = await self.app.ask(self.client.get_facet_values, name, size=self.MORE, **self.asked())
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return
        self.facets = [more if facet.name == name else facet for facet in self.facets]
        highlighted = widget.highlighted
        self.show_filters()
        widget.highlighted = highlighted

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        match action:
            case "what":
                # The other searches are only about items
                return type(self) is SearchScreen
            case "manage":
                return bool(self.what == "items" and self.total and self.actions())
        return super().check_action(action, parameters)

    def action_what(self) -> None:
        def chosen(what: str | None) -> None:
            if what:
                self.look_for(what)
                self.start(self.search())

        self.app.push_screen(
            Choice("Search for", {name: label for name, (label, _) in WHAT.items()}, self.what), chosen
        )

    def look_for(self, what: str) -> None:
        self.what = what
        if type(self) is SearchScreen:
            self.heading = WHAT[what][0]
            self.show_heading()

    def show_heading(self) -> None:
        order = SORTS.get(self.sort.split(",")[0]) or objects.one_line(self.sort.split(",")[0]) if self.sort else ""
        many = len(self.query_one("#results", MarkList).marked)
        parts = [self.heading, order, f"{many:,} marked" if many else ""]
        self.query_one("#results").border_title = Content(" · ".join(part for part in parts if part))

    def action_field(self) -> None:
        self.start(self.choose_field(), "field")

    async def choose_field(self) -> None:
        """Compare the values of a field, as the advanced search of the web interface."""
        try:
            known = await self.app.ask(
                self.client.get_search_configuration, self.scope, configuration=self.configuration
            )
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return
        names = {option.filter: objects.facet_name(option.filter) for option in known.filters}
        accepted = {operator for option in known.filters for operator in option.operators}
        ways = {name: label for name, label in OPERATORS.items() if name in accepted}
        if not names or not ways:
            self.notify("The repository has no fields to search in.")
            return
        boxes = {
            "field": Box("Field", next(iter(names)), options=names),
            "way": Box("How", next(iter(ways)), options=ways),
            "value": Box("Value", hint="Some words, or all of it", required=True),
        }

        async def send(new: dict[str, Any]) -> tuple[SearchFilter, str]:
            way = "" if new["way"] == "equals" else f" {ways[new['way']]}"
            found = SearchFilter(name=new["field"], value=new["value"], operator=new["way"])
            return found, f"{names[new['field']]}{way}: {objects.one_line(new['value'])}"

        form = Form("Search in a field", boxes, send)
        form.DOING = "Searching…"
        self.app.push_screen(form, lambda done: self.narrow(*form.saved) if done else None)

    def on_mark_list_marks_changed(self) -> None:
        self.show_heading()

    def actions(self) -> dict[str, str]:
        """What the person can do about what was found."""
        scripts = self.app.session.scripts if self.app.session else ()
        many = len(self.query_one("#results", MarkList).chosen)
        found = {
            EXPORT: f"Export all that was found to a spreadsheet ({self.total:,})…",
            ACCESS: "Who can open its files…" if many == 1 else f"Who can open the files of the {many:,} marked…",
        }
        return {name: label for name, label in found.items() if name in scripts and (name == EXPORT or many)}

    def action_manage(self) -> None:
        chosen = self.query_one("#results", MarkList).chosen

        def do(action: str | None) -> None:
            if action == EXPORT:
                self.start(self.export(), "manage")
            elif action == ACCESS:
                self.start(batch.change_access(self, *chosen), "manage")

        title = objects.title(chosen[0]) if len(chosen) == 1 else f"{len(chosen):,} marked"
        self.app.push_screen(Choice(title, self.actions()), do)

    async def export(self) -> None:
        """Write the metadata of all that was found to a spreadsheet, which the import of metadata reads."""
        try:
            setting = await self.app.ask(self.client.get_configuration, "bulkedit.export.max.items")
        except ServerProblem:
            setting = []
        most = int(setting[0]) if setting and setting[0].isdecimal() else 500
        asked = self.last
        parameters = {
            "-q": asked["query"],
            "-s": asked["scope"].uuid if asked["scope"] else None,
            "-c": asked["configuration"],
            "-f": [f"{one.name},{one.operator}={one.value}" for one in asked["filters"]],
        }

        def start(sure: bool | None) -> None:
            if sure:
                processes.begin(self, EXPORT, parameters)

        text = f"The metadata of all that this search found ({self.total:,}) goes to a CSV file, for a spreadsheet."
        if self.total > most:
            text += (
                f"\n\nDSpace 9 and later write only the first {most:,}, unless the settings of the server allow more."
            )
        self.app.push_screen(Question("Export what was found", text, "Export"), start)

    def action_browse(self) -> None:
        self.start(choose_list(self, self.scope), "lists")

    def action_results(self) -> None:
        self.query_one("#results").focus()

    def action_clear(self) -> None:
        self.scope = None
        self.kind = ""
        self.filters = []
        self.query_one("#results", MarkList).marked = {}
        self.show_heading()
        self.start(self.search())

    def action_sort(self) -> None:
        self.start(self.choose_sort(), "sort")

    async def choose_sort(self) -> None:
        try:
            configuration = await self.app.ask(
                self.client.get_search_configuration, self.scope, configuration=self.configuration
            )
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return
        choices = {
            f"{option.name},{(option.sortOrder or 'asc').lower()}": SORTS.get(option.name)
            or objects.one_line(option.name)
            for option in configuration.sortOptions
        }

        def sort_by(chosen: str | None) -> None:
            if chosen:
                self.sort = chosen
                self.show_heading()
                self.start(self.search())

        self.app.push_screen(Choice("Sort by", choices, self.sort), sort_by)


class RelatedScreen(SearchScreen):
    """The search, only in what is related to an item."""

    AUTO_FOCUS = "#results"
    KEPT_AS = "related"
    BINDINGS = [Binding("escape", "dismiss", "Back")]

    def __init__(self, group: Group, title: str, tab: str):
        super().__init__()
        self.tab = tab
        self.within = group.words
        self.heading = f"{group.name} · {title}"
        self.sort = NEWEST
