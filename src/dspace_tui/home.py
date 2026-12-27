"""The home page: what the repository is, what is in it and what came in last."""

import re
from contextlib import suppress
from datetime import date
from functools import partial
from typing import Any

from dspace import DSpaceApiError
from dspace import DSpaceObject
from dspace import DSpaceResponsePage
from dspace import Facet
from dspace import SearchFilter
from dspace import SearchResults
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.content import Content
from textual.reactive import reactive
from textual.widgets import Footer
from textual.widgets import Static

from dspace_tui import objects
from dspace_tui.about import AboutScreen
from dspace_tui.browse import choose_list
from dspace_tui.connection import ServerProblem
from dspace_tui.connection import together
from dspace_tui.entities import some_of
from dspace_tui.manage import allowed
from dspace_tui.search import KIND
from dspace_tui.statistics import FEATURE
from dspace_tui.statistics import StatisticsScreen
from dspace_tui.system import left
from dspace_tui.widgets import Columns
from dspace_tui.widgets import FacetList
from dspace_tui.widgets import ResultList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

# How far back the chart goes when the server can't divide all the years in a useful way
YEARS = 100


def years_of(label: str) -> tuple[int, int]:
    """The first and the last year of a value of a date facet, such as 2010 - 2019."""
    years = [int(year) for year in re.findall(r"\d+", label)] or [0]
    return years[0], years[-1]


def date_facet(facets: list[Facet]) -> Facet | None:
    """The one with the dates. Not every repository gives it the same name."""
    by_name = next((facet for facet in facets if facet.name == "dateIssued"), None)
    return by_name or next((facet for facet in facets if facet.facetType == "date"), None)


def is_strange(facet: Facet) -> bool:
    """Whether the values say nothing about the usual years.

    The server divides the time from the oldest to the newest year in a few parts, and only gives the newest ones.
    One item with a wrong date, such as 9999, is enough to leave all the others out.
    """
    ends = [years_of(value.label) for value in facet.values]
    is_wide = len(ends) < 3 and any(last - first >= 10 for first, last in ends)
    return not ends or is_wide or max(first for first, _ in ends) > date.today().year + 1


def wrong_dates(name: str) -> str:
    """The words that find the items with a date that is no date, or with a year that can't be right.

    The server keeps the years as text, where 25 comes after 2026, so they can't be only compared.
    """
    future = f"{name}.year:[{date.today().year + 2} TO 2099]"
    return f"({name}:* AND -{name}.year:/(1[5-9]|20)[0-9][0-9]/) OR {future}"


class Repository(Static):
    """Which server it is, and how much is in it."""

    # How far the numbers are, from the old ones to the new
    counted: reactive[float] = reactive(1.0, init=False)

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(markup=False, **kwargs)
        self.counts: dict[str, int | None] = {}
        self.before: dict[str, int | None] = {}
        # How many items there are of each kind, in the repositories that tell them apart
        self.kinds: list[tuple[str, int]] = []

    def draw(self) -> None:
        info = self.app.client.api_info
        parts = [
            (objects.one_line(info.dspaceName), "bold $text-accent"),
            f"\n{objects.one_line(info.dspaceVersion)}\n",
            (objects.one_line(info.dspaceServer), "$foreground 60%"),
            "\n\n",
        ]
        for name, count in self.counts.items():
            old = self.before.get(name) or 0
            shown = "?" if count is None else f"{round(old + (count - old) * self.counted):,}"
            parts += [(shown, "bold $primary"), f" {name}   "]
        if self.kinds:
            kinds = " · ".join(some_of(name, count) for name, count in self.kinds)
            parts += ["\n", (kinds, "$foreground 60%")]
        self.update(Content.assemble(*parts))

    def show(self, counts: dict[str, int | None]) -> None:
        """The numbers go from the ones that were there to the new ones."""
        self.before, self.counts = self.counts, counts
        self.set_reactive(Repository.counted, 0.0)
        self.animate("counted", 1.0, duration=0.8, easing="out_cubic")

    def watch_counted(self) -> None:
        self.draw()


