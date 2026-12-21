from html import escape

import streamlit as st

from ..domain.models import C, O, P, criteria


def begin():
    st.session_state.started = True


def nav(r, repo):
    active = st.session_state.get("started", False)
    st.html(
        '<div class="brand"><i>✧</i><div>Review<br><small>역량리뷰 AI</small></div></div>'
    )
    st.button(
        "＋ 새 리뷰 작성",
        type="primary",
        width="stretch",
        on_click=repo.reset if active else begin,
    )
    st.caption("셀프 평가 작성 이력")
    key = None
    if active:
        labels = {"CONFIRMED": "✓", "NEEDS_REVIEW": "↻", "EDITING": "·"}
        key = st.radio(
            "작성 항목",
            P + C + [O, "최종 검토"],
            format_func=lambda k: (
                labels[r.entries[k].status] + "  " + k if k in r.entries else k
            ),
            key="page",
            label_visibility="collapsed",
        )
        st.html(
            f'<div class="line">본인 셀프 평가<br><span>{r.count}/7</span><small class="blue">{escape(r.user.role)} · 현재 세션</small></div>'
        )
        with st.expander("역량 기준"):
            st.caption(criteria["version"])
            for k, v in criteria["active"].items():
                st.write(k, " · ", v)
            if criteria["inactive"]:
                st.caption("준비 중 · " + " · ".join(criteria["inactive"]))
        st.button("새 리뷰 · 초기화", on_click=repo.reset)
    else:
        st.html('<div class="line">작성 이력이 없습니다.</div>')
        for level in (1, 2):
            st.caption(f"하향 {level}차 평가 작성 이력")
            st.html(
                '<div class="line" style="border-style:dashed">이 화면은 셀프 평가만 지원합니다. 하향 평가는 웹 화면에서 작성합니다.</div>'
            )
    with st.container(key="foot"):
        st.html(
            f'<div style="font-size:12px;color:#475569"><span style="color:#15803d">●</span> 작성 역할 · {escape(r.user.role)} <span class="blue" style="float:right">셀프 전용</span></div>'
        )
    return key
