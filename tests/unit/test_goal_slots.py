"""목표 수만큼 성과 칸을 쓰고, 이미 쓴 글이 자기 목표를 따라가는지 봅니다. 사례는 모두 가상입니다(#306)."""

import pytest

from review_chatbot.domain.models import (
    ALL_COMPETENCIES,
    LEAD_ROLE,
    OFF_GOAL,
    C,
    Goal,
    O,
    P,
    WorkLine,
)
from review_chatbot.services import goal_cards
from review_chatbot.services.review import ReviewService, RoleChangeLocked

FIRST, SECOND, THIRD = "성과 1", "성과 2", "성과 3"
WORK = (
    "제가 가상 공방 재고표에 새 도구를 처음 적용하고 변경 사항을 참여자에게 공유해 정리 시간이 줄었습니다.",
    "제가 가상 동아리 신청서의 반려 사유를 기한 안에 분류해 누락 신청서를 찾았습니다.",
    "제가 가상 전시 안내문을 새로 만들어 관람 문의가 줄었습니다.",
)
SHARING, CHALLENGE, DUTY = "커뮤니케이션", "도전성", "책임감"


def goal(name, **cells):
    return Goal(text=name, name=name, **cells)


def goals_of(*names):
    return [goal(name) for name in names]


def started(*goals):
    s = ReviewService()
    s.run(FIRST, "goals", goals=list(goals))
    return s


def answered(s, key, text):
    """줄이 없는 카드에 답하면 한 일 줄이 되고, 분석을 거쳐 초안이 나옵니다."""
    s.run(key, text=text)
    s.run(key, "analyze")


def written(*goals, confirm=True):
    """목표마다 한 일을 적고 확정한 리뷰입니다."""
    s = started(*goals)
    for key, text in zip(s.r.slots, WORK, strict=False):
        answered(s, key, text)
        if confirm:
            s.run(key, "accept")
    return s


def finished(*goals):
    """성과, 역량, 종합까지 확정한 리뷰입니다. 책임감은 둘째 목표의 업무에 연결합니다."""
    s = written(*goals)
    s.run(DUTY, "link", source=SECOND)
    s.run(DUTY, "accept")
    s.run(O, "overall")
    s.run(O, "accept")
    return s


def snapshot(s):
    return s.r.model_dump()


# 성과 칸


def test_slots_follow_goals():
    s = ReviewService()
    assert s.r.slots == P
    s.run(FIRST, "goals", goals=goals_of("가"))
    assert s.r.slots == [FIRST]
    s.run(FIRST, "goals", goals=goals_of(*"가나다라마"))
    assert s.r.slots == [f"성과 {n}" for n in range(1, 6)]
    assert list(s.r.entries) == [*s.r.slots, *C, O]


def test_each_slot_belongs_to_its_goal():
    first, second = goals_of("재고 정리", "신청서 점검")
    s = started(first, second)
    for key, owner in ((FIRST, first), (SECOND, second)):
        [x] = s.works(key)
        assert s.r.entries[key].goal_id == x.goal_id == owner.id
        assert s.r.entries[key].title == x.title == x.goal_name == owner.name


def test_sixth_goal_is_refused():
    s = started(*goals_of("가", "나"))
    before = snapshot(s)
    with pytest.raises(ValueError, match="목표는 5개까지 적을 수 있습니다."):
        s.run(FIRST, "goals", goals=goals_of(*"가나다라마바"))
    assert snapshot(s) == before


@pytest.mark.parametrize("bad", [
    lambda: [Goal(id="g", name="가"), Goal(id="g", name="나")], lambda: [Goal(id=OFF_GOAL, name="가")],
    lambda: [Goal(id="확인", name="가")], lambda: [goal("  ")],
])  # fmt: skip
def test_list_that_cannot_be_told_apart_is_refused(bad):
    s = started(*goals_of("가"))
    before = snapshot(s)
    with pytest.raises(ValueError):
        s.run(FIRST, "goals", goals=bad())
    assert snapshot(s) == before


def test_sync_twice_changes_nothing():
    s = finished(*goals_of("재고 정리", "신청서 점검"))
    before = snapshot(s)
    goal_cards.sync(s)
    assert snapshot(s) == before


def test_no_goals_on_a_new_review_changes_nothing():
    s = ReviewService()
    s.run(FIRST, "goals", goals=[])
    assert s.r.slots == P and s.r.role_change_allowed


# 글이 목표를 따라가는지


