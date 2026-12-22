import json
import subprocess
import sys
from pathlib import Path
from runpy import run_path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".github" / "scripts" / "pr_rules.py"
TEMPLATE = (ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md").read_text(encoding="utf-8")
BODY = TEMPLATE.replace("#이슈번호", "#171")
BRANCH = "feature/#171-pr-rules-check"
COMMITS = ["feat: PR 규칙 검사 추가"]


def problems(head=BRANCH, base="develop", body=BODY, commits=COMMITS):
    return run_path(str(SCRIPT))["problems"](head, base, body, commits)


def test_pr_following_rules_has_no_problems():
    assert problems() == []


@pytest.mark.parametrize("head", ["feature/#1-a", "fix/#160-quantity-units"])
def test_accepts_branch_with_issue_number(head):
    assert problems(head=head) == []


@pytest.mark.parametrize(
    "head",
    ["feature/gitignore-local-secrets", "feature/171-check", "docs/#171-check", "fix/#171", "develop", "revert-rules"],
)
def test_rejects_branch_without_type_or_issue_number(head):
    found = problems(head=head)
    assert len(found) == 1 and head in found[0]


@pytest.mark.parametrize("prefix", ["feat", "fix", "test", "docs"])
def test_accepts_commit_prefix(prefix):
    assert problems(commits=[f"{prefix}: 요약"]) == []


@pytest.mark.parametrize("subject", ["chore: 정리", "feat 요약", "feat:", "요약만 씀"])
def test_rejects_only_the_wrong_commit(subject):
    found = problems(commits=[*COMMITS, subject])
    assert len(found) == 1 and subject in found[0]


def test_rejects_body_missing_template_heading():
    heading = "## ✅ 테스트 계획 (Test Plan)"
    found = problems(body=BODY.replace(heading, ""))
    assert len(found) == 1 and heading in found[0]


def test_accepts_body_edited_on_github_web():
    assert problems(body=BODY.replace("\n", "\r\n")) == []


def test_rejects_body_without_related_issue_number():
    # 다른 항목에 적은 번호는 관련 이슈로 보지 않는다.
    found = problems(body=TEMPLATE.replace("주요 변경 사항 1", "#149 후속"))
    assert len(found) == 1 and "관련 이슈" in found[0]


def test_empty_body_is_reported_without_crashing():
    assert problems(body=None)


@pytest.mark.parametrize(("head", "base"), [("develop", "main"), ("main", "develop")])
def test_pr_between_develop_and_main_is_exempt(head, base):
    assert problems(head, base, "반영합니다.", ["chore: 예전 커밋"]) == []


def test_github_revert_button_pr_is_exempt():
    head = "revert-172-feature/#171-pr-rules-check"
    assert problems(head, body="Reverts #172", commits=['Revert "feat: 추가"']) == []


def test_other_branch_to_main_is_checked():
    assert problems(head="hotfix", base="main")


@pytest.mark.parametrize(("subject", "code"), [("feat: 추가", 0), ("추가", 1)])
def test_script_reads_event_and_commits(tmp_path, subject, code):
    def git(*args):
        cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args]
        return subprocess.run(cmd, cwd=tmp_path, check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "검사 대상이 아닌 이전 커밋")
    base = git("rev-parse", "HEAD")
    git("commit", "-q", "--allow-empty", "-m", subject)
    pr = {
        "head": {"ref": BRANCH, "sha": git("rev-parse", "HEAD")},
        "base": {"ref": "develop", "sha": base},
        "body": BODY,
    }
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": pr}), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(event)],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == code, result.stderr
    assert (subject in result.stdout) == bool(code)
