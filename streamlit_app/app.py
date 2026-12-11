import base64
import html
from pathlib import Path

import requests
import streamlit as st

API_BASE = "https://qena-gov-api.vercel.app"
API_URL = f"{API_BASE}/ask"
DOCS_URL = f"{API_BASE}/docs"
HEALTH_URL = f"{API_BASE}/health"
LOGO_PATH = Path(__file__).parent / "logo.png"

st.set_page_config(
    page_title="الهيكل الإداري - جامعة قنا",
    page_icon="🏛️",
    layout="centered",
)


def get_logo_b64() -> str:
    try:
        return base64.b64encode(LOGO_PATH.read_bytes()).decode()
    except Exception:
        return ""


LOGO_B64 = get_logo_b64()

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800&display=swap');

:root {
    --navy: #1b3a94;
    --sky: #7ec8e8;
    --gold: #e8a33d;
    --bg: #0a1128;
    --card: rgba(255, 255, 255, 0.05);
    --border: rgba(126, 200, 232, 0.25);
    --text: #eaf2ff;
    --muted: #9fb3d6;
}

html, body, .stApp, [class*="css"] {
    font-family: 'Cairo', sans-serif !important;
    direction: rtl;
}

.stApp {
    background:
        radial-gradient(circle at 15% 10%, rgba(27, 58, 148, 0.55), transparent 45%),
        radial-gradient(circle at 85% 90%, rgba(232, 163, 61, 0.18), transparent 45%),
        var(--bg);
    color: var(--text);
}

#MainMenu, footer, header { visibility: hidden; }
.block-container { padding-top: 2rem; max-width: 760px; }

/* ---------- Header ---------- */
.hero {
    text-align: center;
    animation: fadeInDown 0.9s ease both;
    margin-bottom: 1.5rem;
}
.hero img {
    width: 150px;
    filter: drop-shadow(0 8px 24px rgba(126, 200, 232, 0.35));
    animation: float 4s ease-in-out infinite;
    border-radius: 16px;
}
.hero h1 {
    margin: 0.8rem 0 0.2rem 0;
    font-size: 2rem;
    font-weight: 800;
    background: linear-gradient(90deg, var(--sky), var(--gold));
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
}
.hero p { color: var(--muted); margin: 0; font-size: 1rem; }

/* ---------- Form ---------- */
[data-testid="stForm"] {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 20px;
    padding: 1.4rem;
    backdrop-filter: blur(8px);
    animation: fadeInUp 0.9s ease 0.2s both;
}
.stTextInput label, .stTextInput label p {
    color: var(--muted) !important;
    font-weight: 600;
}

/* dark input wrappers (fixes white box) */
div[data-baseweb="input"],
div[data-baseweb="base-input"],
.stTextInput > div > div {
    background-color: rgba(255, 255, 255, 0.07) !important;
    border-radius: 12px !important;
    border-color: var(--border) !important;
}
div[data-baseweb="input"]:focus-within {
    border-color: var(--sky) !important;
    box-shadow: 0 0 0 3px rgba(126, 200, 232, 0.25) !important;
}
.stTextInput input,
.stTextInput input:focus,
.stTextInput input:active {
    background-color: transparent !important;
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
    caret-color: var(--gold) !important;
    text-align: right;
    font-family: 'Cairo', sans-serif !important;
}
.stTextInput input::placeholder {
    color: rgba(159, 179, 214, 0.7) !important;
    -webkit-text-fill-color: rgba(159, 179, 214, 0.7) !important;
}
/* browser autofill */
.stTextInput input:-webkit-autofill {
    -webkit-box-shadow: 0 0 0 1000px #14204a inset !important;
    -webkit-text-fill-color: #ffffff !important;
}

/* hide "Press Enter to submit form" hint */
[data-testid="InputInstructions"] { display: none !important; }

/* full-width submit button */
[data-testid="stFormSubmitButton"] { width: 100%; }
[data-testid="stFormSubmitButton"] > button,
[data-testid="stFormSubmitButton"] button,
.stFormSubmitButton > button { width: 100% !important; }

div[data-testid="stFormSubmitButton"] button {
    background: linear-gradient(90deg, var(--navy), #2c5bd6);
    color: white;
    border: none;
    border-radius: 12px;
    padding: 0.65rem 1rem;
    font-weight: 700;
    font-size: 1.05rem;
    font-family: 'Cairo', sans-serif;
    transition: transform 0.2s ease, box-shadow 0.2s ease;
}
div[data-testid="stFormSubmitButton"] button:hover {
    transform: translateY(-2px);
    box-shadow: 0 10px 25px rgba(44, 91, 214, 0.45);
    color: white;
}

/* ---------- Result cards ---------- */
.card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 18px;
    padding: 1.2rem 1.4rem;
    margin-top: 1.2rem;
    animation: fadeInUp 0.7s ease both;
    transition: transform 0.25s ease, border-color 0.25s ease;
}
.card:hover { transform: translateY(-3px); border-color: var(--sky); }
.card h3 { margin: 0 0 0.6rem 0; color: var(--gold); font-size: 1.1rem; }
.card .answer { font-size: 1.2rem; line-height: 1.9; color: var(--text); }
.card ul { margin: 0; padding-right: 1.2rem; }
.card li { margin-bottom: 0.4rem; color: var(--muted); font-size: 0.9rem; }
.card a { color: var(--sky); text-decoration: none; word-break: break-all; }
.card a:hover { text-decoration: underline; }
.warn { border-color: rgba(232, 163, 61, 0.5); }