def test_confirmed_text_follows_its_goal():
    first, second = goals_of("재고 정리", "신청서 점검")
    s = finished(first, second)
    s.run(FIRST, "grade", "A")
    s.run(SECOND, "grade", "B")
    body, overall = s.r.entries[SECOND].body, s.r.entries[O].body

    s.run(FIRST, "goals", goals=[second, first])

    entries = s.r.entries
    assert (entries[FIRST].grade, entries[FIRST].status) == ("B", "CONFIRMED")
    assert (entries[SECOND].grade, entries[SECOND].status) == ("A", "CONFIRMED")
    assert (entries[FIRST].title, entries[FIRST].body) == ("신청서 점검", body)
    assert entries[DUTY].source == entries[FIRST].source
    assert entries[DUTY].status == entries[O].status == "CONFIRMED"
    assert set(entries[O].sources) == {FIRST, SECOND, DUTY}
    assert entries[O].body == overall


def test_goal_added_in_front_moves_the_rest():
    first, second = goals_of("재고 정리", "신청서 점검")
    s = finished(first, second)
    s.run(FIRST, "goals", goals=[goal("안내문 정비"), first, second])
    entries = s.r.entries
    assert [entries[k].title for k in s.r.slots] == ["안내문 정비", "재고 정리", "신청서 점검"]
    assert (entries[FIRST].body, entries[FIRST].status) == ("", "EDITING")
    assert set(entries[O].sources) == {SECOND, THIRD, DUTY}
    assert s.overall_scope()["pending"][0] == FIRST


def test_removed_goal_returns_its_lines():
    first, second = goals_of("재고 정리", "신청서 점검")
    s = started(first, second)
    s.r.lines = [
        WorkLine(text="재고표를 고침", place=first.id),
        WorkLine(text="신청서를 분류함", place=second.id),
        WorkLine(text="창고를 정리함", place=OFF_GOAL),
    ]
    s.run(FIRST, "goals", goals=[second])
    assert [line.place for line in s.r.lines] == ["확인", second.id, OFF_GOAL]


def test_removed_goal_leaves_no_broken_links():
    first, second = goals_of("재고 정리", "신청서 점검")
    s = finished(first, second)
    s.run(SHARING, "link", source=FIRST)
    s.run(SHARING, "accept")
    s.run(O, "overall")
    s.run(O, "accept")

    s.run(FIRST, "goals", goals=[first])

    entries = s.r.entries
    assert s.r.slots == [FIRST]
    assert entries[DUTY].status == entries[O].status == "NEEDS_REVIEW"
    assert entries[FIRST].status == entries[SHARING].status == "CONFIRMED"
    assert set(entries[O].sources) == {FIRST, SHARING, DUTY}
    # 연결한 역량은 남은 업무로 계속 쓸 수 있다
    assert entries[DUTY].source in s.r.experiences
    s.run(DUTY, "accept")
    s.run(DUTY, text="제가 신청서 기준표도 만들었습니다.")
    s.run(DUTY, "accept")
    s.run(O, "overall")
    s.run(O, "accept")
    assert s.competency_recommendations() is not None


def test_goal_without_text_is_removed_quietly():
    first, second = goals_of("재고 정리", "신청서 점검")
    s = finished(first, second)
    s.run(FIRST, "goals", goals=[first, second, goal("안내문 정비")])
    s.run(FIRST, "goals", goals=[first, second])
    assert s.r.entries[O].status == s.r.entries[DUTY].status == "CONFIRMED"
    assert len(s.r.experiences) == 2


def test_removing_every_goal_starts_over():
    s = started(*goals_of("가", "나", "다"))
    s.run(FIRST, "goals", goals=[])
    assert s.r.slots == P
    assert s.r.experiences == {} and s.r.role_change_allowed
    s.run(FIRST, "import", "- 재고표를 정비함\n- 신청서를 분류함")
    assert s.r.import_ids


