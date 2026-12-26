import check_tag
import pytest


def test_accepts_the_version_with_a_v():
    assert check_tag.problem("v0.1.0", "0.1.0") is None


@pytest.mark.parametrize("tag", ["v0.2.0", "0.1.0", "v0.1.0-rc1", "main"])
def test_refuses_anything_else(tag):
    assert "should be v0.1.0" in check_tag.problem(tag, "0.1.0")


def test_reads_the_version_of_the_project(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["check_tag.py", "v999"])
    assert check_tag.main() == 1
    assert "::error::The tag is v999" in capsys.readouterr().out
