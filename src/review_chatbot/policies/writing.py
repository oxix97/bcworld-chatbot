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
