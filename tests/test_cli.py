"""Exercise the installed CLI without contacting INSPIRE."""

import shutil
import subprocess
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from urllib.error import URLError

import pytest
from click.testing import CliRunner

from ads2inspire.cli import ads2inspire

DATA = Path(__file__).parent / "data"
PAPER = Path("paper.tex")
REFS = Path("refs.bib")
ADS = Path("ads.bib")
OLD = "2020Test..123..456A"
NEW = "@misc{Author:2020abc,\n  title = {New reference}\n}\n"
LOCAL = "@misc{Writer:2021xyz,\n  title = {Local reference}\n}\n"
MISSING = "@misc{Reader:2022def,\n  title = {Missing reference}\n}\n"
DIVIDER = "\n" + ("%" * 60 + "\n") * 2 + "\n"


@pytest.fixture(autouse=True)
def project(tmp_path, monkeypatch):
    """Copy the input files and serve only the expected INSPIRE requests."""
    monkeypatch.chdir(tmp_path)
    for path in (PAPER, REFS, ADS):
        shutil.copy(DATA / path, path)
    Path("paper.aux").write_text(
        "\\citation{2020Test..123..456A,local}\n\\bibdata{refs,ads}\n"
    )
    responses = {
        "doi/10.1234/example?format=bibtex": NEW,
        "arxiv/2101.00001?format=bibtex": LOCAL,
        "literature/?format=bibtex&q=texkey:Reader:2022def": MISSING,
    }

    def urlopen(url):
        key = url.removeprefix("https://inspirehep.net/api/")
        return BytesIO(responses.pop(key).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)


def run_cli(*args):
    result = CliRunner().invoke(ads2inspire, args, catch_exceptions=False)
    assert result.exit_code == 0, result.output


def test_append_and_backup():
    tex, refs, ads = PAPER.read_text(), REFS.read_text(), ADS.read_text()
    run_cli("--backup", "paper", "paper.tex")
    assert PAPER.read_text() == tex.replace(
        f"{{{OLD},local}}", "{Author:2020abc,local}"
    )
    assert REFS.read_text() == refs + DIVIDER + NEW + "\n"
    assert ADS.read_text() == ads
    assert Path("paper.bak.tex").read_text() == tex
    assert Path("refs.bak.bib").read_text() == refs
    assert not Path("ads.bak.bib").exists()


def test_replace_in_each_bibliography():
    tex = PAPER.read_text()
    run_cli("--filter-type", "all", "--replace-entries", "paper.aux", "paper.tex")
    assert PAPER.read_text() == tex.replace(
        f"{{{OLD},local}}", "{Author:2020abc,Writer:2021xyz}"
    )
    assert REFS.read_text() == LOCAL
    assert ADS.read_text() == "% Preserve this note.\n" + NEW + "% End of file.\n"
    assert not list(Path.cwd().glob("*.bak.*"))


@pytest.mark.parametrize("options", [[], ["--replace-entries"]])
def test_reuse_existing_entry(options):
    refs = REFS.read_text() + NEW
    REFS.write_text(refs)
    run_cli(*options, "paper.aux", "paper.tex")
    assert "{Author:2020abc,local}" in PAPER.read_text()
    assert REFS.read_text() == refs
    if options:
        assert ADS.read_text() == "% Preserve this note.\n% End of file.\n"
    else:
        assert ADS.read_text() == (DATA / ADS).read_text()


@pytest.mark.parametrize("options", [[], ["--replace-entries"]])
def test_fill_only_missing_inspire_keys(options):
    refs = REFS.read_text() + NEW
    REFS.write_text(refs)
    Path("paper.aux").write_text(
        "\\citation{Author:2020abc,Reader:2022def}\n\\bibdata{refs,ads}\n"
    )
    run_cli(*options, "--fill-missing", "paper.aux")
    assert REFS.read_text() == refs + DIVIDER + MISSING + "\n"


def test_failed_lookup_leaves_files_unchanged(monkeypatch):
    offline = Mock(side_effect=URLError("offline"))
    monkeypatch.setattr("urllib.request.urlopen", offline)
    monkeypatch.setattr("ads2inspire.sleep", lambda _: None)
    run_cli("paper.aux", "paper.tex")
    offline.assert_called_once()
    for path in (PAPER, REFS, ADS):
        assert path.read_text() == (DATA / path).read_text()


@pytest.mark.skipif(
    not (shutil.which("latex") and shutil.which("bibtex")),
    reason="requires LaTeX and BibTeX",
)
def test_latex_round_trip():
    latex = ["latex", "-no-shell-escape", "-halt-on-error", "paper.tex"]
    Path("paper.aux").unlink()
    subprocess.run(latex, check=True, timeout=30)
    run_cli("paper.aux", "paper.tex")
    subprocess.run(latex, check=True, timeout=30)
    subprocess.run(["bibtex", "paper"], check=True, timeout=30)
    subprocess.run(latex, check=True, timeout=30)
    subprocess.run(latex, check=True, timeout=30)
    bbl = Path("paper.bbl").read_text()
    assert r"\bibitem{Author:2020abc}" in bbl
    assert r"\bibitem{local}" in bbl
    assert OLD not in bbl
    assert "undefined citations" not in Path("paper.log").read_text()
