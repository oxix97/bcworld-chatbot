import streamlit as st

from ..domain.models import P, grade_label


def summary(r):
    st.subheader("최종 검토")
    for k, e in r.entries.items():
        with st.container(border=True):
            st.write(
                k,
                " · ",
                {
                    "CONFIRMED": "확인 완료",
                    "EDITING": "작성 중",
                    "NEEDS_REVIEW": "재검토 필요",
                }[e.status],
                " · ",
                grade_label(k, e.grade, fallback="등급 미선택"),
            )
            if k in P:
                st.write(e.title, e.achievement)
            if e.body:
                st.code(e.body, language=None, wrap_lines=True)
            if e.quality != "SUFFICIENT":
                st.caption(e.feedback.suggestion or "미작성 또는 임시 요약")
