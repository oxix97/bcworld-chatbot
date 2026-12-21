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


# 붙여넣기 메모의 명사형 종결을 정중한 서술형으로 바꿉니다(#101).
# '줄임'은 넣지 않습니다: '줄였'은 safety.validate의 감소 근거 검사 대상이라 근거('줄임')와 어긋납니다.
_NOMINAL_ENDINGS = {
    "찾음": "찾았습니다",
    "받음": "받았습니다",
    "맡음": "맡았습니다",
    "막음": "막았습니다",
    "없앰": "없앴습니다",
}
_PLAIN_PAST = re.compile(r"(았|었|였|했|됐|졌)다$")
# 메모 분할(ai/splitter.py `_CONNECTIVE_SPLIT_RE`)이 '대조해 ~'에서 '해'를 떼고 남긴 하다 동사 어간입니다.
_HADA_STEM = re.compile(
    r"(?:대조|분류|분석|정리|점검|검토|확인|적용|작성|개선|수정|정정|조정|관리|수립|구축"
    r"|전달|공유|운영|코칭|배치|통일|검수|기록|정비|도입|변경|추가|검증|설계|협의|조율"
    r"|발견|삭제|차단|해소|제거|교체|보완|배포|제작)$"
)


def _close_sentence(sentence):
    """한 문장의 명사형·평서형 과거·하다 어간 종결을 정중한 서술형으로 끝맺습니다.

    끝의 마침표 하나는 떼고 판단해 마침표 유무와 관계없이 같은 문장이 됩니다(#122).
    물음표·느낌표로 끝나거나 이미 정중한 서술형인 문장은 그대로 둡니다."""
    if sentence[-1] in "!?":
        return sentence
    s = sentence.removesuffix(".")
    if not s or s[-1] in ".!?":
        return sentence
    s = formal(s)
    if s.endswith("."):
        return s
    for plain, polite in _NOMINAL_ENDINGS.items():
        if s.endswith(plain):
            return f"{s[: -len(plain)]}{polite}."
    if _PLAIN_PAST.search(s):
        return _PLAIN_PAST.sub(r"\1습니다.", s)
    if _HADA_STEM.search(s):
        return f"{s}했습니다."
    return f"{s}."


def polite_sentence(text):
    """생성 문안 한 부분을 문장마다 정중한 서술형으로 끝맺습니다.

    끝에 마침표가 있어도 명사형('찾음.')·하다 어간('대조.')은 바꿉니다(#122). 이미 정중한 서술형이거나
    물음표·느낌표로 끝난 문장은 그대로 둡니다."""
    s = text.strip()
    if not s:
        return s
    return " ".join(_close_sentence(part) for part in _SENTENCES.split(s) if part)
