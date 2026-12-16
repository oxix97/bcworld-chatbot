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


def unique_sentences(text, *, exclude=""):
    seen = {sentence_key(s) for s in re.split(r"(?<=\.)\s+", exclude)}
    kept = []
    for sentence in re.split(r"(?<=\.)\s+", text.strip()):
        key = sentence_key(sentence)
        if key not in seen:
            kept.append(sentence)
            seen.add(key)
    return " ".join(kept)
