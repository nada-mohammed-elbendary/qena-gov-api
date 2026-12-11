import requests
import streamlit as st

API_BASE = "https://qena-gov-api.vercel.app"
ASK_URL = f"{API_BASE}/ask"
HEALTH_URL = f"{API_BASE}/health"

# عدّلي القائمة دي بأسماء الكليات الفعلية عندك
COLLEGES = ["كل الكليات"]

st.set_page_config(
    page_title="الهيكل الإداري لجامعة قنا",
    page_icon="🏛️",
    layout="centered",
)

# ---------- التصميم (RTL + شكل نظيف زي صفحة Vercel) ----------
st.markdown(
    """
<style>
@import url('https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700&display=swap');

html, body, [class*="css"], .stApp {
    font-family: 'Cairo', sans-serif !important;
    direction: rtl;
    text-align: right;
}
.stApp { background: #0a0a0a; color: #ededed; }
header[data-testid="stHeader"], footer, #MainMenu { visibility: hidden; }
.block-container { max-width: 760px; padding-top: 2.5rem; }

.badge {
    display: inline-flex; align-items: center; gap: 8px;
    border: 1px solid #1f3d2b; background: #0d1f15; color: #4ade80;
    padding: 4px 14px; border-radius: 999px; font-size: 0.85rem;
}
.badge.off { border-color: #4a1f1f; background: #1f0d0d; color: #f87171; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: currentColor; }

.title { font-size: 2.2rem; font-weight: 700; margin: 1rem 0 0.4rem; }
.subtitle { color: #a1a1a1; margin-bottom: 1.8rem; }

.stats { display: flex; gap: 12px; margin-bottom: 2rem; }
.stat {
    flex: 1; border: 1px solid #262626; background: #111; border-radius: 12px;
    padding: 14px; text-align: center;
}
.stat b { display: block; font-size: 1.5rem; color: #fff; }
.stat span { color: #a1a1a1; font-size: 0.85rem; }

.card {
    border: 1px solid #262626; background: #111; border-radius: 12px;
    padding: 18px; margin-top: 1rem; line-height: 1.9;
}
.src { color: #4ade80; font-size: 0.85rem; margin-top: 8px; }

.stTextInput input, .stSelectbox div[data-baseweb="select"] > div {
    background: #111 !important; color: #ededed !important;
    border: 1px solid #262626 !important; border-radius: 10px !important;
    direction: rtl;
}
.stButton > button, .stFormSubmitButton > button {
    background: #ededed; color: #0a0a0a; border: none; border-radius: 10px;
    font-weight: 700; width: 100%; padding: 0.55rem 1rem;
}
.stButton > button:hover, .stFormSubmitButton > button:hover { background: #fff; color: #000; }
.footer { color: #6b6b6b; font-size: 0.85rem; margin-top: 2.5rem; text-align: center; }
.footer a { color: #a1a1a1; }
</style>
""",
    unsafe_allow_html=True,
)


# ---------- دوال الـ API ----------
@st.cache_data(ttl=60)
def get_health():
    try:
        r = requests.get(HEALTH_URL, timeout=10)
        r.raise_for_status()
        return r.json()
    except Exception:
        return None


def ask_api(question: str):
    """بتجرّب أكتر من صيغة لحد ما واحدة تشتغل. عدّلي الأسماء لو الـ API عندك مختلف."""
    attempts = [
        ("post", {"json": {"question": question}}),
        ("post", {"json": {"q": question}}),
        ("post", {"json": {"query": question}}),
        ("get", {"params": {"question": question}}),
        ("get", {"params": {"q": question}}),
    ]
    last_error = None
    for method, kwargs in attempts:
        try:
            r = getattr(requests, method)(ASK_URL, timeout=30, **kwargs)
            if r.status_code == 200:
                return r.json()
            last_error = f"{r.status_code}: {r.text[:200]}"
        except Exception as e:
            last_error = str(e)
    raise RuntimeError(last_error)


def extract_answer(data):
    """بتطلّع الإجابة والمصدر من أشهر أسماء الحقول."""
    if isinstance(data, str):
        return data, None
    answer = next(
        (data[k] for k in ("answer", "response", "result", "reply", "text") if k in data),
        None,
    )
    source = next(
        (data[k] for k in ("source", "sources", "url", "source_url", "reference") if k in data),
        None,
    )
    return (answer if answer is not None else data), source


# ---------- الواجهة ----------
health = get_health()
ok = bool(health and health.get("status") == "ok")

badge_cls = "badge" if ok else "badge off"
badge_txt = "النظام شغال" if ok else "النظام متوقف"
st.markdown(
    f'<span class="{badge_cls}"><span class="dot"></span>{badge_txt}</span>',
    unsafe_allow_html=True,
)
st.markdown('<div class="title">الهيكل الإداري لجامعة قنا</div>', unsafe_allow_html=True)
st.markdown(
    '<div class="subtitle">اسأل عن أي قيادة في الجامعة وكلياتها، '
    "والإجابة توصلك فوراً بمصدرها الرسمي.</div>",
    unsafe_allow_html=True,
)

records = health.get("records", "—") if health else "—"
updated = health.get("data_updated", "—") if health else "—"
st.markdown(
    f"""
<div class="stats">
  <div class="stat"><b>{len(COLLEGES) - 1 if len(COLLEGES) > 1 else "—"}</b><span>كلية</span></div>
  <div class="stat"><b>{records}</b><span>سجل موثق</span></div>
  <div class="stat"><b style="font-size:1.1rem">{updated}</b><span>آخر تحديث</span></div>
</div>
""",
    unsafe_allow_html=True,
)

st.markdown("##### اسأل دليل القيادات")

with st.form("ask_form", clear_on_submit=False):
    college = st.selectbox("الكلية", COLLEGES)
    question = st.text_input(
        "سؤالك", placeholder="اكتب سؤالك وابدأ ✨", label_visibility="collapsed"
    )
    submitted = st.form_submit_button("إرسال")

if submitted:
    if not question.strip():
        st.warning("اكتبي سؤالك الأول.")
    else:
        full_q = question if college == "كل الكليات" else f"{college}: {question}"
        with st.spinner("جاري البحث..."):
            try:
                data = ask_api(full_q)
                answer, source = extract_answer(data)
                body = answer if isinstance(answer, str) else None
                if body:
                    st.markdown(f'<div class="card">{body}</div>', unsafe_allow_html=True)
                else:
                    st.json(answer)
                if source:
                    st.markdown(
                        f'<div class="src">المصدر: {source}</div>', unsafe_allow_html=True
                    )
            except Exception as e:
                st.error(f"حصلت مشكلة في الاتصال بالـ API: {e}")

st.markdown(
    f"""
<div class="footer">
  API · <a href="{API_BASE}/docs" target="_blank">/docs</a> ·
  <a href="{API_BASE}/health" target="_blank">/health</a>
</div>
""",
    unsafe_allow_html=True,
)
