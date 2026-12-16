def check(e, x, accept):
    if not e.body or e.proposal or (x and x.conflict):
        raise ValueError("미확인 사실이나 수정 제안을 먼저 검토하세요.")
    if e.quality != "SUFFICIENT" and not accept:
        raise ValueError("부족한 근거를 확인하세요.")
