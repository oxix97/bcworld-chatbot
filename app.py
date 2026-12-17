from pathlib import Path

import streamlit as st

from review_chatbot.services.review import ReviewService, RoleChangeLocked
from review_chatbot.storage.session import SessionRepository
from review_chatbot.ui.chat import chat
from review_chatbot.ui.draft import draft
from review_chatbot.ui.home import status, welcome
from review_chatbot.ui.sidebar import nav
from review_chatbot.ui.summary import summary

st.set_page_config(page_title="리뷰 노트", layout="wide")
repo = SessionRepository(st.session_state)
s = ReviewService(repo.read())
st.html(Path(__file__).parent / "src/review_chatbot/ui/layout.css")
active = st.session_state.get("started", False)
rail, left, right = st.columns([240, 598, 562] if active else [240, 512, 648], gap=None)
with rail, st.container(key="rail"):
    page = nav(s.r, repo)
k = page or "성과 1"


def run(*args, **kwargs):
    try:
        code = s.run(k, *args, **kwargs)
        if code in ["MASK", "REDIRECT"]:
            st.session_state.notice = (
                "민감정보를 제거하고 다시 입력하세요."
                if code == "MASK"
                else "본인이 실제 수행한 업무만 작성하세요. 등급은 직접 선택합니다."
            )
        repo.save(s.r)
    except RoleChangeLocked as exc:
        st.session_state.notice = str(exc)
    except (ValueError, TypeError, OSError, RuntimeError, AssertionError) as exc:
        st.session_state.notice = (
            str(exc)
            if type(exc) is ValueError
            else "처리에 실패했습니다. 기존 문안을 유지합니다."
        )
    st.rerun()


with left, st.container(key="center"):
    if msg := st.session_state.pop("notice", None):
        st.warning(msg)
    if not page:
        welcome(run, s.r.user.role, s.r.role_change_allowed)
    elif k == "최종 검토":
        st.html('<div class="bar"><span class="tag">STEP 07</span>최종 검토</div>')
        st.write("오른쪽에서 확정한 문안과 등급을 확인하세요.")
        for label, e in s.r.entries.items():
            st.write(("✓ " if e.status == "CONFIRMED" else "· ") + label)
    else:
        chat(s, k, run)
with right, st.container(key="info"):
    if not page:
        status()
    elif k == "최종 검토":
        summary(s.r)
    else:
        draft(s, k, run)
