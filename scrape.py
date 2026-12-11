import json
import re
from datetime import date
from io import BytesIO
from pathlib import Path
from time import sleep
from urllib.parse import urldefrag

import pandas as pd
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )
}


def build_session():
    session = requests.Session()
    session.headers.update(HEADERS)
    retry = Retry(
        total=3,
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def read_html(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    content = soup.find(class_="entry-content") or soup.find(class_="single_post_div")
    content = content or soup.find("main") or soup.body
    if content is None:
        return []

    lines = []
    for element in content.find_all(["h1", "h2", "h3", "h4", "p", "li", "tr"]):
        if element.find_parent(["tr", "nav", "header", "footer"]):
            continue
        if element.name == "tr":
            cells = [cell.get_text(" ", strip=True) for cell in element.find_all(["th", "td"])]
            row_text = " | ".join(c for c in cells if c)
            if row_text:
                lines.append(row_text)
        else:
            text = element.get_text(" ", strip=True)
            if text:
                lines.append(text)

    # Fallback for div/span-based layouts (e.g., Elementor/page-builder cards)
    if not lines:
        for nav_tag in content.find_all(["nav", "header", "footer"]):
            nav_tag.decompose()
        lines = [line.strip() for line in content.get_text("\n", strip=True).splitlines() if line.strip()]

    return lines


def read_pdf(data, page_link):
    pdf = PdfReader(BytesIO(data))
    pages = pdf.pages
    match = re.search(r"(?:^|&)page=(\d+)", page_link)
    if match:
        page_number = int(match.group(1))
        if not (1 <= page_number <= len(pdf.pages)):
            raise ValueError(f"Requested page {page_number} out of range (1..{len(pdf.pages)})")
        pages = [pdf.pages[page_number - 1]]
    return [line for page in pages for line in (page.extract_text() or "").splitlines()]


def suggest_fields(line, role_words):
    cells = line.split(" | ")
    if len(cells) != 2:
        return "", ""
    left, right = cells
    left_is_role = any(word in left for word in role_words)
    right_is_role = any(word in right for word in role_words)
    if left_is_role and not right_is_role:
        return right, left
    if right_is_role and not left_is_role:
        return left, right
    return "", ""


def diff_raw(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """Lines that appeared / disappeared between two scrapes (compared per source page).
    A leadership change on the website shows up here, so the reviewer knows which rows of
    inputs/review.csv to re-check."""
    cols = ["source_url", "text"]
    o = old[cols].drop_duplicates()
    n = new[cols].drop_duplicates()
    both = o.merge(n, on=cols, how="outer", indicator=True)
    # a page that failed to download this time is not "all lines removed"
    gone_pages = set(o["source_url"]) - set(n["source_url"])
    both = both[~((both["_merge"] == "left_only") & both["source_url"].isin(gone_pages))]
    changed = both[both["_merge"] != "both"].copy()
    changed["change"] = changed["_merge"].map({"right_only": "added", "left_only": "removed"})
    college = pd.concat([old, new]).drop_duplicates("source_url").set_index("source_url")["college"]
    changed["college"] = changed["source_url"].map(college)
    return changed[["change", "college", "text", "source_url"]].sort_values(["college", "source_url", "change"])


def main():
    # Read the approved sources for all faculties.
    sources = pd.read_csv("inputs/sources.csv").drop_duplicates(subset="source_url")
    session = build_session()
    rows = []
    issues = []
    scraped_at = date.today().isoformat()

    for source in sources.itertuples(index=False):
        url, page_link = urldefrag(source.source_url)
        try:
            response = session.get(url, timeout=20)
            response.raise_for_status()
            is_pdf = response.content.startswith(b"%PDF")
            if is_pdf:
                lines = read_pdf(response.content, page_link)
            else:
                lines = read_html(response.content)

            lines = [" ".join(line.split()) for line in lines if line.strip()]
            for line in lines:
                rows.append([source.college, line, source.source_url, scraped_at])
            if not lines:
                reason = "No text extracted (possible scanned PDF)" if is_pdf else "No text extracted (HTML)"
                issues.append([source.source_url, reason])
        except Exception as error:
            issues.append([source.source_url, str(error)])

        sleep(0.5)

    raw = pd.DataFrame(rows, columns=["college", "text", "source_url", "scraped_at"])
    role_words = json.loads(Path("inputs/labels.json").read_text(encoding="utf-8"))["role_words"]
    suggestions = [suggest_fields(line, role_words) for line in raw.text]
    raw["suggested_name"] = [name for name, title in suggestions]
    raw["suggested_title"] = [title for name, title in suggestions]
    raw = raw.drop_duplicates()
    if Path("raw_data.csv").exists() and len(raw):
        changes = diff_raw(pd.read_csv("raw_data.csv", encoding="utf-8-sig", dtype=str, keep_default_na=False), raw)
        changes.to_csv("scrape_changes.csv", index=False, encoding="utf-8-sig", lineterminator="\n")
        print(f"{len(changes)} changed line(s) since the previous scrape -> scrape_changes.csv")
    raw.to_csv("raw_data.csv", index=False, encoding="utf-8-sig", lineterminator="\n")
    log = pd.DataFrame(issues, columns=["source_url", "issue"])
    log.to_csv("scrape_issues.csv", index=False, encoding="utf-8-sig", lineterminator="\n")
    print(f"Processed {len(sources)} sources. Check raw_data.csv and scrape_issues.csv.")


if __name__ == "__main__":
    main()