def test_restored_goal_is_judged_on_its_own_card():
    training = goal("신입 교육 참여", target="40", unit="명")
    second = goal("신청서 점검")
    s = started(training, second)
    answered(s, FIRST, SHORT)
    s.run(FIRST, "accept")
    answered(s, SECOND, WORK[1])
    s.run(SECOND, "accept")
    s.run(SHARING, "link", source=FIRST)
    [linked] = s.works(SHARING)

    s.run(FIRST, "goals", goals=[second])
    s.run(FIRST, "goals", goals=[training, second])
    # 역량이 쓰던 업무를 되살리므로 같은 목표의 업무가 둘이 되지 않는다
    assert [x.id for x in s.r.experiences.values() if x.goal_id == training.id] == [linked.id]
    # 목표를 지울 때 '정해 주세요'로 간 한 일을 다시 둔다
    lines = [line.model_copy(update={"place": training.id}) if line.text == SHORT else line for line in s.r.lines]
    s.run(FIRST, "lines", lines=lines)
    s.run(FIRST, "analyze")
    assert "28명" in s.r.entries[FIRST].body and s.r.entries[FIRST].status == "EDITING"

    s.run(FIRST, "goals", goals=[training.model_copy(update={"target": "9"}), second])
    [x] = s.works(FIRST)
    assert (x.goal, s.achievement_rate(FIRST)["shortfall"]) == ("9", False)
    assert "미달" not in s.r.entries[FIRST].body


# 목표를 고쳤을 때


def test_new_name_changes_only_the_title():
    first, second = goals_of("재고 정리", "신청서 점검")
    s = finished(first, second)
    body = s.r.entries[FIRST].body
    s.run(FIRST, "goals", goals=[first.model_copy(update={"name": "재고표 새로 만들기"}), second])
    entry = s.r.entries[FIRST]
    assert (entry.title, entry.body, entry.status) == ("재고표 새로 만들기", body, "CONFIRMED")
    assert s.works(FIRST)[0].goal_name == "재고표 새로 만들기"
    assert s.r.entries[O].status == "CONFIRMED"


SHORT = "제가 안내문을 새로 썼습니다. 신입 교육에 28명이 참여했습니다."


def short_card():
    training = goal("신입 교육 참여", target="40", unit="명")
    s = started(training)
    answered(s, FIRST, SHORT)
    s.run(FIRST, "accept")
    assert "40명" in s.r.entries[FIRST].body
    return s, training


@pytest.mark.parametrize("changed, shortfall", [({"target": "50"}, True), ({"direction": "이하"}, False)])
def test_new_target_is_judged_again(changed, shortfall):
    s, training = short_card()
    s.run(FIRST, "goals", goals=[training.model_copy(update=changed)])
    entry = s.r.entries[FIRST]
    assert entry.status == "NEEDS_REVIEW"
    assert s.achievement_rate(FIRST)["shortfall"] is shortfall
    assert "목표 40명 이상" not in entry.body + entry.achievement
    assert ("50명" in entry.body) == shortfall


def test_text_written_by_hand_gets_a_proposal():
    s, training = short_card()
    by_hand = "신입 교육 참여는 목표 40명 대비 실적 28명으로 미달했습니다. 제가 안내문을 새로 썼습니다."
    s.run(FIRST, "edit", by_hand)
    s.run(FIRST, "accept")
    s.run(FIRST, "goals", goals=[training.model_copy(update={"target": "50"})])
    entry = s.r.entries[FIRST]
    third = "목표 50명 이상 대비 실적은 28명으로 목표에 미치지 못했습니다."
    assert (entry.body, entry.proposal, entry.status) == (f"{third} {by_hand}", "", "NEEDS_REVIEW")
    # 이룸으로 뒤집히면 바꾼 글을 제안하고 고르게 한다
    s.run(FIRST, "goals", goals=[training.model_copy(update={"target": "20"})])
    entry = s.r.entries[FIRST]
    fourth = "목표 20명 이상 대비 실적은 28명으로 목표를 달성했습니다."
    assert (entry.body, entry.proposal) == (f"{third} {by_hand}", f"{fourth} {by_hand}")


@pytest.mark.parametrize("target, unit, kept", [
    ("2시간", "시간", ("2", "시간")), ("2시간", "", ("2", "시간")), ("두 시간", "시간", ("2", "시간")),
    ("1억 2천만", "원", ("120,000,000", "원")), ("30억", "원", ("30", "억원")), ("40", "명", ("40", "명")),
    ("2.5", "시간", ("2.5", "시간")), ("3", "영업일", ("3", "영업일")), ("", "", ("", "")),
])  # fmt: skip
def test_cell_is_split(target, unit, kept):
    [g] = started(goal("월 마감", target=target, unit=unit)).r.goals
    assert (g.target, g.unit) == kept
    [g] = started(goal("월 마감", baseline=target, unit=unit)).r.goals
    assert (g.baseline, g.unit) == kept


