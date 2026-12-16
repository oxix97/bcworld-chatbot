import re


def missing(x, skill, recs):
    if not (x.situation or x.action):
        return "업무"
    if not x.action:
        return "행동"
    if skill and skill not in recs:
        return skill
    personal = x.action.rsplit("저는 ", 1)[-1]
    if (
        skill == "문제해결능력"
        and "분류" in personal
        and not re.search(
            "분석|제안|파악|조치|개선안|발견|확인|공유|전달|만들|제작|배포", personal
        )
    ):
        return skill
    if skill == "전문성" and re.fullmatch(
        r"(?:제가 |저는 )?(?:업무|전표|자료|증빙)(?:를|을)?\s*(?:검토|대조|확인)(?:했습니다|했어요|함)[.]?",
        personal,
    ):
        return skill
    if not x.result:
        return "결과"
