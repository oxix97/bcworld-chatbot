import streamlit as st

from ..domain.models import C, criteria
from .sidebar import begin


def welcome(run):
    st.html(
        '<div class="bar"><span class="tag">STEP 02-A · 셀프 평가 전용</span>역량리뷰 작성 시작<span class="badge">Mock AI</span></div>'
    )
    with st.container(key="welcome"):
        st.html(
            '<div class="hero"><i>✧</i>어떤 역량리뷰를 작성하시겠습니까?<p>본인의 업무 수행 경험과 행동 사례를 이야기해 주시면, AI가 역량별 행동평가기준에 맞춰 셀프 평가 코멘트로 정리해 드립니다.</p></div>'
        )
        with st.container(key="start"):
            st.button(
                "셀프 평가 시작하기",
                icon=":material/edit_note:",
                on_click=begin,
                width="stretch",
            )
        st.html(
            '<div class="note"><b class="blue">ⓘ　현재 계정 권한 안내</b><br>가상 부서 팀원의 셀프 평가만 진행할 수 있습니다. 가상 사례로 성과와 역량을 작성한 뒤 종합평가를 검토하세요.</div>'
        )
    with st.container(key="compose"):
        if t := st.chat_input("수행한 업무 경험을 입력해 주세요."):
            begin()
            run("chat", t)
        st.caption("Enter로 전송 · Shift + Enter로 줄바꿈　|　가상 사례 전용")


def status():
    st.html(
        '<div class="rowline">역량리뷰 작성 현황<span class="badge">대기 중</span></div><div class="sheet" style="text-align:center;margin:24px 0 10px;padding:28px 14px"><div class="hero"><i>▤</i></div><b>아직 선택된 평가가 없습니다</b><br>셀프 평가를 시작하면 행동평가기준과 코멘트 초안이 표시됩니다.</div>'
    )
    st.caption("예정된 팀원 역량 항목 (7개)")
    st.html(
        "".join(
            f'<div class="line"><span>{"작성 가능" if k in C else "준비 중"}</span>{i}. {k}</div>'
            for i, k in enumerate([*reversed(C), *criteria["inactive"]], 1)
        )
    )
    with st.container(key="infofoot"):
        st.html(
            '<div class="sheet">이 화면은 셀프 평가 권한만 있는 팀원 계정의 초기 상태입니다.</div>'
        )