def test_both_cells_share_the_unit():
    for cells in ({"baseline": "3시간", "target": "2"}, {"baseline": "3", "target": "두 시간"}):
        [g] = started(goal("월 마감", **cells)).r.goals
        assert (g.baseline, g.target, g.unit) == ("3", "2", "시간")


@pytest.mark.parametrize("target, unit", [
    ("두 시간 반", "시간"), ("2시간 반", ""), ("2시간 이하", "시간"), ("2시간", "분"), ("약 2", "시간"), ("상위권", ""),
    ("1시간 30분", ""), ("1억 2천 5백만", "원"), ("2~3", "시간"), ("2", "2시간"),
])  # fmt: skip
def test_cell_without_a_plain_number_is_refused(target, unit):
    first = goal("월 마감", target="3", unit="시간")
    s = started(first)
    before = snapshot(s)
    with pytest.raises(ValueError, match="^목표값에는 숫자만 적어 주세요. 수치가 없는 목표는 비워 두세요.$"):
        s.run(FIRST, "goals", goals=[first.model_copy(update={"target": target, "unit": unit})])
    with pytest.raises(ValueError, match="^기준값에는 숫자만 적어 주세요."):
        s.run(FIRST, "goals", goals=[goal("월 마감", baseline=target, unit=unit)])
    assert snapshot(s) == before


def test_grade_in_a_cell_is_refused():
    # 등급은 숫자인지 보기 전에 금지 정보 검사에서 막힌다
    with pytest.raises(ValueError):
        started(goal("협력사 평가", target="A등급"))


def test_cells_of_two_units_are_refused():
    with pytest.raises(ValueError, match="기준값"):
        started(goal("월 마감", baseline="90분", target="1시간"))


def test_checking_a_guess_changes_no_text():
    first = goal("재고 정리", target="2", unit="시간", direction="이하", guessed=True)
    s = finished(first, goal("신청서 점검"))
    s.run(FIRST, "goals", goals=[first.model_copy(update={"guessed": False, "due": "12월"}), s.r.goals[1]])
    assert not s.r.goals[0].guessed
    assert s.r.entries[FIRST].status == s.r.entries[O].status == "CONFIRMED"


# 적지 않음


def test_skipped_items_do_not_hold_back_the_rest():
    s = written(*goals_of("재고 정리", "신청서 점검", "안내문 정비"), confirm=False)
    s.run(FIRST, "accept")
    s.run(SECOND, "accept")
    assert s.competency_recommendations() is None
    s.run(THIRD, "leave")
    plan = s.competency_recommendations()
    assert plan and {item["source"] for item in plan["items"]} <= {FIRST, SECOND, None}

    linked = {SHARING: FIRST, DUTY: SECOND}
    for name, source in linked.items():
        s.run(name, "link", source=source)
        s.run(name, "accept")
    s.run(O, "overall")
    assert s.overall_scope()["partial"] is True
    for name in C:
        if name not in linked:
            s.run(name, "leave")
    s.run(O, "overall")
    assert s.overall_scope()["partial"] is False
    assert s.r.entries[O].quality == "SUFFICIENT"
    assert "안내문" not in s.r.entries[O].body


def test_recommendations_need_a_confirmed_performance():
    s = written(*goals_of("재고 정리", "신청서 점검"), confirm=False)
    s.run(FIRST, "leave")
    s.run(SECOND, "leave")
    assert s.competency_recommendations() is None
    s.run(SECOND, "reopen")
    s.run(SECOND, "accept")
    assert s.competency_recommendations() is not None


def test_leave_and_reopen_keep_the_text():
    s = finished(*goals_of("재고 정리", "신청서 점검"))
    body = s.r.entries[FIRST].body
    s.run(FIRST, "leave")
    entry = s.r.entries[FIRST]
    assert (entry.status, entry.body) == ("SKIPPED", body)
    # 종합에 쓴 글을 빼면 종합도 다시 본다
    assert s.r.entries[O].status == "NEEDS_REVIEW"
    s.run(FIRST, "reopen")
    assert (s.r.entries[FIRST].status, s.r.entries[FIRST].body) == ("EDITING", body)
    s.run(FIRST, "accept")
    assert s.settled(FIRST)


def test_reopen_leaves_other_states_alone():
    s = finished(*goals_of("재고 정리", "신청서 점검"))
    s.run(FIRST, "reopen")
    assert s.r.entries[FIRST].status == "CONFIRMED"


