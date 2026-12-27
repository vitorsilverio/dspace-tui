"""What moves while the server is thinking. The other tests turn it off."""

import asyncio

import pytest
from textual.color import Color
from textual.color import Gradient

from dspace_tui import motion
from dspace_tui.connection import connect
from dspace_tui.motion import Skeleton


async def until(here, happened) -> None:
    for _ in range(300):
        if happened():
            return
        await here.pilot.pause(0.01)
    raise AssertionError("It did not happen")


def top_of(here, selector: str) -> str:
    """The first line of a box."""
    region = here.app.screen.query_one(selector).region
    line = here.app.screen._compositor.render_strips()[region.y]
    return "".join(segment.text for segment in line)[region.x : region.right]


async def test_the_first_time_has_the_shape_of_a_list(server, terminal):
    server.ready.clear()
    async with terminal(server.url, moving=True, settled=False) as here:
        await until(here, lambda: here.app.screen.query("#recent") and here.app.screen.query_one("#recent").loading)
        await until(here, lambda: "▄▄▄▄" in here.text)
        # It is still a box, with its name
        await until(here, lambda: "Recent submissions" in here.text)
        server.ready.set()
        await until(here, lambda: "Item number 25" in here.text)
        await until(here, lambda: "▄▄▄▄" not in here.text)


async def test_what_was_there_stays_while_it_loads_again(server, terminal):
    async with terminal(server.url, moving=True) as here:
        await here.pilot.press("down")
        server.ready.clear()
        await here.app.run_action("reload", here.app.screen)
        await until(here, lambda: "━" in top_of(here, "#recent"))
        assert "Recent submissions" in top_of(here, "#recent")
        assert "Item number 25" in here.text
        assert here.app.asking
        server.ready.set()
        await until(here, lambda: not here.app.asking)
        # The light goes on to the end of the line, and then the title is as before
        await until(here, lambda: not here.app.screen.query_one("#recent").sweep.is_moving)
        await until(here, lambda: top_of(here, "#recent").startswith("╭─ Recent submissions ──"))
        assert "━" not in top_of(here, "#recent")
        assert here.app.screen.query_one("#recent").highlighted == 1


async def test_a_title_that_changes_on_the_way_stays(server, terminal):
    async with terminal(server.url, moving=True) as here:
        box = here.app.screen.query_one("#recent")
        motion.refreshing(box, True)
        await until(here, lambda: "━" in top_of(here, "#recent"))
        box.border_title = "Another"
        motion.refreshing(box, False)
        await until(here, lambda: not box.sweep.is_moving)
        await until(here, lambda: top_of(here, "#recent").startswith("╭─ Another ──"))


async def test_numbers_and_meters_grow_to_what_they_are(server, terminal):
    async with terminal(server.url, moving=True) as here:
        await until(here, lambda: here.app.screen.query_one("#repository").counted == 1)
        await until(here, lambda: here.app.screen.query_one("#dates").grown == 1)
        await until(here, lambda: "25 items" in here.text and "█" in here.text)


@pytest.mark.parametrize("seconds", [0, 0.05, 0.1, 0.2, 0.4])
async def test_closing_while_things_move(server, terminal, seconds):
    async with terminal(server.url, moving=True) as here:
        await here.app.run_action("reload", here.app.screen)
        await asyncio.sleep(seconds)
    # An animation that goes on after its widget is gone would raise its error here


async def test_changing_the_server_while_things_move(server, terminal):
    async with terminal(server.url, moving=True) as here:
        await here.app.run_action("reload", here.app.screen)
        await here.app.use(*await connect(server.url))
        await here.settle()
        await until(here, lambda: "25 items" in here.text)


async def test_nothing_moves_when_the_person_turned_it_off(server, terminal):
    async with terminal(server.url) as here:
        server.ready.clear()
        await here.app.run_action("reload", here.app.screen)
        await until(here, lambda: here.app.asking)
        before = here.text
        await asyncio.sleep(0.2)
        await here.pilot.pause()
        assert here.text == before
        server.ready.set()


async def test_an_answer_that_comes_while_the_app_closes(server, terminal):
    async with terminal(server.url) as here:
        app = here.app

    async def late() -> str:
        return "Nobody is there to see it"

    # What comes after it would look for widgets that are gone
    with pytest.raises(asyncio.CancelledError):
        await app.ask(late)
    # What was changed was changed
    assert await app.change(late) == "Nobody is there to see it"


def test_the_light_has_a_long_tail():
    assert motion.glow(10, 10, 5) == 1
    assert 0 < motion.glow(6, 10, 5) < motion.glow(9, 10, 5)
    assert motion.glow(4, 10, 5) == 0
    assert motion.glow(13, 10, 5) == 0


def test_a_text_with_a_light_is_the_same_text():
    colors = Gradient.from_colors(Color.parse("#000000"), Color.parse("#ffffff"))
    assert motion.lit("dspace", 2, 3, Color.parse("#111111"), colors).plain == "dspace"


def test_every_line_of_the_shape_fits():
    assert all(0 < part < 1 for line in Skeleton.LINES for part in line)
