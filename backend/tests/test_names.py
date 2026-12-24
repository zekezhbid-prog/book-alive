"""The shared name helpers in `app/names.py`, on generic names."""

from app.names import mentions, norm, word_stem


def test_word_stem_cuts_by_length():
    assert word_stem("ян") == "ян"
    assert word_stem("кот") == "кот"  # three letters stay whole
    assert word_stem("анна") == "анн"  # four or five lose one
    assert word_stem("марыі") == "мары"
    assert word_stem("тараса") == "тара"  # longer ones lose two
    assert word_stem("") == ""


def test_word_stem_matches_case_forms_as_a_substring():
    stem = word_stem("тарас")
    assert all(stem in form for form in ("тараса", "тарасу", "тарасом"))


def test_norm_and_mentions():
    assert norm("  Анна  Мария, ") == "анна мария"
    assert mentions("Он увидел Тараса у ворот.", "Тарас")
    assert not mentions("Он увидел тарантула.", "Тарас")
