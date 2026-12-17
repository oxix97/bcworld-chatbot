from html import escape

import streamlit as st

from ..domain.models import GRADES, O, P, grade_label


def draft(s, k, run):
    e = s.r.entries[k]
    st.html(
        f'<div class="rowline">{k} · 수집 정보<span class="badge">셀프 평가</span></div>'
    )
    if k != O:
        x = s.r.experiences.get(e.source)
        for label, value in [
            ("확인된 직무 행동", x.action if x else ""),
            ("협업 및 업무 결과", x.result if x else ""),
        ]:
            st.html(
                f'<div class="sheet"><b class="blue">{label}</b><br>{escape(value) or "답변 대기 중"}</div>'
            )
    st.caption(
        {"EDITING": "작성 중", "NEEDS_REVIEW": "재검토 필요", "CONFIRMED": "확인 완료"}[
            e.status
        ]
    )
    if e.feedback.suggestion:
        st.info(e.feedback.suggestion)
    if not e.body:
        st.write("확인한 행동 근거가 생기면 여기에 초안이 표시됩니다.")
        return
    if k in P:
        st.caption(e.title)
        if e.status == "CONFIRMED":
            st.caption(
                "추천 역량  "
                + " · ".join(s.ai.recommend_competencies(s.r.experiences[e.source]))
            )
    if e.quality == "PARTIAL":
        st.warning(
            "입력한 사례 범위의 임시 요약" if k == O else "부분 초안 · 미확인 정보 제외"
        )
    st.markdown("**셀프 코멘트**")
    st.code(e.body, language=None, wrap_lines=True)
    if k == O and e.status == "NEEDS_REVIEW":
        st.warning("연결 항목을 다시 확인한 뒤 종합을 생성하세요.")
        return
    if e.proposal:
        st.warning("수정 제안 · 기존 본문 유지 중")
        st.write(e.proposal)
        if st.button("기존 문안 유지"):
            run("keep")
        if st.button("제안 적용"):
            run("apply")
    elif st.button("표현 수정 제안"):
        run("revise")
    with (
        st.expander("직접 편집"),
        st.form("edit" + k + str(hash(e.body)), clear_on_submit=True),
    ):
        value = st.text_area("코멘트", e.body)
        if st.form_submit_button("편집 적용"):
            run("edit", value)
        st.form_submit_button("취소")
    grades = [None, *GRADES]
    grade = st.selectbox(
        "시연용 등급 · 선택 사항",
        grades,
        index=grades.index(e.grade),
        format_func=lambda x: grade_label(k, x),
        key="grade" + k + e.source,
    )
    if grade != e.grade:
        run("grade", grade or "")
    if e.quality == "PARTIAL":
        if st.button("추가 작성하기"):
            st.info("대화에서 근거를 추가하세요.")
        if st.button("현재 내용으로 완료", type="primary"):
            run("accept")
    elif st.button("문안 확정", type="primary"):
        run("confirm")
