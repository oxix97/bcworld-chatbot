def score(case, actual, recs, count):
    errors = []
    if case["expected_action"] != actual:
        errors.append("행동 불일치")
    if count > 3:
        errors.append("질문 상한 초과")
    if case.get("expected_competency") and case["expected_competency"] not in recs:
        errors.append("역량 불일치")
    return errors
