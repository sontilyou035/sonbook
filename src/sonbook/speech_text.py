"""Normalize book text into something the local TTS engine can read well.

The reader keeps the author's punctuation and spacing. The TTS layer needs a
slightly different text: symbols that the engine skips must be turned into
spoken words or pauses, and editor-added spaces must not become pauses inside
Chinese words.
"""

from __future__ import annotations

import re

import cn2an

_WHITESPACE = re.compile(r"\s+")
_FOOTNOTE_MARKER = re.compile(r"[\[［]\s*\d+\s*[\]］]")
_REMOVE_BRACKETS = re.compile(r"[“”‘’《》〈〉【】「」『』]")
_SPACES = re.compile(r"[ \t\r\n\u00a0\u200b]+")

_CJK = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_CJK_PUNCT = "\u3000-\u303f\uff00-\uffef\u2010-\u201f\u2026\u2014\u2013\u00b7"
# Remove a space when either side is Chinese text or Chinese punctuation. This
# keeps English word spacing ("long COVID") but fixes spans like "疗 愈".
_SPACE_ADJACENT_TO_CJK = re.compile(
    rf"(?<=[{_CJK}{_CJK_PUNCT}]) +| +(?=[{_CJK}{_CJK_PUNCT}])"
)

# Ranges are handled before percentages so "1%~2%" becomes "百分之1到百分之2".
_RANGE = re.compile(
    r"(\d+(?:\.\d+)?\s*[%％]?)\s*[~～〜]\s*(\d+(?:\.\d+)?)"
)
_PERCENT = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*[%％]")
_FRACTION = re.compile(r"(?<![\d.])(\d+)\s*/\s*(\d+)(?![\d.])")
_RATIO = re.compile(r"(?<=\d)\s*[:：]\s*(?=\d)")
_MULTIPLY = re.compile(
    r"(?<=[\dA-Za-z)\]）】])\s*×\s*(?=[\dA-Za-z(（\[【])"
)
_PLUS = re.compile(r"(?<=[\d)）])\s*[+＋]\s*(?=[\d(（])")
_UNIT = re.compile(
    r"(?<=\d)\s*(kcal|min|kg|mg|ml|mL|km|cm|mm|kJ|L|g|h)(?![A-Za-z0-9])"
)
_UNIT_WORDS = {
    "kcal": "千卡",
    "min": "分钟",
    "kg": "千克",
    "mg": "毫克",
    "ml": "毫升",
    "mL": "毫升",
    "km": "千米",
    "cm": "厘米",
    "mm": "毫米",
    "kJ": "千焦",
    "L": "升",
    "g": "克",
    "h": "小时",
}

# English abbreviations that Kokoro's lexicon does not contain, plus a few
# all-capital words that the lexicon would otherwise read as ordinary English
# words (LED, GI, AB). Values are spelled the way the engine's letter lexicon
# pronounces them. Intentional wordplay such as MAD/SAD and words such as
# COVID/SARS/HIIT/CONTENTS are deliberately not in this table.
_ACRONYM_WORDS = {
    "AB": "A B",
    "ATP": "A T P",
    "BBC": "B B C",
    "BMI": "B M I",
    "CH3": "C H 3",
    "CIP": "C I P",
    "DNA": "D N A",
    "FMT": "F M T",
    "GI": "G I",
    "HDL": "H D L",
    "HHS": "H H S",
    "IBD": "I B D",
    "IGF": "I G F",
    "ISBN": "I S B N",
    "IU": "I U",
    "LDL": "L D L",
    "LED": "L E D",
    "MCT": "M C T",
    "MRI": "M R I",
    "NADH": "N A D H",
    "NBA": "N B A",
    "NSAIDs": "N S A I D S",
    "OCCAM": "O C C A M",
    "OMAD": "O M A D",
    "PMS": "P M S",
    "SARSCoV-2": "SARS C O V 2",
    "SARS-CoV-2": "SARS C O V 2",
    "TMAO": "T M A O",
    "USDA": "U S D A",
    "VLDL": "V L D L",
    "mTOR": "m TOR",
}
_ACRONYM_RE = re.compile(
    r"(?<![A-Za-z0-9])("
    + "|".join(
        re.escape(word)
        for word in sorted(_ACRONYM_WORDS, key=len, reverse=True)
    )
    + r")(?![A-Za-z0-9])"
)

_ELLIPSIS = re.compile(r"…+|\.{3,}")
_CLOSERS = "”’」』）)]】》〉\"'"

_LEADING_CLAUSE_PUNCT = re.compile(r"^[，、；：\s]+")
_DUPLICATE_COMMA = re.compile(r"，{2,}")
_CLAUSE_BEFORE_END = re.compile(r"[，、；：]+([。！？])")
_CLAUSE_AFTER_END = re.compile(r"([。！？])[，、；：]+")
_LEADING_COMMA_AFTER_OPEN = re.compile(r"([（(])\s*[，、]")
_TRAILING_COMMA_BEFORE_CLOSE = re.compile(r"[，、]\s*([）)])")