class HomeScreen(ServerScreen):
    """The home page."""

    AUTO_FOCUS = "#recent"
    BINDINGS = [
        Binding("t", "statistics", "Statistics"),
        Binding("w", "wrong_dates", "Wrong dates"),
        Binding("b", "browse", "Browse"),
        Binding("i", "about", "About"),
        Binding("B", "app.bookmarks", "Bookmarks"),
    ]
    RECENT = 20

    def __init__(self) -> None:
        super().__init__()
        # The repository itself, when the person may see how much it is visited
        self.site: DSpaceObject | None = None
        # The facet with the dates, when items with wrong ones spoil the chart
        self.spoiled = ""

    def compose(self) -> ComposeResult:
        yield TopBar("home")
        yield Static(id="alert", markup=False)
        with Horizontal(id="overview"):
            yield Repository(id="repository", classes="box")
            yield Columns(id="dates", classes="box")
        with Horizontal():
            yield ResultList(id="recent", classes="box")
            with Vertical(id="most", classes="side"):
                yield FacetList(headings=False, id="authors", classes="box")
                yield FacetList(headings=False, id="subjects", classes="box")
        yield Footer()

    def on_mount(self) -> None:
        for name, title in {
            "repository": "Repository",
            "dates": "Items by date issued",
            "recent": "Recent submissions",
            "authors": "Authors",
            "subjects": "Subjects",
        }.items():
            self.query_one(f"#{name}").border_title = title
        # The name of the repository is there from the start
        self.filled.add(self.query_one("#repository"))
        self.action_reload()

    def action_reload(self) -> None:
        self.query_one("#repository", Repository).draw()
        self.start(self.load_recent(0), "recent")
        self.start(self.load_counts(), "counts")
        self.start(self.load_facets(), "facets")
        self.start(self.load_alert(), "alert")
        self.start(self.load_site(), "site")

    async def load_alert(self) -> None:
        """The warning of the administrators to everyone. Nothing says so when there is none."""
        with suppress(ServerProblem):
            found = await self.app.ask(self.client.get_active_alerts)
            alert = next(iter(found.objects), None)
            widget = self.query_one("#alert", Static)
            widget.display = alert is not None
            if alert:
                remains = left(alert.countdownTo) if alert.countdownTo else ""
                text = objects.one_line(alert.message)
                widget.update(Content.assemble(("⚠ ", "bold"), text, (f"  in {remains}" if remains else "", "bold")))

    async def load_site(self) -> None:
        async def find() -> DSpaceObject | None:
            site = (await self.client.get_sites()).objects[0]
            user = self.app.session.user if self.app.session else None
            return site if await allowed(self.client, user, site, FEATURE) else None

        self.site = None
        with suppress(ServerProblem):
            self.site = await self.app.ask(find)
        self.refresh_bindings()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return {"statistics": self.site is not None, "wrong_dates": bool(self.spoiled)}.get(action, True)

    def action_statistics(self) -> None:
        self.app.push_screen(StatisticsScreen(self.site, "home"))

    async def load_counts(self) -> None:
        client = self.client
        ways = {
            "items": partial(client.search, dso_type="item", size=1),
            "collections": partial(client.get_collections, size=1),
            "communities": partial(client.get_communities, size=1),
        }

        async def count() -> list[DSpaceResponsePage | SearchResults | Exception]:
            pages = await together(lambda way: way(), ways.values())
            if all(isinstance(page, Exception) for page in pages):
                raise pages[0]
            return pages

        widget = self.query_one("#repository", Repository)
        if pages := await self.fill(widget, count):
            widget.show(
                {
                    name: None if isinstance(page, Exception) else page.page.totalElements
                    for name, page in zip(ways, pages, strict=True)
                }
            )

    async def load_recent(self, page: int) -> None:
        box = self.query_one("#recent", ResultList)
        found = await self.fill(
            box, self.client.search, dso_type="item", sort="dc.date.accessioned,desc", page=page, size=self.RECENT
        )
        if found:
            items = [hit.object for hit in found.hits]
            box.show(items, page, self.RECENT, found.page.totalElements, "This repository has no items yet.")

    def action_wrong_dates(self) -> None:
        self.app.find_words(wrong_dates(self.spoiled))

    async def load_facets(self) -> None:
        dates = self.query_one("#dates", Columns)
        lists = {name: self.query_one(f"#{name}s", FacetList) for name in ("author", "subject")}
        for widget in lists.values():
            self.begin(widget)
        facets, by_date, is_recent = await self.fill(dates, self.find_facets) or ([], None, False)
        for widget in lists.values():
            self.end(widget, failed=not facets)
        by_name: dict[str, Facet] = {facet.name: facet for facet in facets}
        for name, widget in lists.items():
            widget.show([by_name[name]] if name in by_name else [])
        if facets:
            self.spoiled = by_date.name if by_date and is_recent else ""
            self.refresh_bindings()
            dates.border_subtitle = f"Last {YEARS} years" if is_recent else ""
            values = by_date.values if by_date else []
            found = sorted(
                (years_of(value.label), objects.facet_label("dateIssued", value.label), value.count) for value in values
            )
            # Shorter, so that more columns fit
            dates.show([(label.replace(" - ", "-"), count) for _, label, count in found])
            if not found:
                dates.say("The search of this repository has no dates to show.")
        repository = self.query_one("#repository", Repository)
        repository.kinds = [(value.label, value.count) for value in by_name[KIND].values] if KIND in by_name else []
        repository.draw()
        # Not every repository has these. The recent submissions take their place
        self.query_one("#most").display = any(name in by_name for name in lists)

    async def find_facets(self) -> tuple[list[Facet], Facet | None, bool]:
        """The facets, the one with the dates, and whether that one has only the last years."""
        client, this_year = self.client, date.today().year
        facets = await client.search_facets(dso_type="item", size=10)
        by_date = date_facet(facets)
        if by_date is None or not is_strange(by_date):
            return facets, by_date, False
        # Inside of these years the server divides only these years
        years = SearchFilter(
            name=by_date.name, value=f"[{this_year - YEARS + 1} TO {this_year + 1}]", operator="equals"
        )
        with suppress(DSpaceApiError):
            recent = date_facet(await client.search_facets(dso_type="item", filters=[years], size=10))
            if recent and (not is_strange(recent) or len(recent.values) > len(by_date.values)):
                return facets, recent, True
        return facets, by_date, False

    def action_about(self) -> None:
        self.app.push_screen(AboutScreen())

    def action_browse(self) -> None:
        self.start(choose_list(self), "lists")

    def on_result_list_page_turned(self, event: ResultList.PageTurned) -> None:
        self.start(self.load_recent(event.page), "recent")

    def on_result_list_item_chosen(self, event: ResultList.ItemChosen) -> None:
        self.app.open_item(event.item)

    def on_facet_list_chosen(self, event: FacetList.Chosen) -> None:
        self.app.find_with(event.filter, event.label)