@pytest.mark.parametrize("op", ["leave", "reopen"])
def test_overall_cannot_be_left(op):
    with pytest.raises(ValueError):
        started(*goals_of("가")).run(O, op)


def test_writing_in_a_skipped_item_opens_it_again():
    s = started(*goals_of("재고 정리"))
    s.run(FIRST, "leave")
    answered(s, FIRST, WORK[0])
    assert s.r.entries[FIRST].status == "EDITING" and s.r.entries[FIRST].body


# 역량 한 번에 확정


def drafted():
    s = written(*goals_of("재고 정리", "신청서 점검"))
    s.run(ALL_COMPETENCIES, "link_all", f"{CHALLENGE}\n{DUTY}\n{SHARING}")
    return s


def test_confirm_all_confirms_only_named_and_drafted():
    s = drafted()
    s.run(ALL_COMPETENCIES, "confirm_all", f"{CHALLENGE}\n{DUTY}\n")
    assert s.confirmed(C) == [k for k in C if k in (CHALLENGE, DUTY)]
    before = snapshot(s)
    for names in (f"{SHARING}\n전문성", "리더십", "", FIRST):
        with pytest.raises(ValueError):
            s.run(ALL_COMPETENCIES, "confirm_all", names)
        assert snapshot(s) == before


def test_confirm_all_takes_partial_and_changed_drafts():
    s = started(*goals_of("재고 정리", "신청서 점검"))
    # 둘째 업무는 결과를 적지 않아 질문이 남는다
    for key, text in ((FIRST, WORK[0]), (SECOND, "제가 가상 신청서의 반려 사유를 기한 안에 분류했습니다.")):
        answered(s, key, text)
        s.run(key, "accept")
    s.run(ALL_COMPETENCIES, "link_all", f"{DUTY}\n{SHARING}")
    s.run(SHARING, "accept")
    s.run(FIRST, text="제가 재고표 사용 안내도 만들었습니다.")
    states = {k: (s.r.entries[k].status, s.r.entries[k].quality) for k in (DUTY, SHARING)}
    assert states == {DUTY: ("EDITING", "PARTIAL"), SHARING: ("NEEDS_REVIEW", "PARTIAL")}
    s.run(ALL_COMPETENCIES, "confirm_all", f"{DUTY}\n{SHARING}")
    assert s.confirmed(C) == [k for k in C if k in (DUTY, SHARING)]


@pytest.mark.parametrize("left", ["초안 없음", "수정 제안", "수치 충돌"])
def test_confirm_all_is_refused_as_a_whole(left):
    s = drafted()
    entry = s.r.entries[DUTY]
    if left == "초안 없음":
        entry.body = ""
    elif left == "수정 제안":
        entry.proposal = "제가 기한 안에 분류했습니다."
    else:
        s.r.experiences[entry.source].conflict = True
    before = snapshot(s)
    with pytest.raises(ValueError, match=DUTY):
        s.run(ALL_COMPETENCIES, "confirm_all", f"{SHARING}\n{DUTY}")
    assert snapshot(s) == before


# 섞이지 않게 막는 것


@pytest.mark.parametrize("key, op, text, source", [
    (FIRST, "import", "- 재고표를 정비함", ""), (FIRST, "assign", "", "x"), (FIRST, "merge", "x", "y"),
    (FIRST, "group", "", "x"), (FIRST, "goal", "재고 정리", ""),
])  # fmt: skip
def test_old_paste_commands_are_refused_with_goals(key, op, text, source):
    s = started(*goals_of("가"))
    before = snapshot(s)
    with pytest.raises(ValueError, match="목표"):
        s.run(key, op, text, source)
    assert snapshot(s) == before


def test_role_and_stage_are_locked_once_goals_exist():
    s = ReviewService()
    s.run(FIRST, "role", LEAD_ROLE)
    s.run(FIRST, "goals", goals=goals_of("가"))
    for op, text in (("role", "팀원"), ("stage", "하향 1차")):
        with pytest.raises(RoleChangeLocked):
            s.run(FIRST, op, text)


def test_goals_are_refused_once_the_old_way_is_used():
    # 두 방식이 섞이면 이미 쓴 성과가 사라진다
    s = ReviewService()
    s.run(SECOND, text=WORK[0])
    before = snapshot(s)
    with pytest.raises(ValueError, match="새 리뷰"):
        s.run(FIRST, "goals", goals=goals_of("가"))
    assert snapshot(s) == before
