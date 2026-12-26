"""Finding items."""

from dspace import DSpaceObject
from dspace import Facet
from dspace import SearchFilter
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Footer
from textual.widgets import Input
from textual.widgets import OptionList
from textual.widgets.option_list import Option

from dspace_tui import objects
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import ask
from dspace_tui.details import Details
from dspace_tui.widgets import FacetList
from dspace_tui.widgets import ResultList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

EMPTY = "Nothing found. Try other words or fewer filters."
SORTS = {
    "score": "Most relevant",
    "dc.title": "Title",
    "dc.date.issued": "Date issued",
    "dc.date.accessioned": "Date added",
}


class SearchScreen(ServerScreen):
    """The search, with its filters at the left side and the item under the cursor at the right."""

    AUTO_FOCUS = "#query"
    BINDINGS = [
        Binding("s", "sort", "Sort"),
        Binding("x", "clear", "Clear"),
        Binding("escape", "results", "Results", show=False),
    ]
    SIZE = 20
    # How many values "more…" brings
    MORE = 50

    def __init__(self):
        super().__init__()
        self.scope: DSpaceObject | None = None
        self.filters: list[tuple[SearchFilter, str]] = []
        self.sort: str | None = None
        self.facets: list[Facet] = []

    def compose(self) -> ComposeResult:
        yield TopBar("search")
        yield Input(placeholder="Search by title, author, subject or any word", id="query", classes="box")
        with Horizontal():
            yield FacetList(id="filters", classes="box side")
            yield ResultList(date=lambda item: objects.first(item, "dc.date.issued")[:10], id="results", classes="box")
            yield Details(id="preview", classes="box")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#query").border_title = "Search"
        self.query_one("#filters").border_title = "Narrow by"
        self.query_one("#results").border_title = "Items"
        self.query_one("#preview").border_title = "Item"
        self.action_reload()

    def action_reload(self) -> None:
        self.start(self.search(self.query_one("#results", ResultList).page))

    async def search(self, page: int = 0, focus: bool = False) -> None:
        """Show a page of what was asked, and optionally go to it."""
        results = self.query_one("#results", ResultList)
        found = await self.fill(results, self.client.search, page=page, size=self.SIZE, sort=self.sort, **self.asked())
        if found is None:
            return
        items = [hit.object for hit in found.hits]
        results.show(
            items, page, self.SIZE, found.page.totalElements, "Nothing found. Try other words or fewer filters."
        )
        self.facets = found.facets
        self.show_filters()
        if focus:
            results.focus()

    def asked(self) -> dict:
        return {
            "query": self.query_one("#query", Input).value.strip() or None,
            "dso_type": "item",
            "scope": self.scope,
            "filters": [search_filter for search_filter, _ in self.filters],
        }

    def show_filters(self) -> None:
        labels = [f"In: {objects.title(self.scope)}"] if self.scope else []
        self.query_one("#filters", FacetList).show(self.facets, labels + [label for _, label in self.filters])

    def find(
        self, search_filter: SearchFilter | None = None, label: str = "", scope: DSpaceObject | None = None
    ) -> None:
        """Start a new search with only a filter, or only in a community or collection."""
        self.query_one("#query", Input).value = ""
        self.scope = scope
        self.filters = [(search_filter, label)] if search_filter else []
        self.start(self.search(focus=scope is None))
        if scope:
            self.query_one("#query").focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.start(self.search(focus=True))

    def on_result_list_page_turned(self, event: ResultList.PageTurned) -> None:
        self.start(self.search(event.page))

    def on_result_list_item_highlighted(self, event: ResultList.ItemHighlighted) -> None:
        self.query_one("#preview", Details).show(event.item)

    def on_result_list_item_chosen(self, event: ResultList.ItemChosen) -> None:
        self.app.open_item(event.item)

    def on_facet_list_chosen(self, event: FacetList.Chosen) -> None:
        if event.filter not in [search_filter for search_filter, _ in self.filters]:
            self.filters.append((event.filter, event.label))
            self.start(self.search())

    def on_facet_list_filter_removed(self, event: FacetList.FilterRemoved) -> None:
        index = event.index
        if self.scope:
            index -= 1
        if index < 0:
            self.scope = None
        else:
            del self.filters[index]
        self.start(self.search())

    def on_facet_list_more_wanted(self, event: FacetList.MoreWanted) -> None:
        self.start(self.load_more(event.facet), "more")

    async def load_more(self, name: str) -> None:
        widget = self.query_one("#filters", FacetList)
        try:
            more = await ask(self.client.get_facet_values, name, size=self.MORE, **self.asked())
        except ServerProblem as problem:
            self.notify(str(problem), severity="error", markup=False)
            return
        self.facets = [more if facet.name == name else facet for facet in self.facets]
        highlighted = widget.highlighted
        self.show_filters()
        widget.highlighted = highlighted

    def action_results(self) -> None:
        self.query_one("#results").focus()

    def action_clear(self) -> None:
        self.scope = None
        self.filters = []
        self.start(self.search())

    def action_sort(self) -> None:
        self.start(self.choose_sort(), "sort")

    async def choose_sort(self) -> None:
        try:
            configuration = await ask(self.client.get_search_configuration, self.scope)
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
                self.query_one("#results").border_title = Content(f"Items · {choices[chosen]}")
                self.start(self.search())

        self.app.push_screen(Choice("Sort by", choices, self.sort), sort_by)


class Choice(ModalScreen[str | None]):
    """One of a few options."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Back")]

    def __init__(self, title: str, choices: dict[str, str], current: str | None = None):
        super().__init__()
        self.title_text = title
        self.choices = choices
        self.current = current

    def compose(self) -> ComposeResult:
        options = [
            Option(Content(f"{'●' if value == self.current else ' '} {label}")) for value, label in self.choices.items()
        ]
        widget = OptionList(*options, classes="box")
        widget.border_title = self.title_text
        yield widget

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(list(self.choices)[event.option_index])
