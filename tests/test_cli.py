from importlib.metadata import version

import pytest

from dspace_tui import cli


def test_version(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    assert capsys.readouterr().out.strip() == f"dspace-tui {version('dspace-tui')}"


def test_opens_the_server(monkeypatch):
    opened = []
    monkeypatch.setattr(cli.DSpaceTui, "run", lambda app: opened.append(app.server))
    cli.main(["https://demo.dspace.org/server"])
    assert opened == ["https://demo.dspace.org/server"]
