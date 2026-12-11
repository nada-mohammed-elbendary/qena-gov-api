import requests
import streamlit as st

API_URL = "https://qena-gov-api.vercel.app/ask"

st.set_page_config(page_title="الهيكل الإداري - جامعة قنا", page_icon="🏛️")
st.title("🏛️ الهيكل الإداري لجامعة قنا")

faculty = st.text_input("الكلية (اختياري)", placeholder="مثال: كلية التربية النوعية")
question = st.text_input("اكتب سؤالك", placeholder="مثال: من هو وكيل الكلية لشؤون التعليم والطلاب؟")

if st.button("اسأل"):
    if not question.strip():
        st.warning("اكتبي السؤال الأول")
    else:
        payload = {"question": question}
        if faculty.strip():
            payload["faculty"] = faculty

        try:
            response = requests.post(API_URL, json=payload, timeout=30)
            data = response.json()
        except Exception as e:
            st.error(f"حصل خطأ في الاتصال بالـ API: {e}")
        else:
            st.subheader("الإجابة")
            st.write(data.get("answer", "مفيش إجابة"))

            sources = data.get("sources", [])
            if sources:
                st.subheader("المصادر")
                for s in sources:
                    st.markdown(f"- {s.get('url')} (تاريخ الجلب: {s.get('retrieved_at')})")
