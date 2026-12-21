"""Use formal endings on generated text, leaving direct edits untouched."""

import re


def formal(text):
    endings = {
        "하였습니다": "했습니다",
        "하였음": "했습니다",
        "했음": "했습니다",
        "했어요": "했습니다",
        "함": "했습니다",
        "되었음": "됐습니다",
        "됐어요": "됐습니다",
        "됨": "됐습니다",
        "줄었어요": "줄었습니다",
        "찾았어요": "찾았습니다",
        "받았어요": "받았습니다",
        "만들었어요": "만들었습니다",
        "맡았어요": "맡았습니다",
        "졌어요": "졌습니다",
        "있음": "있습니다",
    }
    return re.sub(
        r"(" + "|".join(endings) + r")(?:\.(?=\s|$)|(?=$|\n))",
        lambda m: endings[m[1]] + ".",
        text.strip(),
    )


def sentence_key(text):
    return formal(text).replace("되었습니다.", "됐습니다.").rstrip(".")


def contains_result(text, result):
    return bool(
        re.search(
            r"(?<!\w)" + re.escape(sentence_key(result)) + r"(?=\.|$)",
            sentence_key(text),
        )
    )


EVALUEE = "피평가자는"
_ACTOR_HEAD = re.compile(r"^(?:(?:피평가자(?:가|는|도)|제가|저는|저도)\s+)+")
_SENTENCES = re.compile(r"(?<=[.!?])\s+")


def strip_actor(sentence):
    """문장 앞의 행위자 표현('제가', '피평가자가' 등)을 떼어 냅니다."""
    return _ACTOR_HEAD.sub("", sentence.strip())


def observed_sentences(sentences):
    """하향 평가 문장 목록: 각 문장의 행위자를 떼고 첫 문장만 '피평가자는'으로 시작합니다."""
    kept = [s for s in (strip_actor(s) for s in sentences) if s]
    if kept:
        kept[0] = f"{EVALUEE} {kept[0]}"
    return kept


def observed(text):
    """하향 평가 문장: 여러 문장이면 첫 문장에만 '피평가자는'을 붙입니다."""
    return " ".join(observed_sentences(_SENTENCES.split(text.strip())))


def unique_sentences(text, *, exclude=""):
    seen = {sentence_key(s) for s in re.split(r"(?<=\.)\s+", exclude)}
    kept = []
    for sentence in re.split(r"(?<=\.)\s+", text.strip()):
        key = sentence_key(sentence)
        if key not in seen:
            kept.append(sentence)
            seen.add(key)
    return " ".join(kept)
