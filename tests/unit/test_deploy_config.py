import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_vercel_json_deploys_only_main_branch():
    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))

    assert config["installCommand"] == "npm --prefix web ci"
    assert config["buildCommand"] == "npm --prefix web run build"
    assert config["outputDirectory"] == "web/dist"
    # 위에서부터 처음 맞는 규칙을 씁니다. 개발 주소만 시험용 서버로 가고 나머지는 운영 서버로 갑니다(#292).
    assert config["rewrites"] == [
        {
            "source": "/api/review",
            "has": [{"type": "host", "value": "bcworldchatbot.vercel.app"}],
            "destination": "https://stockwellness.duckdns.org/bcworldchatbot-dev/api/review",
        },
        {
            "source": "/api/review",
            "destination": "https://stockwellness.duckdns.org/bcworldchatbot/api/review",
        },
    ]

    enabled = config.get("git", {}).get("deploymentEnabled", {})
    assert enabled.get("*") is False
    assert enabled.get("main") is True
    assert "develop" not in enabled or enabled["develop"] is False


def test_ci_workflow_validates_develop_and_main_without_backend_cd():
    workflow_path = ROOT / ".github" / "workflows" / "ci.yml"
    assert workflow_path.is_file(), "GitHub Actions CI 워크플로가 있어야 합니다."

    text = workflow_path.read_text(encoding="utf-8")
    assert "pull_request:" in text
    assert "push:" in text
    assert "develop" in text
    assert "main" in text
    assert "uv run pytest -q" in text
    assert "uv run ruff check ." in text
    assert "npm --prefix web ci" in text
    assert "npm --prefix web run build" in text

    # 백엔드는 수동 배포를 유지하므로 원격 배포/컨테이너 푸시 단계가 없어야 합니다.
    assert "docker/build-push-action" not in text
    assert "ghcr.io" not in text
    assert "/home/" not in text


def test_production_deploy_runs_only_for_production_tags_with_pinned_cli():
    text = (ROOT / ".github" / "workflows" / "production-tag.yml").read_text(encoding="utf-8")

    # on 블록 전체를 대조해 다른 태그, 브랜치, 수동 실행이 추가되면 실패하게 합니다.
    assert "\non:\n  push:\n    tags:\n      - 'production-*'\njobs:\n" in text
    assert re.search(r"vercel@\d+\.\d+\.\d+\n", text)
