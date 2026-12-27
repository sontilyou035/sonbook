from __future__ import annotations

import pytest

from sonbook.speech_text import (
    PRONUNCIATION_VERSION,
    has_speakable_text,
    normalize_text,
    pronunciation_tag,
)


@pytest.mark.parametrize(
    ("raw", "spoken"),
    [
        ("疗 愈的饮食，离不开健康的生活习惯。", "疗愈的饮食，离不开健康的生活习惯。"),
        ("建议将摄取量从28%增加到48%。", "建议将摄取量从百分之二十八增加到百分之四十八。"),
        ("气温只有3.5℃。", "气温只有三点五摄氏度。"),
        (
            "体重5kg，喝10ml水，吃100mg药。",
            "体重五千克，喝十毫升水，吃一百毫克药。",
        ),
        (
            "1%~2%和2~3:1以及3/4。",
            "百分之一到百分之二和二到三比一以及四分之三。",
        ),
        ("饮食脂肪→心脏病。", "饮食脂肪导致心脏病。"),
        ("640mm×910mm。", "六百四十毫米乘九百一十毫米。"),
        (
            "2025年12月25日清晨，气温只有3.5℃，愿意等上15分钟。",
            "二零二五年十二月二十五日清晨，气温只有三点五摄氏度，愿意等上十五分钟。",
        ),
        (
            "把手机放远一点——这些改变很有效。",
            "把手机放远一点，这些改变很有效。",
        ),
        (
            "（这一点，很多医生都反复提醒过。）",
            "这一点，很多医生都反复提醒过。",
        ),
        (
            "把零食藏进柜子——这些改变，常常比反复告诫自己“要有意志力”更有效。",
            "把零食藏进柜子，这些改变，常常比反复告诫自己要有意志力更有效。",
        ),
        (
            "他说：“好……”——然后走了。",
            "他说：好，然后走了。",
        ),
        ("他想了想……然后继续。", "他想了想，然后继续。"),
        ("AI、long COVID 这样的词。", "AI、long COVID这样的词。"),
        ("带脚注的句子[1]后续文字。", "带脚注的句子后续文字。"),
        ("带脚注的句子［1］后续文字。", "带脚注的句子后续文字。"),
        (
            "《USDA饮食指南》提到 LDL、HDL 与 BMI。",
            "U S D A饮食指南提到L D L、H D L与B M I。",
        ),
        ("mTOR 和 ATP 都很重要。", "m TOR和A T P都很重要。"),
        ("2MAD和OMAD都是缩写。", "二MAD和O M A D都是缩写。"),
        ("LED灯、低GI饮食和AB型。", "L E D灯、低G I饮食和A B型。"),
        (
            "IGF-1、SARS-CoV-2 与 CH3。",
            "I G F-一、SARS C O V二与C H三。",
        ),
    ],
)
def test_normalize_text_expands_or_removes_unspoken_marks(raw: str, spoken: str) -> None:
    assert normalize_text(raw) == spoken


@pytest.mark.parametrize(
    "raw",
    [
        "IGF-1、SARS-CoV-2 与 CH3。",
        "例如面对COVID-十九的SARS C O V二病毒感染。",
        "USDA 2型糖尿病；FDA 3期。",
        "C O V 2 病毒。",
        "2MAD和OMAD都是缩写。",
        "2025年12月25日清晨，气温只有3.5℃。",
        "AI、long COVID 这样的词。",
    ],
)
def test_normalize_text_is_idempotent(raw: str) -> None:
    once = normalize_text(raw)
    assert normalize_text(once) == once


@pytest.mark.parametrize("raw", ["——", "……", "“”", "《》", "   "])
def test_punctuation_only_text_has_nothing_to_speak(raw: str) -> None:
    assert not has_speakable_text(normalize_text(raw))


def test_pronunciation_tag_marks_only_text_with_tone_overrides() -> None:
    assert pronunciation_tag("那时我不懂，如今才明白。") == PRONUNCIATION_VERSION
    assert pronunciation_tag("如今才明白，许多事都需要时间。") == PRONUNCIATION_VERSION
    assert pronunciation_tag("那时的我，如今才知道。") == ""