_DIGIT_READINGS = "零一二三四五六七八九"
_YEAR = re.compile(r"(?<![A-Za-z0-9])(\d{4})(?=年度?|年代)")
_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?")

PRONUNCIATION_VERSION = "zh-tone-1"
_PRONUNCIATION_PHRASES = ("明白", "不懂")


def has_speakable_text(text: str) -> bool:
    """Whether *text* contains anything a voice can actually say."""

    return any(character.isalnum() for character in text)


def pronunciation_tag(text: str) -> str:
    """Cache tag for text affected by the app's pronunciation overrides.

    The override lexicon itself is loaded by the Kokoro provider. Keeping the
    tag only on affected text invalidates their cached audio without throwing
    away every other segment. Bump ``PRONUNCIATION_VERSION`` whenever the
    override entries change.
    """

    return (
        PRONUNCIATION_VERSION
        if any(phrase in text for phrase in _PRONUNCIATION_PHRASES)
        else ""
    )


def _replace_ellipsis(text: str, match: re.Match[str]) -> str:
    rest = text[match.end() :].lstrip()
    while rest and rest[0] in _CLOSERS:
        rest = rest[1:]
    return "。" if not rest else "，"


def _number_to_chinese(text: str) -> str:
    """Turn digits into readings the ZipVoice lexicon will actually speak.

    ZipVoice's text frontend does not have a Chinese number-reading FST like
    Kokoro's. Four-digit years are read digit by digit (2025年 -> 二零二五年);
    everything else uses cardinal/decimal reading (15分钟 -> 十五分钟,
    3.5℃ -> 三点五摄氏度). The text before this step already has symbols and
    units expanded.
    """

    def year(match: re.Match[str]) -> str:
        return "".join(
            _DIGIT_READINGS[int(character)] for character in match.group(1)
        )

    def number(match: re.Match[str]) -> str:
        token = match.group(0).replace(",", "")
        try:
            return cn2an.an2cn(token, "low")
        except (ValueError, TypeError):
            return match.group(0)

    text = _YEAR.sub(year, text)
    return _NUMBER.sub(number, text)


def _normalize_text_once(text: str) -> str:
    """Text that goes into both the cache key and the local TTS engine.

    The display model keeps the author's text. This function:
    - removes searchable footnote markers;
    - expands percentages/units/ranges/fractions and readable symbols;
    - reads dates/numbers in Chinese instead of leaving digits to the engine;
    - turns em dashes and parentheses into spoken pauses;
    - removes editorial spaces inside Chinese words;
    - leaves the engine to skip quotes/book-title marks.
    """

    text = _FOOTNOTE_MARKER.sub("", text)
    text = _REMOVE_BRACKETS.sub("", text)
    text = _ACRONYM_RE.sub(lambda match: _ACRONYM_WORDS[match.group(1)], text)
    text = text.replace("\u00a0", " ").replace("\u200b", "")

    text = _RANGE.sub(r"\1到\2", text)
    text = _PERCENT.sub(r"百分之\1", text)
    text = _FRACTION.sub(r"\2分之\1", text)
    text = _RATIO.sub("比", text)
    text = _MULTIPLY.sub("乘", text)
    text = _PLUS.sub("加", text)
    text = _UNIT.sub(lambda match: _UNIT_WORDS[match.group(1)], text)

    text = (
        text.replace("℃", "摄氏度")
        .replace("°C", "摄氏度")
        .replace("°c", "摄氏度")
        .replace("℉", "华氏度")
    )
    text = text.replace("→", "导致")

    text = _ELLIPSIS.sub(lambda match: _replace_ellipsis(text, match), text)

    # A dash and a bracket are prosodic boundaries in prose. The Kokoro model
    # silently drops them, making the surrounding clauses run together.
    text = text.replace("—", "，").replace("–", "，")
    text = text.replace("（", "，").replace("）", "，")
    text = text.replace("／", "或").replace("/", "或")

    text = _SPACES.sub(" ", text)
    text = _SPACE_ADJACENT_TO_CJK.sub("", text)
    text = _WHITESPACE.sub(" ", text).strip()

    text = _LEADING_COMMA_AFTER_OPEN.sub(r"\1", text)
    text = _TRAILING_COMMA_BEFORE_CLOSE.sub(r"\1", text)
    text = _CLAUSE_BEFORE_END.sub(r"\1", text)
    text = _CLAUSE_AFTER_END.sub(r"\1", text)
    text = _DUPLICATE_COMMA.sub("，", text)
    text = _LEADING_CLAUSE_PUNCT.sub("", text)
    text = _number_to_chinese(text)
    return _WHITESPACE.sub(" ", text).strip()


def normalize_text(text: str) -> str:
    """Normalize text to a stable fixed point.

    Planning and synthesis both normalize the same sentence. If the two passes
    produced different text (for example a space left next to a year or an
    acronym-derived digit), they would compute different cache keys and the
    background planner would never see the generated segment. Keep this
    idempotent.
    """

    for _ in range(4):
        normalized = _normalize_text_once(text)
        if normalized == text:
            return normalized
        text = normalized
    return text
