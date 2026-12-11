"""check_data.py - data-quality audit of gov_data.csv (+ coverage.csv).

    python check_data.py             # print a summary, write data_quality_report.csv
    python check_data.py --strict    # exit code 1 when a hard ERROR is found (used in CI)

ERROR   = the file is malformed (missing column / empty cell / bad date / duplicate row / bad name characters ...).
REVIEW  = suspicious but possibly correct; a human should confirm it against the official page:
          - a person holding a dean/vice-dean role AND chairing a department
          - a repeated word inside a name, or a very short name
          - several different holders recorded for the same title in the same unit
          - leadership taken from a news article instead of an official directory page
          - faculties whose dean / secretary / vice deans are still unresolved
INFO    = coverage numbers (how many department heads are not published).
"""
from __future__ import annotations

import re
import sys
from urllib.parse import unquote

import pandas as pd

from search import MISSING, NOT_APPLICABLE

COLUMNS = ["level", "college", "department", "position", "title", "name", "source_url", "scraped_at"]
VALID_LEVELS = {"جامعة", "كلية", "قسم"}


def _finding(severity, check, row=None, detail=""):
    r = row if row is not None else {}
    return {"severity": severity, "check": check, "college": r.get("college", ""), "department": r.get("department", ""),
            "title": r.get("title", ""), "name": r.get("name", ""), "detail": detail, "source_url": r.get("source_url", "")}


def is_news_source(url: str) -> bool:
    """Posts under /ar/ (news) rather than faculty pages, department pages, guides or PDFs."""
    u = unquote(url)
    return "/ar/" in u and "wp-content" not in u and not u.lower().endswith(".pdf")


def audit(df: pd.DataFrame, coverage: pd.DataFrame | None = None) -> list[dict]:
    out: list[dict] = []
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        return [_finding("ERROR", "missing_columns", detail=", ".join(missing))]

    # ---------------- hard errors
    for i, r in df.iterrows():
        row = r.to_dict()
        empty = [c for c in COLUMNS if str(row[c]).strip() == ""]
        if empty:
            out.append(_finding("ERROR", "empty_cell", row, "empty: " + ", ".join(empty)))
        if row["level"] not in VALID_LEVELS:
            out.append(_finding("ERROR", "bad_level", row, row["level"]))
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(row["scraped_at"])):
            out.append(_finding("ERROR", "bad_date", row, str(row["scraped_at"])))
        if not str(row["source_url"]).startswith(("https://", "http://")):
            out.append(_finding("ERROR", "bad_url", row, str(row["source_url"])))
        n = str(row["name"])
        if n not in (MISSING, NOT_APPLICABLE) and (re.search(r"[A-Za-z0-9()|\[\]@#]", n) or n != n.strip() or "  " in n):
            out.append(_finding("ERROR", "bad_name_characters", row, repr(n)))
    for i in df[df.duplicated(keep="first")].index:
        out.append(_finding("ERROR", "duplicate_row", df.loc[i].to_dict()))

    named = df[~df["name"].isin([MISSING, NOT_APPLICABLE])]

    # ---------------- items for human review
    for name, g in named.groupby("name"):
        chair = g[g["level"] == "قسم"]
        lead = g[(g["level"] == "كلية") & g["position"].isin(["عميد كلية", "وكيل كلية", "أمين كلية"])]
        if not chair.empty and not lead.empty:
            out.append(_finding("REVIEW", "person_in_two_roles", g.iloc[0].to_dict(),
                                " + ".join(f"{t} ({c})" for t, c in zip(g["title"], g["college"]))))
    for _, r in named.iterrows():
        words = r["name"].split()
        dup = [w for i, w in enumerate(words) if i and w == words[i - 1]]
        dup += [" ".join(words[i:i + 2]) for i in range(len(words) - 3) if words[i:i + 2] == words[i + 2:i + 4]]
        if dup:
            out.append(_finding("REVIEW", "repeated_word_in_name", r.to_dict(), "repeated: " + " ".join(dup)))
        if len(words) < 3:
            out.append(_finding("REVIEW", "short_name", r.to_dict(), "only %d word(s); compare with the official full name" % len(words)))
    same = named.groupby(["college", "department", "title"])["name"].nunique()
    for key, n in same[same > 1].items():
        out.append(_finding("REVIEW", "conflicting_holders", {"college": key[0], "department": key[1], "title": key[2]},
                            f"{n} different names for the same title"))
    for _, r in df[(df["level"] == "جامعة") & df["source_url"].map(is_news_source)].iterrows():
        out.append(_finding("REVIEW", "leadership_from_news", r.to_dict(),
                            "university leadership sourced from a news article; prefer the official leadership page"))

    # ---------------- coverage information
    dept = df[df["level"] == "قسم"]
    for college, g in dept.groupby("college"):
        pending = g[g["name"] == MISSING]
        if len(pending):
            out.append(_finding("INFO", "unpublished_department_heads", {"college": college},
                                f"{len(pending)} of {g['department'].nunique()} departments have no published head"))
    if coverage is not None:
        for _, r in coverage.iterrows():
            if str(r.get("unresolved_college_roles", "-")) not in ("-", "", "nan"):
                out.append(_finding("REVIEW", "unresolved_faculty_roles", {"college": r["college"]},
                                    "not found yet: " + str(r["unresolved_college_roles"])))
    news = df[df["source_url"].map(is_news_source)]
    out.append(_finding("INFO", "rows_from_news_articles", None,
                        f"{len(news)} of {len(df)} rows ({len(news) / len(df):.0%}) cite a news article"))
    return out


def main(argv: list[str]) -> int:
    df = pd.read_csv("gov_data.csv", encoding="utf-8-sig", dtype=str, keep_default_na=False)
    try:
        cov = pd.read_csv("coverage.csv", encoding="utf-8-sig", dtype=str, keep_default_na=False)
    except FileNotFoundError:
        cov = None
    findings = audit(df, cov)
    rep = pd.DataFrame(findings, columns=["severity", "check", "college", "department", "title", "name", "detail", "source_url"])
    rep.to_csv("data_quality_report.csv", index=False, encoding="utf-8-sig", lineterminator="\n")
    print(f"{len(df)} records checked -> data_quality_report.csv")
    print(rep.groupby(["severity", "check"]).size().to_string())
    errors = int((rep["severity"] == "ERROR").sum())
    print(f"\n{errors} error(s), {int((rep['severity'] == 'REVIEW').sum())} item(s) for human review")
    return 1 if errors and "--strict" in argv else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
