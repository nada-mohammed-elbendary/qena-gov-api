"""function.py - gov_admin_structure(question, faculty=None)

Input : question (str, required) and faculty (str, optional, known from an earlier message)
Output: {"status": "answered" | "needs_clarification" | "not_published" | "not_found",
         "answer": "<Arabic text ready to display>",
         "sources": [{"url": "...", "retrieved_at": "YYYY-MM-DD"}]}

How it works
------------
1. The question is parsed into: faculty, department, role (dean, vice dean, ...), topic area
   (students / postgraduate / community) and a person name, using the lists that exist in
   gov_data.csv itself (no hard-coded names).
2. The parsed filters select candidate rows; when several rows remain, the hybrid search
   (BM25 + vectors, search.py) ranks them against the question.
3. If nothing could be parsed, the hybrid search over all rows is used as a guarded fallback.
4. The status is derived from the data: a row whose name is "غير متاح" -> not_published,
   no row -> not_found, a faculty-level question without a faculty -> needs_clarification.
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Optional

import pandas as pd

from search import MISSING, NOT_APPLICABLE, _strip_prefix, get_searcher, normalize_ar

ASK_FACULTY = "ما اسم الكلية التي تقصدها؟"
EXPLICIT_ALIASES = {      # short forms people write after "كلية" (used only in the "كلية X" pattern)
    "كلية العلوم": ["علوم"], "كلية الآداب": ["اداب", "آداب"], "كلية الآثار": ["اثار", "آثار"],
    "كلية الطب": ["طب", "طب بشري"], "كلية الطب البيطري": ["بيطري", "طب بيطري"],
    "كلية طب الفم والأسنان": ["اسنان", "طب اسنان", "طب الاسنان", "طب الفم", "فم واسنان", "فم وأسنان"],
    "كلية علوم الرياضة": ["رياضه", "رياضة", "تربيه رياضيه", "تربية رياضية", "علوم رياضه"],
    "كلية الحاسبات والمعلومات": ["حاسب", "حاسبات", "كمبيوتر", "حاسب الي", "حاسبات ومعلومات"],
    "كلية التربية النوعية": ["نوعيه", "تربيه نوعيه"],
    "كلية الإعلام وتكنولوجيا الاتصال": ["اعلام", "إعلام"],
    "كلية العلاج الطبيعي": ["علاج طبيعي", "طبيعي"],
}
NO_ANSWER_TAIL = "غير منشور في المصدر الرسمي الذي تمت مراجعته."

# ------------------------------------------------------------------ lookups
_ctx: dict = {}


def _context() -> dict:
    """Lists taken from the data (built once)."""
    if _ctx:
        return _ctx
    s = get_searcher()
    df = s.df
    colleges: dict[str, str] = {}            # key (no 'كلية') -> official name
    for c in df["college"].unique():
        if c != NOT_APPLICABLE:
            colleges[re.sub(r"^كليه ", "", normalize_ar(c))] = c
    for key, official in list(colleges.items()):          # short alias: "الحاسبات" for "الحاسبات والمعلومات"
        short = re.split(r"\s+(?=و)", key)[0]
        if short != key and len(short) > 4 and short not in colleges:
            colleges[short] = official
    for key, official in list(colleges.items()):          # aliases without the leading "ال": "حاسبات" for "الحاسبات"
        first = re.sub(r"^ال(?=\S{2})", "", key)                                   # "تربيه النوعيه"
        every = " ".join(re.sub(r"^ال(?=\S{2})", "", w) for w in key.split())     # "تربيه نوعيه"
        for bare in (first, every):
            if bare != key and len(bare) > 4 and bare not in colleges:
                colleges[bare] = official
    depts: dict[str, dict] = {}              # key (no 'قسم') -> {"name":..., "colleges": set}
    for _, r in df[df["level"] == "قسم"].iterrows():
        key = re.sub(r"^قسم ", "", normalize_ar(r["department"]))
        depts.setdefault(key, {"name": r["department"], "colleges": set()})["colleges"].add(r["college"])
    names = {}
    for n in df["name"].unique():
        k = normalize_ar(n)
        if n not in (MISSING, NOT_APPLICABLE) and len(k.split()) >= 2:
            names[k] = n
    official_names = set(df["college"])
    explicit = dict(colleges)
    for official, shorts in EXPLICIT_ALIASES.items():
        if official in official_names:
            for sh in shorts:
                explicit.setdefault(normalize_ar(sh), official)
    name_toks = [(n, normalize_ar(n).split()) for n in df["name"].unique() if n not in (MISSING, NOT_APPLICABLE)]
    _ctx.update(df=df, searcher=s, colleges=colleges, explicit=explicit, depts=depts, names=names,
                name_toks=name_toks, faculty_sources=_faculty_sources(df))
    return _ctx


def _faculty_sources(df: pd.DataFrame) -> list[dict]:
    """Source for 'list of faculties' answers: the official directory page (coverage.csv) if available."""
    when = str(df["scraped_at"].max())
    try:
        cov = pd.read_csv(Path(__file__).parent / "coverage.csv", encoding="utf-8-sig")
        urls = list(dict.fromkeys(cov["directory_url"].dropna()))
        if urls:
            return [{"url": u, "retrieved_at": when} for u in urls]
    except Exception:
        pass
    return _src(df[df["level"] == "كلية"].drop_duplicates("college"))


def _find_longest(text: str, keys, pattern: str = "{k}") -> tuple[Optional[str], str]:
    """Find the longest key inside text (token boundaries). Returns (key, text-with-span-masked)."""
    for k in sorted(keys, key=len, reverse=True):
        m = re.search(r"(?<!\S)" + pattern.replace("{k}", re.escape(k)) + r"(?!\S)", text)
        if m:
            return k, text[:m.start()] + " " * (m.end() - m.start()) + text[m.end():]
    return None, text


def _resolve_college(text: str, ctx: dict) -> tuple[Optional[str], str]:
    """Explicit 'كلية X' first, then a bare faculty name. Returns (official name, masked text)."""
    k, masked = _find_longest(text, ctx["explicit"].keys(), r"\S{0,2}كليه\s+{k}")
    if k:
        return ctx["explicit"][k], masked
    keys = ctx["colleges"].keys()
    k, masked = _find_longest(text, keys, r"\S{0,2}{k}")
    if k:
        return ctx["colleges"][k], masked
    return None, text


def _resolve_faculty_param(faculty: Optional[str], ctx: dict) -> tuple[Optional[str], bool]:
    """(official name or None, was_given_but_unrecognized)"""
    if not faculty or not faculty.strip():
        return None, False
    f = normalize_ar(faculty)
    c, _ = _resolve_college(f, ctx)
    if not c:
        c, _ = _resolve_college("كليه " + re.sub(r"^كليه ", "", f), ctx)
    if not c:
        key = re.sub(r"^كليه ", "", f)
        close = difflib.get_close_matches(key, list(ctx["colleges"]), n=1, cutoff=0.8)
        c = ctx["colleges"][close[0]] if close else None
    return c, c is None


# ------------------------------------------------------------------ role detection
AREAS = {
    "edu": ({normalize_ar(w) for w in ("طلاب", "طلبة", "تعليم", "طالب")}, [normalize_ar("تعليم")]),
    "pg": ({normalize_ar(w) for w in ("دراسات", "عليا", "بحوث", "بحث")}, [normalize_ar("دراسات عليا"), normalize_ar("بحوث")]),
    "env": ({normalize_ar(w) for w in ("بيئة", "مجتمع", "خدمة")}, [normalize_ar("خدمة مجتمع"), normalize_ar("بيئة")]),
}
DEPT_CUES = {normalize_ar(w) for w in ("قسم", "اقسام", "يرأس", "يترأس", "ترأس", "مشرف", "قائم", "مسؤول", "المسؤول")}
N = normalize_ar


def _detect_roles(toks: list[str]) -> list[str]:
    # "أمين عام كلية X" is a faculty secretary, "أمين عام الجامعة" the university's
    college_sec = any(a == "امين" and b == "عام" and c == "كليه" for a, b, c in zip(toks, toks[1:], toks[2:]))
    toks = toks + [t[1:] for t in toks if t.startswith("و") and len(t) > 3]   # "ووكلاء" -> "وكلاء"
    ts = set(toks)
    bigrams = set(zip(toks, toks[1:]))
    roles = []
    if ("امين", "عام") in bigrams and not college_sec:
        roles.append("secretary_general")
    if ts & {normalize_ar("نائب"), normalize_ar("نيابة"), normalize_ar("نواب"), "نوابه", "نائبه", "نوابها"}:
        roles.append("university_deputy")
    elif (normalize_ar("رئيس"), "جامعه") in bigrams or (normalize_ar("رئاسة"), "جامعه") in bigrams:
        roles.append("president")
    if ts & {"وكيل", "وكاله", "وكلاء", "وكيله", "وكيلها", "وكيلهم", "وكلائها", "وكلاءها"}:
        roles.append("vice_dean")
    if ts & {"عميد", "عماده", "عميده", "عميدها", "عميدهم"}:
        roles.append("dean")
    if ts & {"امين", "امينها", "امينه"} and "secretary_general" not in roles:
        roles.append("college_secretary")
    return roles


AREA_LABEL = {"edu": "لشئون التعليم والطلاب", "pg": "لشئون الدراسات العليا والبحوث",
              "env": "لشئون خدمة المجتمع وتنمية البيئة"}


def _detect_areas(toks: list[str]) -> list[str]:
    ts = set(toks)
    return [a for a, (words, _) in AREAS.items() if ts & words]


def _title_has_area(title: str, area: str) -> bool:
    t = " ".join(_strip_prefix(w) for w in normalize_ar(title).split())
    return any(p in t for p in AREAS[area][1])


# ------------------------------------------------------------------ answer building
def _src(rows: pd.DataFrame) -> list[dict]:
    seen, out = set(), []
    for _, r in rows.iterrows():
        if r["source_url"] in seen or r["source_url"] == NOT_APPLICABLE:
            continue
        seen.add(r["source_url"])
        out.append({"url": r["source_url"], "retrieved_at": r["scraped_at"]})
    return out


def _named_line(r: pd.Series) -> str:
    tail = f"؛ {r['college']}" if r["level"] == "قسم" else ""
    return f"{r['title']} — {r['name']}{tail}."


def _answer_rows(rows: pd.DataFrame, desc: str, q_has_current: bool) -> dict:
    """Turn the selected rows into a response (answered / not_published / not_found)."""
    real = rows[rows["title"] != NOT_APPLICABLE]
    if real.empty:
        return _not_found(desc, q_has_current)
    named = real[real["name"] != MISSING]
    hidden = real[real["name"] == MISSING]
    if named.empty:
        h = hidden.iloc[0]
        return {"status": "not_published",
                "answer": f"اسم شاغل منصب {h['title']} {NO_ANSWER_TAIL}",
                "sources": _src(hidden.iloc[:1])}
    lines = [_named_line(r) for _, r in named.iterrows()]
    lines += [f"اسم شاغل منصب {r['title']} {NO_ANSWER_TAIL}" for _, r in hidden.iterrows()]
    return {"status": "answered", "answer": "\n".join(lines),
            "sources": _src(pd.concat([named, hidden]))}


def _not_found(desc: str, q_has_current: bool = False) -> dict:
    cur = " الحالي" if q_has_current else ""
    return {"status": "not_found",
            "answer": f"لم نجد في البيانات المجمعة اسمًا موثقًا ل{desc}{cur}.",
            "sources": []}


def _clarify(msg: str = ASK_FACULTY) -> dict:
    return {"status": "needs_clarification", "answer": msg, "sources": []}


ROLE_POSITION = {
    "president": "رئيس الجامعة", "university_deputy": "نائب رئيس الجامعة",
    "secretary_general": "أمين عام الجامعة", "dean": "عميد كلية",
    "vice_dean": "وكيل كلية", "college_secretary": "أمين كلية",
}
ROLE_DESC = {
    "president": "رئيس الجامعة", "university_deputy": "نائب رئيس الجامعة",
    "secretary_general": "أمين عام الجامعة", "dean": "عميد {c}",
    "vice_dean": "وكيل {c}", "college_secretary": "أمين {c}",
}


# ------------------------------------------------------------------ scope parsing (faculty / department)
def _fuzzy_after(nq: str, anchor: str, keys, cutoff: float) -> tuple[Optional[str], str]:
    """Typo-tolerant match of the 1-4 words that follow `anchor` (كلية / قسم) against `keys`."""
    toks, keys = nq.split(), list(keys)
    best = None
    for i, t in enumerate(toks):
        if not re.fullmatch(r"[بلوف]?" + anchor, t):
            continue
        for n in (1, 2, 3, 4):
            words = toks[i + 1:i + 1 + n]
            if len(words) < n:
                break
            cand = " ".join(words)
            m = difflib.get_close_matches(cand, keys, n=1, cutoff=cutoff)
            if m:
                r = difflib.SequenceMatcher(None, cand, m[0]).ratio()
                if not best or r > best[0] or (r == best[0] and n > best[1]):
                    best = (r, n, m[0], i)
    if not best:
        return None, nq
    _, n, key, i = best
    for j in range(i, i + n + 1):
        toks[j] = ""
    return key, " ".join(toks)


def _parse_scope(nq: str, toks: list[str], ctx: dict):
    """Faculty and department named inside one question.
    Returns (college, masked_text, dept_key, dept_colleges, dept_name)."""
    college = None
    keys = ctx["explicit"].keys()
    k, masked = _find_longest(nq, keys, r"\S{0,2}كليه\s+{k}")
    if k:
        college = ctx["explicit"][k]
    else:
        fk, fmasked = _fuzzy_after(nq, "كليه", keys, 0.84)
        if fk:
            college, masked = ctx["explicit"][fk], fmasked

    dept_key, dept_colleges, dept_name = None, set(), None
    has_cue = bool(set(toks) & DEPT_CUES) or normalize_ar("رئيس") in toks
    if has_cue:
        dept_key, masked2 = _find_longest(masked, ctx["depts"].keys(), r"\S{0,1}{k}")
        if not dept_key:
            dept_key, masked2 = _fuzzy_after(masked, "قسم", ctx["depts"].keys(), 0.85)
        if dept_key:
            masked = masked2
            dept_name = ctx["depts"][dept_key]["name"]
            dept_colleges = ctx["depts"][dept_key]["colleges"]
    if not college:
        college, _ = _resolve_college(masked, ctx)
    if not college and not dept_key and set(_detect_roles(toks)) & {"dean", "vice_dean", "college_secretary"}:
        # "مين عميد طب" - a faculty role without the word "كلية": accept the short alias on its own
        # (only here, so a short word like "علوم" is never read as a faculty in other kinds of questions)
        bare = dict(ctx["explicit"])
        for key, official in ctx["colleges"].items():          # "حقوق" for "الحقوق" (any length)
            bare.setdefault(re.sub(r"^ال(?=\S{2})", "", key), official)
        k, _ = _find_longest(masked, bare.keys(), r"\S{0,2}{k}")
        if k:
            college = bare[k]
    return college, masked, dept_key, dept_colleges, dept_name


def _detect_text_college(text: str, ctx: dict) -> tuple[Optional[str], bool]:
    """(faculty named in the text, text names a department that belongs to a single faculty)."""
    nq = normalize_ar(text)
    toks = [_strip_prefix(t) for t in nq.split()]
    college, _, dept_key, dept_colleges, _ = _parse_scope(nq, toks, ctx)
    return college, bool(dept_key and len(dept_colleges) == 1)


# ------------------------------------------------------------------ small intents
GREET = {N(w) for w in ("مرحبا", "اهلا", "السلام", "ازيك", "صباح", "مساء", "شكرا", "هاي", "هلا", "مساعده",
                         "ساعدني", "تعمل", "بتعمل", "تقدر", "تساعدني", "جزاك", "تسلم", "hello", "hi")}
SCOPE_TOKENS = {N(w) for w in ("رئيس", "عميد", "وكيل", "نائب", "امين", "قسم", "كليه", "جامعه", "مشرف", "اقسام")}
COUNT_WORDS = {N(w) for w in ("كم", "كام", "عدد", "كميه")}
LEAD_WORDS = {N(w) for w in ("قيادات", "ادارة", "اداره", "هيكل", "مجلس", "اداري", "الاداره")}
LOC_WORDS = {N(w) for w in ("يتبع", "تتبع", "تابع", "فين")}

HELP_TEXT = ("أهلاً بك! أنا مساعد الهيكل الإداري لجامعة قنا. اسألني عن رئيس الجامعة أو نوابه، "
             "عميد أي كلية أو وكلائها أو أمينها، رئيس أو مشرف أي قسم، أو أسماء الكليات والأقسام. "
             "ويمكنك طرح أكثر من سؤال في رسالة واحدة.")

THANKS_TEXT = "العفو! لو عندك أي سؤال تاني عن الهيكل الإداري للجامعة أنا موجود."

_TITLE_TOKENS = {N(w) for w in ("دكتور", "الدكتور", "دكتوره", "الدكتوره", "د", "اد", "ا", "استاذ", "الاستاذ",
                                  "الاستاذه", "بروفيسور", "م", "مهندس", "المهندس")}


def _is_greeting(toks: list[str]) -> bool:
    ts = set(toks)
    return bool(ts & GREET) and not (ts & SCOPE_TOKENS) and len(toks) <= 7


def _tok_variants(t: str) -> set[str]:
    v = {t}
    if len(t) > 3 and t[0] in "لبوفك":
        v.add(t[1:])
    return v


def _partial_person(nq: str, ctx: dict) -> Optional[dict]:
    """A person named by two or more consecutive words of his name (without the full name)."""
    qt = [t for t in nq.split() if t not in _TITLE_TOKENS]
    if len(qt) < 2:
        return None
    pairs = {(a, b) for i in range(len(qt) - 1) for a in _tok_variants(qt[i]) for b in _tok_variants(qt[i + 1])}
    found: dict[str, None] = {}
    for name, nt in ctx["name_toks"]:
        if any((nt[i], nt[i + 1]) in pairs for i in range(len(nt) - 1)):
            found[name] = None
    df = ctx["df"]
    if len(found) == 1:
        return _person_answer(df[df["name"] == next(iter(found))])
    if 1 < len(found) <= 5:
        opts = []
        for n in found:
            r = df[df["name"] == n].iloc[0]
            opts.append(f"{n} ({r['title']})")
        return _clarify("هل تقصد أحد هؤلاء؟ " + "، ".join(opts) + ". اكتب الاسم كاملًا من فضلك.")
    return None


# ------------------------------------------------------------------ scope guards
# Questions this service must NOT answer with an unrelated record.
_BENIGN_AFTER_UNI = {N(w) for w in (
    "قنا", "لشئون", "الحالي", "الحالية", "حاليا", "في", "من", "هو", "هي", "و", "او", "ده", "دي", "هذا", "هذه",
    "الان", "ايه", "مين", "كام", "كم", "ما", "ماذا", "الي", "اللي", "على", "عن", "ب", "ل")} | {"لشيون", "لشون", "لشوون"}
OTHER_UNI_TEXT = ("هذه الخدمة تغطي الهيكل الإداري لجامعة قنا فقط، ولا تتوفر لدينا بيانات عن الجامعات الأخرى.")
NON_ARABIC_TEXT = ("هذه الخدمة تجيب عن الأسئلة المكتوبة بالعربية فقط، من فضلك أعد كتابة سؤالك بالعربية. "
                   "(This service answers questions written in Arabic only.)")
OOS_TEXT = ("هذه الخدمة تجيب عن أسئلة الهيكل الإداري فقط (من يشغل المناصب القيادية في الجامعة وكلياتها وأقسامها)، "
            "ولا تتضمن إحصاءات أو رسومًا أو مواعيد أو بيانات اتصال.")
OOS_TOPICS = {N(w) for w in (
    "رسوم", "مصاريف", "تنسيق", "قبول", "جدول", "جداول", "امتحانات", "نتيجة", "نتائج", "مرتبات", "مرتب", "عنوان",
    "تليفون", "هاتف", "رقم", "ايميل", "بريد", "موقع", "خريجين", "موظفين", "دكاترة", "معيدين", "اساتذة", "منح",
    "سكن", "تقديم")}
PEOPLE_COUNT = {N(w) for w in ("طلاب", "طلبة", "طالب", "خريجين", "موظفين", "دكاترة", "معيدين", "اساتذة", "اعضاء")}
WHO_WORDS = {N(w) for w in ("مين", "من", "مسؤول", "المسؤول", "مسئول", "المسئول", "مشرف", "يتولى", "يشرف", "قائم",
                              "اسم", "اسمه")}


def _has_arabic(text: str) -> bool:
    return bool(re.search(r"[\u0621-\u064A]", text))


def _other_university(words: list[str]) -> bool:
    """True when the question is about a university other than Qena (\"جامعة القاهرة\", \"جامعة المنيا\"...).
    `words` are the normalized words of the question WITHOUT prefix stripping (so \"الجامعة\" never matches).
    \"جامعة جنوب الوادي\" is the former name of Qena University (the site is svu.edu.eg), so it is accepted."""
    for i, w in enumerate(words[:-1]):
        if not re.fullmatch(r"[بلفو]?جامعه", w):
            continue
        nxt = words[i + 1]
        if nxt in _BENIGN_AFTER_UNI:
            continue
        if nxt == "جنوب" and words[i + 2:i + 3] == ["الوادي"]:
            continue
        return True
    return False


def _out_of_scope(ts: set, roles: list[str]) -> bool:
    """Statistics / fees / contact details etc. are not part of the administrative structure."""
    if roles:
        return False
    if ts & OOS_TOPICS:
        return True
    return bool(ts & COUNT_WORDS and ts & PEOPLE_COUNT)


# ------------------------------------------------------------------ one question
def _answer_one(question: str, faculty: Optional[str], ctx: dict) -> dict:
    df, searcher = ctx["df"], ctx["searcher"]
    nq = normalize_ar(question)
    toks = [_strip_prefix(t) for t in nq.split()]
    ts = set(toks)
    current = "الحالي" in question

    # ---- faculty from the optional field (the question itself wins if it names one)
    fac_param, fac_bad = _resolve_faculty_param(faculty, ctx)

    if _is_greeting(toks):
        return _clarify(THANKS_TEXT if ts & {N("شكرا"), N("جزاك"), N("تسلم")} else HELP_TEXT)

    if not _has_arabic(question):
        return _clarify(NON_ARABIC_TEXT)
    if _other_university(nq.split()):
        return {"status": "not_found", "answer": OTHER_UNI_TEXT, "sources": []}

    # ---- person lookup: the question contains a full name from the data
    name_key, _ = _find_longest(nq, ctx["names"], r"\S{0,1}{k}")
    if name_key:
        rows = df[df["name"] == ctx["names"][name_key]]
        return _person_answer(rows)

    if _out_of_scope(ts, _detect_roles(toks)):
        return {"status": "not_found", "answer": OOS_TEXT, "sources": []}

    # ---- explicit faculty in the question, then department, then bare faculty name
    college, masked, dept_key, dept_colleges, dept_name = _parse_scope(nq, toks, ctx)
    explicit_unknown_faculty = bool(
        not college and re.search(r"(?<!\S)(?:ب|ل|و|ف)?كليه\s+(?!قنا\b|الجامعه\b)\S+", nq)
    )
    if not explicit_unknown_faculty:
        college = college or fac_param

    roles = _detect_roles(toks)
    areas = _detect_areas(toks)
    if not roles and areas and not dept_key and not (ts & LEAD_WORDS) and ts & WHO_WORDS and not ts & COUNT_WORDS:
        # "مين مسؤول خدمة المجتمع بكلية العلوم؟" (but not "كم عدد طلاب كلية الطب؟")
        if college:
            roles = ["vice_dean"]
        elif "جامعه" in ts:
            roles = ["university_deputy"]
    wants_depts_list = "اقسام" in toks or bool(ts & COUNT_WORDS and "قسم" in ts)
    wants_dept_head = bool(set(toks) & DEPT_CUES) or normalize_ar("رئيس") in toks

    if not roles and not dept_key:
        part = _partial_person(nq, ctx)
        if part:
            return part

    # ---- list / count of faculties
    if (("كليات" in ts) or (ts & COUNT_WORDS and "كليه" in ts)) and not college and not roles:
        names = list(dict.fromkeys(df[df["college"] != NOT_APPLICABLE]["college"]))
        return {"status": "answered",
                "answer": f"في جامعة قنا {len(names)} كلية: {'، '.join(names)}.",
                "sources": ctx["faculty_sources"]}

    # ---- leadership of a faculty / of the university
    if ts & LEAD_WORDS and not roles and not dept_key:
        if college:
            rows = df[(df["level"] == "كلية") & (df["college"] == college)]
            return _answer_rows(rows, f"قيادات {college}", current)
        if "جامعه" in ts:
            return _answer_rows(df[df["level"] == "جامعة"], "قيادات الجامعة", current)

    # ---- which faculty a department belongs to
    if (("اي" in ts and "كليه" in ts) or ts & LOC_WORDS) and not college:
        dk, _ = _find_longest(nq, ctx["depts"].keys(), r"\S{0,1}{k}")
        if dk:
            nm = ctx["depts"][dk]["name"]
            rows = df[(df["level"] == "قسم") & (df["department"] == nm)]
            cols = list(dict.fromkeys(rows["college"]))
            return {"status": "answered", "answer": f"{nm} يتبع {' و'.join(cols)}.", "sources": _src(rows)}

    # ---- list / count of departments of a faculty
    if wants_depts_list and not dept_key:
        if not college:
            return _clarify(ASK_FACULTY if not fac_bad else f"لم أتعرف على الكلية «{faculty}». {ASK_FACULTY}")
        rows = df[(df["level"] == "قسم") & (df["college"] == college)]
        if rows.empty:
            return _not_found(f"أقسام {college}")
        names = list(dict.fromkeys(rows["department"]))
        if ts & COUNT_WORDS:
            ans = f"عدد أقسام {college} {len(names)}: {'، '.join(names)}."
        else:
            ans = f"أقسام {college} هي {'، '.join(names)}."
        return {"status": "answered", "answer": ans, "sources": _src(rows)}

    results: list[dict] = []

    # ---- university-level roles
    for role in [r for r in roles if r in ("president", "university_deputy", "secretary_general")]:
        rows = df[df["position"] == ROLE_POSITION[role]]
        if role == "university_deputy" and areas:
            rows = rows[[any(_title_has_area(t, a) for a in areas) for t in rows["title"]]]
        results.append(_answer_rows(rows, ROLE_DESC[role], current))

    # ---- faculty-level roles
    fac_roles = [r for r in roles if r in ("dean", "vice_dean", "college_secretary")]
    if fac_roles and not results:
        if not college:
            if fac_bad:
                return _clarify(f"لم أتعرف على الكلية «{faculty}». {ASK_FACULTY}")
            return _clarify()
        for role in fac_roles:
            rows = df[(df["position"] == ROLE_POSITION[role]) & (df["college"] == college)]
            desc = ROLE_DESC[role].format(c=college)
            if role == "vice_dean" and areas:
                rows = rows[[any(_title_has_area(t, a) for a in areas) for t in rows["title"]]]
                desc += " " + " و".join(AREA_LABEL[a] for a in areas).replace("و لشئون", "ولشئون")
            results.append(_answer_rows(rows, desc, current))

    # ---- department head / supervisor
    if not results and (dept_key or wants_dept_head) and not roles:
        if dept_key:
            if len(dept_colleges) > 1 and not college:
                return _clarify()
            rows = df[(df["level"] == "قسم") & (df["department"] == dept_name)]
            if college:
                rows = rows[rows["college"] == college]
            scope = college or (next(iter(dept_colleges)) if len(dept_colleges) == 1 else "")
            if not rows.empty:
                scope = rows.iloc[0]["college"]
            rows = _best_rows(rows, question, searcher)
            desc = f"رئيس {dept_name}" + (f" ب{scope}" if scope else "")
            results.append(_answer_rows(rows, desc, current))
        elif "قسم" in toks:
            where = f" ب{college}" if college else ""
            return _not_found(f"رئيس القسم المطلوب{where}", current)

    if results:
        return _merge(results)

    # ---- guarded fallback: hybrid search over everything
    return _fallback(question, college, searcher, current)


# ------------------------------------------------------------------ several questions in one message
MAX_PARTS = 6
MAX_LEN = 800
_R = (r"(?:ال)?(?:مين|من|ما|ماذا|كم|كام|هل|اين|أين|وكيل|وكلاء|عميد|عمداء|رئيس|رؤساء|امين|أمين|نائب|نواب|"
      r"مشرف|اقسام|أقسام|قيادات)(?:ها|هم|ه)?(?![\u0621-\u064A])")
_SPLIT_RE = re.compile(
    r"[؟?!؛;\n\r]+"                                    # sentence end
    r"|\s*[،,]\s*(?=" + _R + r")"                     # ، followed by a new question / role
    r"|\s+و\s*(?=" + _R + r")"                        # "... وعميد كلية ..." / "... و مين عميد ..."
    r"|\s+(?:ثم|كمان|وكمان|وكذلك|وايضا|وأيضا|ايضا|أيضا)\s+"
)


def _split_question(q: str) -> list[str]:
    out, seen = [], set()
    for p in _SPLIT_RE.split(q):
        p = re.sub(r"^و(?=" + _R + ")", "", (p or "").strip(" \t،,.:-"))
        k = normalize_ar(p)
        if len(k) < 2 or k in seen:
            continue
        seen.add(k)
        out.append(p)
    return out or [q]


def _mentions(nq: str, first: "re.Pattern", chain: "re.Pattern") -> list[tuple[int, int, str]]:
    """Every item named in `nq`: an anchored mention (\"كلية X\" / \"قسم X\") plus the items chained to it with
    \"و\" (\"كلية الطب والهندسة\" -> الطب, الهندسة). Returns (start, end, key)."""
    out, pos = [], 0
    while True:
        m = first.search(nq, pos)
        if not m:
            return out
        out.append((m.start(), m.end(), m.group("k")))
        end = m.end()
        while True:
            c = chain.match(nq, end)
            if not c:
                break
            out.append((c.start(), c.end(), c.group("k")))
            end = c.end()
        pos = end


def _alt(keys) -> str:
    return "|".join(re.escape(k) for k in sorted(keys, key=len, reverse=True))


def _college_mentions(nq: str, ctx: dict) -> list[tuple[int, int, str]]:
    alt = _alt(ctx["explicit"])
    first = re.compile(r"(?<!\S)\S{0,2}كليه\s+(?P<k>" + alt + r")(?!\S)")
    chain = re.compile(r"\s+و\s*(?:كليه\s+)?(?P<k>" + alt + r")(?!\S)")
    return _mentions(nq, first, chain)


def _dept_mentions(nq: str, ctx: dict) -> list[tuple[int, int, str]]:
    alt = _alt(ctx["depts"])
    first = re.compile(r"(?<!\S)\S{0,1}قسم\s+(?P<k>" + alt + r")(?!\S)")
    chain = re.compile(r"\s+و\s*(?:قسم\s+)?(?P<k>" + alt + r")(?!\S)")
    return _mentions(nq, first, chain)


def _expand_multi_scope(parts: list[str], ctx: dict) -> list[tuple[str, Optional[str]]]:
    """One question naming several faculties or departments -> one question each.
        'عميد كلية العلوم وكلية الهندسة' / 'عميد كلية الطب والهندسة' -> a dean question per faculty
        'رئيس قسم الفيزياء والكيمياء'                              -> a chair question per department
    Returns (question text, official faculty or None)."""
    out: list[tuple[str, Optional[str]]] = []
    for p in parts:
        nq = normalize_ar(p)
        has_role = bool(_detect_roles([_strip_prefix(t) for t in nq.split()]))
        cm = _college_mentions(nq, ctx) if has_role else []
        if len(cm) >= 2:
            lo, hi = min(m[0] for m in cm), max(m[1] for m in cm)
            rest = nq[:lo] + " " + nq[hi:]
            for _, _, key in cm:                                  # the faculty travels in the 2nd field
                out.append((rest, ctx["explicit"][key]))
            continue
        dm = _dept_mentions(nq, ctx)
        if len(dm) >= 2:
            lo, hi = min(m[0] for m in dm), max(m[1] for m in dm)
            for _, _, key in dm:
                out.append((nq[:lo] + " قسم " + key + " " + nq[hi:], None))
            continue
        out.append((p, None))
    return out


_STATUS_PRIORITY = ["answered", "needs_clarification", "not_published", "not_found"]


def _combine(items: list[dict]) -> dict:
    lines, sources, seen = [], [], set()
    for i, it in enumerate(items, 1):
        txt = it["answer"].replace("\n", "\n   ")
        if it["status"] != "answered":
            txt += f" (بخصوص: «{it['question']}»)"
        lines.append(f"{i}) {txt}")
        for s in it["sources"]:
            if s["url"] not in seen:
                seen.add(s["url"])
                sources.append(s)
    statuses = {it["status"] for it in items}
    status = next(s for s in _STATUS_PRIORITY if s in statuses)
    return {"status": status, "answer": "\n".join(lines), "sources": sources}


def gov_admin_structure(question: str, faculty: Optional[str] = None) -> dict:
    ctx = _context()
    question = (question or "").strip()[:MAX_LEN]
    if not question:
        return {"status": "not_found", "answer": "لم أفهم السؤال، من فضلك أعد صياغته.", "sources": [], "faculty": None}

    fac_param, _ = _resolve_faculty_param(faculty, ctx)
    parts = _expand_multi_scope(_split_question(question), ctx)

    # ---- one question: exactly the original behaviour
    if len(parts) == 1 and parts[0][1] is None:
        res = _answer_one(question, faculty, ctx)
        res["faculty"] = _detect_text_college(question, ctx)[0] or fac_param
        return res

    # ---- several questions: answer each one, sharing the faculty between neighbours
    note = ""
    if len(parts) > MAX_PARTS:
        parts, note = parts[:MAX_PARTS], f"\nتم الرد على أول {MAX_PARTS} أسئلة فقط، أرسل الباقي في رسالة أخرى."
    det = [(official, False) if official else _detect_text_college(text, ctx) for text, official in parts]
    cols = [c for c, _ in det]
    items = []
    for i, (text, _) in enumerate(parts):
        fac = cols[i]
        if not fac and not det[i][1]:
            fac = next((cols[j] for j in range(i - 1, -1, -1) if cols[j]), None) \
                or next((cols[j] for j in range(i + 1, len(cols)) if cols[j]), None)
        res = _answer_one(text, fac or faculty, ctx)
        label = f"{text.strip()} {parts[i][1]}" if parts[i][1] else text.strip()     # "مين عميد كلية الصيدلة"
        items.append({"question": label, **{k: res[k] for k in ("status", "answer", "sources")}})
    out = _combine(items)
    out["answer"] += note
    out["answers"] = items
    out["faculty"] = next((c for c in reversed(cols) if c), None) or fac_param
    return out


def _best_rows(rows: pd.DataFrame, question: str, searcher=None) -> pd.DataFrame:
    """A department can have two supervisors (scientific + administrative). Keep only the one the question
    asks for ("العلمي" / "الإداري"); when it does not say, return all of them."""
    if len(rows) <= 1:
        return rows
    words = {_strip_prefix(w) for w in normalize_ar(question).split()}
    for kind in ("علمي", "اداري"):
        if kind in words:
            sel = rows[[kind in {_strip_prefix(w) for w in normalize_ar(t).split()} for t in rows["title"]]]
            if not sel.empty:
                return sel
    return rows


def _person_answer(rows: pd.DataFrame) -> dict:
    name = rows.iloc[0]["name"]
    if len(rows) == 1:
        r = rows.iloc[0]
        extra = f"؛ {r['college']}" if r["college"] not in (NOT_APPLICABLE, "") and r["college"] not in r["title"] else ""
        ans = f"{name} — {r['title']}{extra}."
    else:
        items = [f"{r['title']}" + (f" ({r['college']})" if r["level"] == "قسم" else "") for _, r in rows.iterrows()]
        ans = f"{name} يشغل المناصب التالية: " + "، ".join(items) + "."
    return {"status": "answered", "answer": ans, "sources": _src(rows)}


def _merge(results: list[dict]) -> dict:
    if len(results) == 1:
        return results[0]
    answered = [r for r in results if r["status"] == "answered"]
    pool = answered or results
    status = "answered" if answered else pool[0]["status"]
    sources, seen = [], set()
    for r in pool:
        for s in r["sources"]:
            if s["url"] not in seen:
                seen.add(s["url"])
                sources.append(s)
    return {"status": status, "answer": "\n".join(r["answer"] for r in results), "sources": sources}


def _fallback(question: str, college: Optional[str], searcher, current: bool) -> dict:
    """Answer from the best hybrid-search hit only if it clearly covers the question."""
    q_tokens = {t for t in (_strip_prefix(x) for x in normalize_ar(question).split())
                if len(t) > 2 and t not in {"جامعه", "كليه", "قسم"}}
    from search import STOPWORDS
    q_tokens -= STOPWORDS
    hits = searcher.search(question, k=3)
    if hits and len(q_tokens) >= 2:
        top = hits[0]
        doc_tokens = {_strip_prefix(x) for x in normalize_ar(top["index_text"]).split()}
        coverage = len(q_tokens & doc_tokens) / len(q_tokens)
        if coverage >= 0.75 and top["bm25"] > 0:
            return _answer_rows(searcher.df.loc[[top["row"]]], top["title"], current)
    return {"status": "not_found",
            "answer": "لم نجد في البيانات المجمعة إجابة موثقة لهذا السؤال.",
            "sources": []}


def warm_up() -> None:
    """Build every index / lookup table now (called at API start-up, so the first request is not slow)."""
    _context()


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(gov_admin_structure(" ".join(sys.argv[1:]) or "مين عميد كلية الهندسة؟"),
                     ensure_ascii=False, indent=2))
