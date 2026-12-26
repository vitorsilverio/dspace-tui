"""How much something was visited and downloaded."""

from collections.abc import Sequence

from dspace import DSpaceObject
from dspace import Facet
from dspace import FacetValue
from dspace.dspace_objects import UsageReport
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.content import Content
from textual.widgets import Footer

from dspace_tui import objects
from dspace_tui.connection import every
from dspace_tui.widgets import QUIET
from dspace_tui.widgets import Columns
from dspace_tui.widgets import FacetList
from dspace_tui.widgets import ServerScreen
from dspace_tui.widgets import TopBar

# The feature of the server that allows it. In many repositories everyone has it
FEATURE = "canViewUsageStatistics"
MONTHS = "TotalVisitsPerMonth"
# The names of the lists, in the order of the screen
LISTS = {
    "TotalVisits": "Visits",
    "TotalDownloads": "Downloads",
    "TopCountries": "Countries",
    "TopCities": "Cities",
}

PLACES = ("TopCountries", "TopCities")


def counted(report: UsageReport | None) -> list[tuple[str, int]]:
    """The lines of a report, with how many views each one has."""
    points = report.points if report else []
    return [(objects.one_line(point.label or point.id), sum(point.values.values())) for point in points]


def short(month: str) -> str:
    """June 2026 as Jun 26, so that more columns fit."""
    name, _, year = month.partition(" ")
    return f"{name[:3]} {year[-2:]}" if year.isdigit() else month


class CountList(FacetList):
    """Names with how many views each one has."""

    BINDINGS = [Binding("enter", "select", show=False)]

    def show_counts(self, counts: Sequence[tuple[str, int]]) -> None:
        values = [FacetValue(label=label, count=count) for label, count in counts if count]
        self.show([Facet(name=self.id, values=values)])
        self.border_subtitle = f"{sum(value.count for value in values):,} in all" if len(values) > 1 else ""


class StatisticsScreen(ServerScreen):
    """The visits and the downloads of an item, a collection, a community or the whole repository."""

    AUTO_FOCUS = "CountList"
    BINDINGS = [Binding("escape", "dismiss", "Back"), *QUIET]

    def __init__(self, obj: DSpaceObject, tab: str):
        super().__init__()
        self.obj = obj
        self.tab = tab

    def compose(self) -> ComposeResult:
        yield TopBar(self.tab)
        yield Columns(id="months", classes="box")
        with Horizontal(id="counts"):
            for name in LISTS:
                yield CountList(headings=False, id=name, classes="box")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#months").border_title = Content(f"Statistics: {self.name_of_it}")
        for name, title in LISTS.items():
            self.query_one(f"#{name}").border_title = title
        self.action_reload()

    @property
    def name_of_it(self) -> str:
        return objects.one_line(self.obj.name) if self.obj.type == "site" else objects.title(self.obj)

    def action_reload(self) -> None:
        self.start(self.load())

    async def load(self) -> None:
        months = self.query_one("#months", Columns)
        lists = {name: self.query_one(f"#{name}", CountList) for name in LISTS}
        for widget in lists.values():
            self.begin(widget)
        found = await self.fill(months, every, self.client, self.client.get_usage_reports(self.obj, size=20))
        for widget in lists.values():
            self.end(widget, failed=found is None)
        if found is None:
            return
        reports = {report.reportType: report for report in found}
        # The whole repository only has its most visited items
        months.display = MONTHS in reports
        months.show([(short(label), count) for label, count in counted(reports.get(MONTHS))])
        for name, widget in lists.items():
            counts = counted(reports.get(name))
            # Many servers don't know where their visitors are
            widget.display = name in reports and (name not in PLACES or bool(counts))
            widget.show_counts(counts)
        if not months.display:
            # They are not all the visits
            lists["TotalVisits"].border_subtitle = ""
            lists["TotalVisits"].border_title = Content(f"The most visited items of {self.name_of_it}")
        next(widget for widget in (*lists.values(), months) if widget.display).focus()
