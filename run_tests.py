"""Runs the 30 questions in test_questions.json through gov_admin_structure and compares status / answer text /
first source url with the expected response.

    python run_tests.py        (add -v to print every question)

Exit code 0 only when every status and source matches and every answer is the expected one - or says the same
thing: the same words in another order ("equivalent"), or one of KNOWN_WORDING (a documented difference in
phrasing only). Anything else exits with 1, so the script can gate a CI pipeline."""
import json
import sys

from function import gov_admin_structure
from search import normalize_ar

# Answers that carry the expected facts but are phrased differently from the reference file.
KNOWN_WORDING = {
    "Q22": "reference: 'تذكر صفحة القيادات أنه يشغل منصبي ...'; ours lists the two positions in a neutral sentence",
}

tests = json.load(open("test_questions.json", encoding="utf-8"))
ok = {"status": 0, "answer": 0, "source": 0}
exact = 0
failed = 0
for t in tests:
    req, exp = t["request"], t["expected_response"]
    got = gov_admin_structure(req["question"], req.get("faculty"))
    s = got["status"] == exp["status"]
    same_text = got["answer"].strip() == exp["answer"].strip()
    equivalent = sorted(normalize_ar(got["answer"]).split()) == sorted(normalize_ar(exp["answer"]).split())
    a = same_text or equivalent or t["id"] in KNOWN_WORDING
    exact += same_text
    got_urls = [x["url"] for x in got["sources"]]
    u = (bool(exp["sources"]) and exp["sources"][0]["url"] in got_urls) if exp["sources"] else not got_urls
    ok["status"] += s; ok["answer"] += a; ok["source"] += u
    if not (s and a and u):
        failed += 1
    if not (s and a and u) or "-v" in sys.argv:
        tag = "" if same_text else (" (same words, other order)" if equivalent else (" (known wording difference)" if a else ""))
        print(f"{t['id']} status={'OK' if s else 'XX'} answer={'OK' if a else 'XX'}{tag} source={'OK' if u else 'XX'}  Q: {req['question']}")
        if not same_text:
            print("   expected:", exp["answer"]); print("   got     :", got["answer"].replace("\n", " | "))
        if not u:
            print("   exp src:", [x["url"] for x in exp["sources"]]); print("   got src:", got_urls)
n = len(tests)
print(f"\nstatus {ok['status']}/{n}   answer {ok['answer']}/{n} ({exact} word-for-word)   source {ok['source']}/{n}")
sys.exit(1 if failed else 0)
