"""search.py - Chunking + Arabic normalization + BM25 + vector search + hybrid.

Pipeline
--------
1. load_chunks()  : every row of gov_data.csv becomes ONE Arabic sentence (chunk).
2. BM25Index      : keyword search (BM25 written here, no extra dependency)
                    over text normalized with `normalize_ar`.
3. VectorIndex    : embeddings of the chunks.
                    - preferred backend: intfloat/multilingual-e5-small
                      (sentence-transformers), embeddings cached on disk.
                    - fallback backend: char n-gram TF-IDF (scikit-learn), used
                      automatically when sentence-transformers or the model is
                      not available (e.g. no internet).
4. HybridSearcher : merges both rankings with Reciprocal Rank Fusion (RRF).
"""
from __future__ import annotations

import math
import os
import re
from collections import Counter
from pathlib import Path
from typing import Callable, Iterable, Optional

import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
DATA_PATH = BASE_DIR / "gov_data.csv"
CACHE_DIR = BASE_DIR / ".cache"

MISSING = "غير متاح"      # value written by the data team for an unpublished item
NOT_APPLICABLE = "-"      # value written when the column does not apply

# --------------------------------------------------------------------------
# Arabic normalization
# --------------------------------------------------------------------------
_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭ]")
_TATWEEL = "ـ"
_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)
_CHAR_MAP = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
    "ى": "ي", "ئ": "ي", "ؤ": "و", "ة": "ه",
    "گ": "ك", "ک": "ك", "ی": "ي",
    "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
    "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
})


def normalize_ar(text: str) -> str:
    """Unify Arabic letters so that أ/إ/آ، ى/ي، ة/ه، ؤ/ئ، شؤون/شئون... match."""
    if text is None:
        return ""
    t = str(text)
    t = _DIACRITICS.sub("", t).replace(_TATWEEL, "")
    t = t.translate(_CHAR_MAP)
    # شؤون / شئون / شون -> one form (after the char map: شوون / شيون)
    t = re.sub(r"\bش(?:وو|ي|ئ)ن\b", "شون", t)
    t = _NON_WORD.sub(" ", t.lower())
    return re.sub(r"\s+", " ", t).strip()


# Words that carry no meaning for retrieval (question words, fillers).
STOPWORDS = {
    normalize_ar(w) for w in """
    من مين هو هي ما ماذا ايه اي أي هل في علي على عن الي الى إلى ب ل و او أو ثم
    يا اسم اسمه اسمها الحالي الحاليه حاليا حالي قنا ده دي هذا هذه
    """.split()
}


def tokenize(text: str, drop_stop: bool = True) -> list[str]:
    toks = normalize_ar(text).split()
    out = []
    for t in toks:
        t = _strip_prefix(t)
        if drop_stop and t in STOPWORDS:
            continue
        if t:
            out.append(t)
    return out


def _strip_prefix(tok: str) -> str:
    """Very light stemming: drop the definite article and one-letter
    prepositions glued to a word (بالكلية، للدراسات، والبحوث)."""
    for p in ("وال", "بال", "كال", "فال", "لل"):
        if tok.startswith(p) and len(tok) - len(p) >= 3:
            return tok[len(p):]
    if tok.startswith("ال") and len(tok) > 4:
        return tok[2:]
    return tok


# Query expansion: spoken / alternative forms -> the term used in the data.
_SYN_RAW = {
    "وكالة": ["وكيل"], "وكلاء": ["وكيل"], "نيابة": ["نائب"], "نواب": ["نائب"],
    "يرأس": ["رئيس"], "يترأس": ["رئيس"], "رئاسة": ["رئيس"], "عمادة": ["عميد"],
    "يتولى": ["رئيس", "عميد", "وكيل"], "مسؤول": ["رئيس", "مشرف"],
    "طلاب": ["طلاب", "تعليم"], "طلبة": ["طلاب", "تعليم"],
    "بيئة": ["بيئة", "خدمة", "مجتمع"],
}
SYNONYMS = {normalize_ar(k): [normalize_ar(v) for v in vs] for k, vs in _SYN_RAW.items()}


def expand_query_tokens(tokens: Iterable[str]) -> list[str]:
    out: list[str] = []
    for t in tokens:
        out.append(t)
        out.extend(SYNONYMS.get(t, []))
    return out


# --------------------------------------------------------------------------
# 1) Chunking: one row -> one sentence
# --------------------------------------------------------------------------
def row_to_sentence(r: pd.Series) -> str:
    name, title = str(r["name"]), str(r["title"])
    college, dept = str(r["college"]), str(r["department"])
    where = []
    if college != NOT_APPLICABLE:
        where.append(college)
    if dept != NOT_APPLICABLE:
        where.append(dept)
    where_txt = " - ".join(where) if where else "الجامعة"

    if title == NOT_APPLICABLE:      # department listed only, no holder recorded
        return f"{dept} تابع لـ{college}، ولا يوجد رئيس أو مشرف مسجل له في البيانات."
    if name == MISSING:
        return f"{title} ({where_txt}): اسم شاغل المنصب غير منشور في المصدر الرسمي."
    return f"{title} ({where_txt}) هو {name}."


def load_chunks(path: Path | str = DATA_PATH) -> pd.DataFrame:
    df = pd.read_csv(path, encoding="utf-8-sig", dtype=str).fillna(NOT_APPLICABLE)
    df["chunk"] = df.apply(row_to_sentence, axis=1)
    # text that is indexed: the sentence + the position (helps role queries)
    df["index_text"] = df["chunk"] + " " + df["position"] + " " + df["level"]
    return df.reset_index(drop=True)


