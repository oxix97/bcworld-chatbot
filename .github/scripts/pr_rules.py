"""PR의 브랜치 이름, 커밋 메시지, 본문이 저장소 규칙을 따르는지 검사합니다."""

import json
import re
import subprocess
import sys
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / "PULL_REQUEST_TEMPLATE.md"


def headings(text):
    return [line.strip() for line in text.splitlines() if line.startswith("## ")]


def problems(head, base, body, commits):
    # 두 기본 브랜치 사이의 PR과 GitHub Revert 버튼으로 만든 PR은 형식을 고를 수 없다.
    if {head, base} == {"develop", "main"} or re.match(r"revert-\d+-", head):
        return []
    body = body or ""
    found = []
    if not re.fullmatch(r"(feature|fix)/#\d+-\S+", head):
        found.append(f"브랜치 이름은 feature/#이슈번호-요약 또는 fix/#이슈번호-요약이어야 합니다: {head}")
    for subject in commits:
        if not re.match(r"(feat|fix|test|docs): \S", subject):
            found.append(f"커밋은 feat:, fix:, test:, docs: 중 하나로 시작해야 합니다: {subject}")
    present = headings(body)
    for heading in headings(TEMPLATE.read_text(encoding="utf-8")):
        if heading not in present:
            found.append(f"PR 본문에 템플릿 항목이 없습니다: {heading}")
    related = re.search(r"^## [^\n]*관련 이슈.*?(?=^## |\Z)", body, re.MULTILINE | re.DOTALL)
    if related and not re.search(r"#\d+", related[0]):
        found.append("PR 본문의 관련 이슈에 이슈 번호를 적으세요. 예: Closed #171")
    return found


def main(event_path):
    pr = json.loads(Path(event_path).read_text(encoding="utf-8"))["pull_request"]
    log = ["git", "log", "--no-merges", "--format=%s", f"{pr['base']['sha']}..{pr['head']['sha']}"]
    commits = subprocess.run(log, check=True, capture_output=True, encoding="utf-8").stdout.splitlines()
    found = problems(pr["head"]["ref"], pr["base"]["ref"], pr["body"], commits)
    for problem in found:
        print(f"- {problem}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