/* ---------- Loader ---------- */
.loader-wrap { text-align: center; margin-top: 1.5rem; animation: fadeInUp 0.4s ease both; }
.loader {
    width: 46px; height: 46px; margin: 0 auto 0.6rem auto;
    border: 4px solid rgba(126, 200, 232, 0.2);
    border-top-color: var(--gold);
    border-radius: 50%;
    animation: spin 0.9s linear infinite;
}
.loader-text { color: var(--muted); animation: pulse 1.4s ease-in-out infinite; }

.footer-note {
    text-align: center; color: var(--muted); font-size: 0.8rem;
    margin-top: 2.5rem; opacity: 0.7;
}

/* ---------- API links (زي Vercel) ---------- */
.api-links {
    text-align: center;
    direction: ltr;
    margin-top: 0.8rem;
    font-size: 0.85rem;
    color: var(--muted);
}
.api-links a {
    color: var(--sky);
    text-decoration: none;
    padding: 0 0.35rem;
    transition: color 0.2s ease;
}
.api-links a:hover { color: var(--gold); text-decoration: underline; }
.api-links .sep { opacity: 0.5; }

/* ---------- Animations ---------- */
@keyframes fadeInDown { from { opacity: 0; transform: translateY(-25px); } to { opacity: 1; transform: translateY(0); } }
@keyframes fadeInUp   { from { opacity: 0; transform: translateY(25px); }  to { opacity: 1; transform: translateY(0); } }
@keyframes float      { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-8px); } }
@keyframes spin       { to { transform: rotate(360deg); } }
@keyframes pulse      { 0%, 100% { opacity: 0.45; } 50% { opacity: 1; } }

@media (max-width: 600px) {
    .hero h1 { font-size: 1.5rem; }
    .hero img { width: 110px; }
}
</style>
"""

st.markdown(CSS, unsafe_allow_html=True)

# ---------- Header ----------
logo_html = f'<img src="data:image/png;base64,{LOGO_B64}" alt="شعار جامعة قنا">' if LOGO_B64 else ""
st.markdown(
    f"""
    <div class="hero">
        {logo_html}
        <h1>الهيكل الإداري لجامعة قنا</h1>
        <p>اسأل عن القيادات والمناصب الإدارية بالجامعة والكليات</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# ---------- Form ----------
with st.form("ask_form"):
    faculty = st.text_input("الكلية (اختياري)", placeholder="مثال: كلية التربية النوعية")
    question = st.text_input("سؤالك", placeholder="مثال: من هو وكيل الكلية لشؤون التعليم والطلاب؟")
    submitted = st.form_submit_button("🔍 اسأل")

# ---------- Result ----------
if submitted:
    if not question.strip():
        st.markdown(
            '<div class="card warn"><h3>تنبيه</h3><div class="answer">اكتبي سؤالك الأول 🙂</div></div>',
            unsafe_allow_html=True,
        )
    else:
        loader = st.empty()
        loader.markdown(
            '<div class="loader-wrap"><div class="loader"></div>'
            '<div class="loader-text">جاري البحث في البيانات...</div></div>',
            unsafe_allow_html=True,
        )

        payload = {"question": question.strip()}
        if faculty.strip():
            payload["faculty"] = faculty.strip()

        try:
            response = requests.post(API_URL, json=payload, timeout=30)
            data = response.json()
            error = None
        except Exception as e:
            data, error = None, str(e)

        loader.empty()

        if error:
            st.markdown(
                '<div class="card warn"><h3>تعذر الاتصال</h3>'
                '<div class="answer">حصلت مشكلة في الاتصال بالـ API، جربي تاني بعد شوية.</div></div>',
                unsafe_allow_html=True,
            )
        else:
            answer = html.escape(str(data.get("answer") or "مفيش إجابة متاحة للسؤال ده."))
            st.markdown(
                f'<div class="card"><h3>✅ الإجابة</h3><div class="answer">{answer}</div></div>',
                unsafe_allow_html=True,
            )

            sources = data.get("sources") or []
            if sources:
                items = ""
                for s in sources:
                    url = html.escape(str(s.get("url", "")), quote=True)
                    date = html.escape(str(s.get("retrieved_at", "")))
                    items += f'<li><a href="{url}" target="_blank">{url}</a> — تاريخ الجلب: {date}</li>'
                st.markdown(
                    f'<div class="card"><h3>📚 المصادر</h3><ul>{items}</ul></div>',
                    unsafe_allow_html=True,
                )

# ---------- Footer ----------
st.markdown('<div class="footer-note">يعتمد على بيانات منشورة من المصادر الرسمية للجامعة</div>', unsafe_allow_html=True)
st.markdown(
    f"""
    <div class="api-links">
        API ·
        <a href="{DOCS_URL}" target="_blank" rel="noopener">/docs</a>
        <span class="sep">·</span>
        <a href="{HEALTH_URL}" target="_blank" rel="noopener">/health</a>
    </div>
    """,
    unsafe_allow_html=True,
)
