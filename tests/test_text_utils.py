from __future__ import annotations

import pytest

from engagement_engine.text import (
    char_count_no_spaces,
    contrast_ratio,
    longest_line_chars,
    normalize_for_match,
    starts_with_banned_opening,
    word_count,
    wrap_text,
)


def test_contrast_ratio_black_white_is_maximum():
    assert contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21.0, rel=1e-6)


def test_contrast_ratio_is_symmetric():
    assert contrast_ratio("#FFFFFF", "#0B1020") == pytest.approx(
        contrast_ratio("#0B1020", "#FFFFFF")
    )


def test_normalize_arabic_variants():
    assert normalize_for_match("أهلاً") == normalize_for_match("اهلا")
    assert normalize_for_match("مُحَمَّد") == "محمد"
    assert normalize_for_match("لغز؟!") == "لغز"
    assert normalize_for_match("٩") == normalize_for_match("9")
    assert normalize_for_match("۱۰") == normalize_for_match("10")


def test_banned_opening_detection():
    banned = ["مرحبا", "أهلاً", "hello"]
    assert starts_with_banned_opening("مرحباً بكم في لغز جديد", banned) == "مرحبا"
    assert starts_with_banned_opening("أهلاً وسهلاً", banned) == "أهلاً"
    assert starts_with_banned_opening("هل تستطيع الحل؟", banned) is None


def test_word_count_and_char_count():
    assert word_count("  هل   تستطيع الحل؟ ") == 3
    assert char_count_no_spaces("هل تستطيع") == 8


def test_wrap_text_keeps_lines_inside_limit():
    text = "هذا سؤال عربي طويل يحتاج إلى تقسيم على عدة أسطر"
    wrapped = wrap_text(text, 12)
    assert "\n" in wrapped
    assert longest_line_chars(wrapped) <= 12


def test_wrap_text_keeps_long_single_word():
    assert wrap_text("كلمةطويلةجداً", 3) == "كلمةطويلةجداً"
