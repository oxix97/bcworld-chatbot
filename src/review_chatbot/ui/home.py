import streamlit as st

from ..domain.models import WRITING_ROLES, C, criteria
from .sidebar import begin


def welcome(run, role, can_change_role):
    st.html(
        '<div class="bar"><span class="tag">STEP 02-A · 셀프 평가 전용</span>역량리뷰 작성 시작<span class="badge">Mock AI</span></div>'
    )
    with st.container(key="welcome"):
        st.html(
            '<div class="hero"><i>✧</i>어떤 역량리뷰를 작성하시겠습니까?<p>본인의 업무 수행 경험과 행동 사례를 이야기해 주시면, AI가 역량별 행동평가기준에 맞춰 셀프 평가 코멘트로 정리해 드립니다.</p></div>'
        )
        selected = st.radio(
            "작성 역할",
            WRITING_ROLES,
            index=WRITING_ROLES.index(role),
            horizontal=True,
            key="writing_role",
            disabled=not can_change_role,
            help="질문 흐름만 바뀌며 실제 권한이나 평가 기준은 바뀌지 않습니다.",
        )
        if can_change_role and selected != role:
            run("role", selected)
        with st.container(key="start"):
            st.button(
                "셀프 평가 시작하기",
                icon=":material/edit_note:",
                on_click=begin,
                width="stretch",
            )
        st.html(
            '<div class="note"><b class="blue">ⓘ　시연 범위 안내</b>'
            '<p>작성 역할은 질문 흐름만 바꿉니다. 실제 조직, 사내 계정 인증, 평가 권한을 확인하지 않습니다. 가상 사례만 입력하세요.</p>'
            '<p>하향 평가 배정·열람 권한은 시연 범위가 아닙니다. 이 화면은 셀프 평가만 작성하며, 평가 단계는 웹 화면에서 고릅니다.</p>'
            '<p>작성 내용은 현재 화면 세션에만 임시 보관합니다. 외부 DB를 사용하지 않으며 Lemonbase·Works 연동이나 실제 평가 제출을 지원하지 않습니다.</p>'
            '<p>화면을 새로고침하거나 연결을 다시 열면 내용이 사라질 수 있습니다. 필요한 문안은 미리 복사하세요.</p></div>'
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
    st.caption("예정된 공통 역량 항목 (7개)")
    st.html(
        "".join(
            f'<div class="line"><span>{"작성 가능" if k in C else "준비 중"}</span>{i}. {k}</div>'
            for i, k in enumerate([*C, *criteria["inactive"]], 1)
        )
    )
    with st.container(key="infofoot"):
        st.html(
            '<div class="sheet">역할은 질문 흐름에만 반영됩니다. 시연의 평가 기준은 동일합니다.</div>'
        )
