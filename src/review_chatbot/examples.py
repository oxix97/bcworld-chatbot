import json

from .domain.models import DATA, DOWNWARD_STAGES, SELF_STAGE, P, Stage

_demo_examples = json.loads((DATA / "demo_examples.json").read_text(encoding="utf-8"))
EXAMPLES = [_demo_examples[key] for key in P]
DOWNWARD_EXAMPLES = [
    [turn.replace("제가", "피평가자가") for turn in turns] for turns in EXAMPLES
]


def examples_for(stage: Stage = SELF_STAGE) -> dict[str, list[str]]:
    items = DOWNWARD_EXAMPLES if stage in DOWNWARD_STAGES else EXAMPLES
    return {key: list(turns) for key, turns in zip(P, items, strict=True)}
