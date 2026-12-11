"""Data-driven regression test: one question is generated for EVERY record of gov_data.csv and the answer must
contain the recorded holder (or the 'not published' wording), the right status and a source.
Run: python test_generated.py   (exit code 1 if anything fails; use -v to list the failures)"""
import sys

import pandas as pd

from function import gov_admin_structure as g
from search import DATA_PATH, MISSING, NOT_APPLICABLE

def area_phrase(title):
    """The topic words a user would naturally type for a vice-dean / vice-president title."""
    if "تعليم" in title:
        return "للتعليم والطلاب"
    if "دراسات" in title:
        return "للدراسات العليا والبحوث"
    return "لخدمة المجتمع وتنمية البيئة"


def questions(r):
    """(question, faculty-argument) pairs that must find this record."""
    lv, pos, title, col, dept = r["level"], r["position"], r["title"], r["college"], r["department"]
    if lv == "جامعة":
        if pos == "رئيس الجامعة":
            return [("مين رئيس جامعة قنا؟", None)]
        if pos == "أمين عام الجامعة":
            return [("مين أمين عام الجامعة؟", None)]
        return [(f"مين نائب رئيس الجامعة {area_phrase(title)}؟", None)]
    if lv == "كلية":
        if pos == "عميد كلية":
            return [(f"مين {title}؟", None), ("مين عميد الكلية؟", col)]
        if pos == "أمين كلية":
            return [(f"مين {title}؟", None)]
        if pos == "وكيل كلية":
            return [(f"مين وكيل {col} {area_phrase(title)}؟", None),
                    (f"مين وكيل الكلية {area_phrase(title)}؟", col)]
    if lv == "قسم" and pos in ("رئيس قسم", "مشرف قسم"):
        who = pos.split()[0]
        return [(f"مين {who} {dept} في {col}؟", None), (f"مين يرأس {dept}؟", col)]
    return []


def main(verbose=False):
    df = pd.read_csv(DATA_PATH, encoding="utf-8-sig", dtype=str).fillna(NOT_APPLICABLE)
    bad, total = [], 0
    for _, r in df.iterrows():
        for q, fac in questions(r):
            total += 1
            res = g(q, fac)
            want_status = "not_published" if r["name"] == MISSING else "answered"
            ok = res["status"] == want_status
            if r["name"] != MISSING:
                ok = ok and r["name"] in res["answer"]
            ok = ok and bool(res["sources"])
            if not ok:
                bad.append((q, fac, r["name"], res["status"], res["answer"][:120]))
    print(f"{total - len(bad)}/{total} generated questions answered correctly")
    if bad and verbose:
        for b in bad:
            print("FAIL", b)
    return len(bad)


if __name__ == "__main__":
    sys.exit(1 if main("-v" in sys.argv) else 0)
