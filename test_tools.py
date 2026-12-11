"""pytest: the data-team tools (check_data.py, scrape.diff_raw, build.py reproducibility)."""
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

HERE = Path(__file__).parent


def test_check_data_finds_problems():
    from check_data import audit
    df = pd.DataFrame([
        dict(level="كلية", college="كلية أ", department="-", position="عميد كلية", title="عميد كلية أ", name="سامي علي علي حسن",
             source_url="https://x.edu/ar/post/", scraped_at="2026-12-04"),
        dict(level="قسم", college="كلية أ", department="قسم ب", position="رئيس قسم", title="رئيس قسم ب", name="سامي علي علي حسن",
             source_url="https://x.edu/dept/", scraped_at="2026-12-04"),
        dict(level="قسم", college="كلية أ", department="قسم ج", position="رئيس قسم", title="رئيس قسم ج", name="Bad Name 1",
             source_url="ftp://x", scraped_at="04/12/2026"),
    ])
    checks = {(f["severity"], f["check"]) for f in audit(df)}
    assert ("ERROR", "bad_name_characters") in checks
    assert ("ERROR", "bad_date") in checks
    assert ("ERROR", "bad_url") in checks
    assert ("REVIEW", "person_in_two_roles") in checks
    assert ("REVIEW", "repeated_word_in_name") in checks


def test_shipped_dataset_has_no_hard_errors():
    from check_data import audit
    df = pd.read_csv(HERE / "gov_data.csv", encoding="utf-8-sig", dtype=str, keep_default_na=False)
    assert [f for f in audit(df) if f["severity"] == "ERROR"] == []


def test_diff_raw_reports_added_removed_and_ignores_failed_pages():
    pytest.importorskip("bs4")                      # scrape.py needs the data-team packages
    from scrape import diff_raw
    old = pd.DataFrame({"college": ["كلية أ", "كلية أ", "كلية ب"], "text": ["عميد | س", "وكيل | ص", "عميد | ع"],
                        "source_url": ["u1", "u1", "u2"]})
    new = pd.DataFrame({"college": ["كلية أ", "كلية أ"], "text": ["عميد | جديد", "وكيل | ص"], "source_url": ["u1", "u1"]})
    d = diff_raw(old, new)
    assert set(zip(d["change"], d["text"])) == {("added", "عميد | جديد"), ("removed", "عميد | س")}
    assert "u2" not in set(d["source_url"])         # u2 was not downloaded this time: not reported as removed


def test_build_is_reproducible(tmp_path):
    """build.py must regenerate exactly the committed gov_data.csv / coverage.csv / gov_sample_10.csv."""
    import shutil
    work = tmp_path / "w"
    shutil.copytree(HERE, work, ignore=shutil.ignore_patterns("__pycache__", ".cache", ".pytest_cache"))
    subprocess.run([sys.executable, "build.py"], cwd=work, check=True, capture_output=True)
    for f in ("gov_data.csv", "coverage.csv", "gov_sample_10.csv"):
        assert (work / f).read_bytes() == (HERE / f).read_bytes(), f
