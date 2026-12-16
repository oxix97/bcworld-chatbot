import hashlib
import json
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title="리뷰 검증", layout="wide")
st.title("작성 흐름 검증")
st.caption("행동 코드 · 역량 후보 · 질문 상한 검사 | 의미 및 문안 품질은 별도 검토")
for tab, name in zip(
    st.tabs(["개발", "검증", "자유 표현"]), ["development", "validation", "paraphrase"]
):
    with tab:
        dataset = (ROOT / "datasets" / (name + ".jsonl")).read_bytes()
        total = len(dataset.splitlines())
        version = hashlib.sha256(dataset).hexdigest()[:10]
        reports = []
        for file in sorted(ROOT.glob(name + ".*.json")) + [ROOT / (name + ".json")]:
            if file.exists():
                data = json.loads(file.read_text())
                if data["data"] == version:
                    reports.append(data)
        if not reports:
            st.write(f"미실행 {total}건")
        summary = []
        for data in reports:
            rows = data["rows"]
            calls = sum(row.get("attempts", 0) for row in rows)
            summary.append(
                {
                    "모델": data["model"],
                    "추론": data.get("level", "-"),
                    "통과 / 실행": f"{sum(not r['errors'] for r in rows)} / {len(rows)}",
                    "미실행": total - len(rows),
                    "호출 시도": calls,
                    "호출 누적 ms": sum(r.get("elapsed_ms", 0) for r in rows)
                    if calls
                    else None,
                    **{
                        label: sum(r.get(field, 0) for r in rows) if calls else None
                        for label, field in [
                            ("입력", "input_tokens"),
                            ("출력", "output_tokens"),
                            ("추론 토큰", "thinking_tokens"),
                        ]
                    },
                    "코드": data.get("version", "-"),
                    "프롬프트": data["prompt"],
                }
            )
        if summary:
            st.dataframe(summary, hide_index=True)
        st.caption(
            f"데이터 {version} · 동일한 코드 및 프롬프트 버전끼리 비교하세요. 실패한 요청에서는 토큰 수가 누락될 수 있습니다."
        )
        for data in reports:
            with st.expander(
                f"{data['model']} · {data.get('level', '-')} · {data['time']}"
            ):
                st.dataframe(data["rows"], hide_index=True)
