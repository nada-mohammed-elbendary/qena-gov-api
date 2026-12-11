"""Rebuild the dataset from the reviewed evidence. Run from the project folder."""
import json
from pathlib import Path

import pandas as pd


def read_table(name):
    return pd.read_csv(Path("inputs") / name, dtype=str, keep_default_na=False)


def save(table, filename):
    table.to_csv(filename, index=False, encoding="utf-8-sig", lineterminator="\n")


labels = json.loads(Path("inputs/labels.json").read_text(encoding="utf-8"))
roles = pd.DataFrame(labels["roles"])
review = read_table("review.csv")
faculties = read_table("faculties.csv")
sources = read_table("sources.csv")

if not review.role.isin(roles.code).all():
    raise ValueError("Check role codes in inputs/review.csv.")
if not review.decision.isin(["hold", "named", "not_published", "department_only"]).all():
    raise ValueError("Check review decisions in inputs/review.csv.")
if not review.source_url.isin(sources.source_url).all():
    raise ValueError("Add the official source to inputs/sources.csv first.")
if not faculties.directory_url.isin(sources.source_url).all():
    raise ValueError("Add all faculty directory_url values to inputs/sources.csv first.")

records = review[review.decision != "hold"].merge(roles, left_on="role", right_on="code", validate="many_to_one")
names = []
for row in records.itertuples():
    if row.decision == "named":
        if not row.name_as_published or row.name_as_published not in row.excerpt:
            raise ValueError("The selected name must appear in the excerpt. Check " + row.source_url)
        names.append(row.approved_spelling or row.name_as_published.strip())
    elif row.decision == "department_only":
        names.append("-")
    else:
        names.append(labels["unavailable"])
records["name"] = names

# Once a role is documented, its department no longer needs an extra directory-only row.
unit = ["college", "department"]
documented = records.loc[records.decision != "department_only", unit].drop_duplicates()
records = records.merge(documented.assign(has_role=True), on=unit, how="left")
records = records[(records.decision != "department_only") | records.has_role.isna()]

columns = ["level", "college", "department", "position", "title", "name", "source_url", "scraped_at"]
data = records[columns].drop_duplicates()
if (data == "").any().any() or set(data.college) - {"-"} != set(faculties.college):
    raise ValueError("Check the required fields and the faculty directory.")
pd.to_datetime(data.scraped_at, format="%Y-%m-%d", errors="raise")

# Check for duplicate roles within the same unit.
dup_roles = data.groupby(["college", "department", "position", "title"]).size()
dup_roles = dup_roles[dup_roles > 1]
if not dup_roles.empty:
    print(f"Warning: {len(dup_roles)} unit/title combinations have multiple rows.")

# Verify test_questions.json source URLs remain present in gov_data.csv if the file exists.
tq_path = Path("test_questions.json")
if tq_path.exists():
    tq = json.loads(tq_path.read_text(encoding="utf-8"))
    gov_urls = set(data.source_url)
    missing_tq = [
        (q["id"], s["url"])
        for q in tq
        for s in q.get("expected_response", {}).get("sources", [])
        if s.get("url") and s["url"] not in gov_urls
    ]
    if missing_tq:
        raise ValueError(f"test_questions.json references source_url(s) missing from gov_data.csv: {missing_tq}")

coverage = []
expected = roles[roles.coverage_label != ""]
for school in faculties.itertuples():
    local = records[records.college == school.college]
    offices = local[local.role.isin(expected.code)]
    missing = expected[~expected.code.isin(offices.role)]
    departments = local[local.department != "-"]
    named = set(departments.loc[departments.decision == "named", "department"])
    unpublished = set(departments.loc[departments.decision == "not_published", "department"]) - named
    total = departments.department.nunique()
    coverage.append(dict(college=school.college, directory_url=school.directory_url,
                         named_college_roles=len(offices[offices.decision == "named"].drop_duplicates(columns)),
                         unpublished_college_roles=" | ".join(offices.loc[offices.decision == "not_published", "title"].unique()) or "-",
                         unresolved_college_roles=" | ".join(missing.coverage_label) or "-",
                         departments=total, named=len(named), not_published=len(unpublished),
                         directory_only=total - len(named) - len(unpublished)))

save(data, "gov_data.csv")
save(data[data.college == labels["sample_faculty"]].head(10), "gov_sample_10.csv")
save(pd.DataFrame(coverage), "coverage.csv")
hold_count = int((review.decision == "hold").sum())
print(f"Built {len(data)} records for {len(faculties)} faculties ({hold_count} review rows on hold).")
