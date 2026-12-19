"""report-stats: command-line handling (the report itself needs the full DB)."""

import pytest

from hgtd_tools import data, util
from hgtd_tools.app.scripts import report_stats


class _Stop(Exception):
    pass


def run(monkeypatch, *argv):
    monkeypatch.setattr("sys.argv", ["report-stats", *argv])
    return report_stats.main()


@pytest.mark.parametrize("value", ["Module,Hybrid", "all", "Public", ""])
def test_unknown_category_set_is_a_usage_error(monkeypatch, capsys, value):
    """Regression: any other value crashed with UnboundLocalError after the DB setup."""
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, "--categories", value)
    assert exc.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv,expected",
    [([], data.all_cats), (["--categories", "public"], data.public_cats),
     (["--categories", "test"], data.test_cats)],
)  # fmt: skip
def test_category_sets(monkeypatch, tmp_path, argv, expected):
    """The chosen set decides which parts tables are read; stop at the first read."""
    read = []

    def stop(kind, *args, **kwargs):
        read.append(kind)
        raise _Stop

    monkeypatch.setattr(util, "get_relevant_parts", stop)
    monkeypatch.chdir(tmp_path)  # the script cleans up output files in the working directory
    with pytest.raises(_Stop):
        run(monkeypatch, *argv)
    assert read == [expected[0]]
