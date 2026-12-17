import json

from .domain.models import DATA, P

_demo_examples = json.loads((DATA / "demo_examples.json").read_text(encoding="utf-8"))
EXAMPLES = [_demo_examples[key] for key in P]
