"""앱의 응답 모델과 여러 AI 제공자가 함께 받는 형식을 서로 바꿉니다."""

from pydantic import BaseModel, Field
from pydantic_core import from_json, to_json

from ..domain.models import C


class NamedNote(BaseModel):
    # enum은 보낼 형식에만 넣습니다. 받은 답변의 모르는 이름은 오류가 아니라 버립니다.
    name: str = Field(json_schema_extra={"enum": [*C]})
    reason: str
    comment: str


class NamedNotes(BaseModel):
    competencies: list[NamedNote]


def wire_schema(model: type[BaseModel]) -> dict[str, object]:
    schema = model.model_json_schema()
    if "competencies" in schema["properties"]:
        schema["properties"]["competencies"] = {
            "type": "array",
            "items": NamedNote.model_json_schema(),
        }
        del schema["$defs"]["CompetencyNote"]
        if not schema["$defs"]:
            del schema["$defs"]
    _apply_common_rules(schema)
    return schema


def _apply_common_rules(node: object) -> None:
    if isinstance(node, list):
        for value in node:
            _apply_common_rules(value)
    elif isinstance(node, dict):
        node.pop("default", None)
        node.pop("minLength", None)
        if node.get("type") == "object":
            node["additionalProperties"] = False
            node["required"] = list(node["properties"])
        for value in node.values():
            _apply_common_rules(value)


def read_answer[T: BaseModel](text: str, model: type[T]) -> T:
    if "competencies" not in model.model_fields:
        return model.model_validate_json(text, strict=True)
    notes = NamedNotes.model_validate_json(text, strict=True).competencies
    known = [note for note in notes if note.name in C]
    by_name = {note.name: note.model_dump(exclude={"name"}) for note in known}
    if len(by_name) != len(known):
        raise ValueError("같은 역량이 두 번 있습니다.")
    data = from_json(text) | {"competencies": by_name}
    return model.model_validate_json(to_json(data), strict=True)