# --------------------------------------------------------------------------
# 2) BM25 (Okapi) - keyword search
# --------------------------------------------------------------------------
class BM25Index:
    def __init__(self, docs: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tokens = [tokenize(d) for d in docs]
        self.N = len(docs)
        self.avgdl = (sum(map(len, self.tokens)) / self.N) if self.N else 0.0
        df = Counter()
        for toks in self.tokens:
            df.update(set(toks))
        self.idf = {t: math.log(1 + (self.N - n + 0.5) / (n + 0.5)) for t, n in df.items()}
        self.tf = [Counter(toks) for toks in self.tokens]

    def scores(self, query: str) -> np.ndarray:
        q = expand_query_tokens(tokenize(query))
        s = np.zeros(self.N)
        for i, tf in enumerate(self.tf):
            dl = len(self.tokens[i]) or 1
            for t in q:
                f = tf.get(t)
                if not f:
                    continue
                denom = f + self.k1 * (1 - self.b + self.b * dl / self.avgdl)
                s[i] += self.idf.get(t, 0.0) * f * (self.k1 + 1) / denom
        return s


# --------------------------------------------------------------------------
# 3) Vector search
# --------------------------------------------------------------------------
E5_MODEL = os.getenv("EMBED_MODEL", "intfloat/multilingual-e5-small")


class VectorIndex:
    """backend='auto' -> e5 if it can be loaded, else TF-IDF char n-grams.
    Force with env EMBED_BACKEND=e5 | tfidf."""

    def __init__(self, docs: list[str], backend: Optional[str] = None):
        backend = (backend or os.getenv("EMBED_BACKEND", "auto")).lower()
        self.docs = docs
        self.backend = "tfidf"
        self._model = None
        if backend in ("auto", "e5"):
            try:
                self._init_e5()
                self.backend = "e5"
            except Exception as exc:  # no package / no internet / no model
                if backend == "e5":
                    raise
                print(f"[search] e5 unavailable ({type(exc).__name__}); using TF-IDF fallback")
        if self.backend == "tfidf":
            self._init_tfidf()

    # -- e5 ---------------------------------------------------------------
    def _init_e5(self):
        from sentence_transformers import SentenceTransformer  # heavy import
        self._model = SentenceTransformer(E5_MODEL)
        import hashlib
        key = hashlib.md5((E5_MODEL + "\n".join(self.docs)).encode("utf-8")).hexdigest()[:12]
        cache = CACHE_DIR / f"emb_{key}.npy"
        if cache.exists():
            self.matrix = np.load(cache)
        else:
            self.matrix = self._model.encode(
                ["passage: " + normalize_ar(d) for d in self.docs],
                normalize_embeddings=True, show_progress_bar=False)
            try:
                CACHE_DIR.mkdir(exist_ok=True)
                np.save(cache, self.matrix)
            except OSError:
                pass

    # -- tf-idf -----------------------------------------------------------
    def _init_tfidf(self):
        from sklearn.feature_extraction.text import TfidfVectorizer
        self._vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), sublinear_tf=True)
        self.matrix = self._vec.fit_transform([normalize_ar(d) for d in self.docs])

    def scores(self, query: str) -> np.ndarray:
        if self.backend == "e5":
            q = self._model.encode(["query: " + normalize_ar(query)], normalize_embeddings=True)[0]
            return self.matrix @ q
        q = self._vec.transform([" ".join(tokenize(query))])
        return (self.matrix @ q.T).toarray().ravel()


# --------------------------------------------------------------------------
# 4) Hybrid search (BM25 + vectors, Reciprocal Rank Fusion)
# --------------------------------------------------------------------------
class HybridSearcher:
    def __init__(self, df: Optional[pd.DataFrame] = None, backend: Optional[str] = None):
        self.df = df if df is not None else load_chunks()
        docs = self.df["index_text"].tolist()
        self.bm25 = BM25Index(docs)
        self.vec = VectorIndex(docs, backend)

    @property
    def backend(self) -> str:
        return self.vec.backend

    def search(self, query: str, k: int = 5, candidates: Optional[Iterable[int]] = None,
               rrf_k: int = 60) -> list[dict]:
        """Return the top-k rows. `candidates` (row indexes) restricts the search,
        which is how function.py combines structured filters with ranking."""
        n = len(self.df)
        idx = np.array(sorted(candidates) if candidates is not None else range(n))
        if idx.size == 0:
            return []
        kw = self.bm25.scores(query)[idx]
        vs = self.vec.scores(query)[idx]
        fused = np.zeros(idx.size)
        for sc in (kw, vs):
            order = np.argsort(-sc, kind="stable")
            for rank, pos in enumerate(order):
                if sc[pos] > 0:
                    fused[pos] += 1.0 / (rrf_k + rank + 1)
        order = np.argsort(-fused, kind="stable")[:k]
        out = []
        for pos in order:
            i = int(idx[pos])
            out.append({"row": i, "score": float(fused[pos]),
                        "bm25": float(kw[pos]), "vector": float(vs[pos]),
                        **self.df.iloc[i].to_dict()})
        return out


_searcher: Optional[HybridSearcher] = None


def get_searcher() -> HybridSearcher:
    """Build the indexes once per process."""
    global _searcher
    if _searcher is None:
        _searcher = HybridSearcher()
    return _searcher


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "مين عميد كلية الهندسة؟"
    s = get_searcher()
    print(f"backend = {s.backend}")
    for h in s.search(q, k=5):
        print(f"{h['score']:.4f}  bm25={h['bm25']:.2f}  vec={h['vector']:.2f}  {h['chunk']}")
