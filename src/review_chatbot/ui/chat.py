from html import escape

import streamlit as st

from ..domain.models import C, O, P
from ..examples import EXAMPLES


def chat(s, k, run):
    e = s.r.entries[k]
    st.html(
        f'<div class="bar"><span class="tag">STEP 04-A · 셀프 평가</span>{k} 작성 대화<span class="badge">{escape(s.r.user.role)} · Mock AI</span></div>'
    )
    if k == O:
        st.write("확인한 항목을 업무별로 한 번씩 요약합니다.")
        st.write(" · ".join(s.confirmed(P + C)) or "확인한 항목이 없습니다.")
        if st.button("종합 생성", type="primary"):
            run("overall")
        return
    if k in C:
        for p in s.confirmed(P):
            x = s.r.experiences[s.r.entries[p].source]
            st.caption(
                p
                + " · "
                + ("추천  " if k in s.ai.recommend_competencies(x) else "")
                + x.action
            )
            if st.button(p + " 활용"):
                run("link", source=p)
        if st.button("새 사례로 교체"):
            run("new")
    if k in P:
        with st.expander("가상 예시 · 순서대로 클릭"):
            for t in EXAMPLES[P.index(k)]:
                if st.button(t):
                    run("chat", t)

    def bot(message):
        st.html(
            f'<div class="bot"><i>✧</i><div><small>역량리뷰 AI · 셀프 평가 질문</small>{escape(message)}</div></div>'
        )

    bot(
        "팀 운영에서 직접 내린 판단이나 취한 조치가 있었나요? 팀이 한 일과 나누어 적어 주세요."
        if s.r.user.role == "직책자"
        else "직접 맡은 업무와 경험을 들려주세요."
    )
    for turn in e.turns:
        st.html(f'<div class="response">{escape(turn.message)}</div>')
        bot(turn.reply)
    if e.body:
        st.html(
            f'<div class="note"><b class="blue">{k} 셀프 평가 코멘트 초안</b><br>{escape(e.body)}</div>'
        )
    if e.source:
        with st.expander(
            f"추가 질문 {len(s.r.experiences[e.source].asked)}/3 · 대화 옵션"
        ):
            if st.button("건너뛰기"):
                run("skip")
            if st.button("피드백 요청"):
                run("feedback")
    with st.container(key="compose"):
        if t := st.chat_input("업무 경험 또는 정정 내용", key="input" + k):
            run("chat", t)
