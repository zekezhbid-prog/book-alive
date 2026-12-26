import io
import textwrap
import zipfile

import pytest

from app.importing.chapters import detect_chapters, split_sections
from app.importing.extract import Paragraph, UnsupportedBook, extract

PROSE = "Он шёл по дороге и думал о том, что ждёт его впереди. " * 8


def paragraphs(*texts: str) -> list[Paragraph]:
    return [Paragraph(t) for t in texts]


def test_keyword_headings():
    method, chapters = detect_chapters(
        paragraphs("Глава 1", PROSE, PROSE, "Глава 2", PROSE, "Глава 3", PROSE)
    )
    assert method == "pattern"
    assert [c.title for c in chapters] == ["Глава 1", "Глава 2", "Глава 3"]
    assert chapters[0].text == f"{PROSE}\n\n{PROSE}"


def test_part_title_is_folded_into_first_chapter():
    _, chapters = detect_chapters(paragraphs("Часть первая", "Глава 1", PROSE, "Глава 2", PROSE))
    assert [c.title for c in chapters] == ["Часть первая · Глава 1", "Глава 2"]


def test_text_before_first_chapter_becomes_untitled_chapter():
    _, chapters = detect_chapters(
        paragraphs("Посвящается маме.", "Глава 1", PROSE, "Глава 2", PROSE)
    )
    assert chapters[0].title == ""
    assert chapters[0].text == "Посвящается маме."


def test_short_title_lines_without_keywords():
    method, chapters = detect_chapters(paragraphs("Млын", PROSE, "Каваль", PROSE, "Палац", PROSE))
    assert method == "titles"
    assert [c.title for c in chapters] == ["Млын", "Каваль", "Палац"]


def test_verse_lines_are_not_titles():
    _, chapters = detect_chapters(
        paragraphs(
            "Млын", PROSE,
            "Люлі-люлі", "Спі, маё дзіця", "Люлі-люлі", PROSE,
            "Каваль", PROSE,
        )
    )  # fmt: skip
    assert [c.title for c in chapters] == ["Млын", "Каваль"]
    assert "Спі, маё дзіця" in chapters[0].text


def test_heading_style_used_for_body_text_is_ignored():
    # Every paragraph is styled as a heading, as in some manuscripts.
    book = [Paragraph(t, heading=True) for t in ("Млын", PROSE, "Каваль", PROSE, "Палац", PROSE)]
    method, chapters = detect_chapters(book)
    assert method == "titles"
    assert len(chapters) == 3


def test_real_heading_styles_win():
    book = [
        Paragraph("Встреча у реки, или Как всё началось", heading=True),
        Paragraph(PROSE),
        Paragraph(PROSE),
        Paragraph(PROSE),
        Paragraph(PROSE),
        Paragraph(PROSE),
        Paragraph("Дорога домой, или Чем всё закончилось", heading=True),
        Paragraph(PROSE),
        Paragraph(PROSE),
        Paragraph(PROSE),
        Paragraph(PROSE),
        Paragraph(PROSE),
    ]
    method, chapters = detect_chapters(book)
    assert method == "headings"
    assert len(chapters) == 2


def test_no_chapters_falls_back_to_sections():
    method, chapters = detect_chapters(paragraphs(*[PROSE] * 100))
    assert method == "sections"
    assert len(chapters) > 1
    assert all(c.title == "" for c in chapters)


def test_sections_attach_short_tail():
    sections = split_sections(["a" * 1000] * 11, target=5000)
    assert [len(s.text.replace("\n\n", "")) for s in sections] == [5000, 6000]


def test_plain_text_one_paragraph_per_line():
    book = extract("Первый абзац.\nВторой абзац.\nТретий абзац.\nЧетвёртый.".encode(), "book.txt")
    assert [p.text for p in book.paragraphs] == [
        "Первый абзац.", "Второй абзац.", "Третий абзац.", "Четвёртый."
    ]  # fmt: skip


# ---------- LOR-25: lines cut at a fixed width ----------

LONG = [
    (
        "Настоятель поднялся на башню ещё до рассвета, потому что ветер переменился и волны "
        "стали бить в скалу с другой стороны. Он зажёг лампу, протёр стёкла и долго смотрел "
        "на воду, пока вдали не показался парус."
    ),
    (
        "Лодка шла тяжело, низко сидела в воде, и человек на корме почти не правил. Когда её "
        "подняло на гребень, стало видно, что вёсел нет совсем, а парус разорван до половины "
        "и держится только на верхней верёвке."
    ),
    (
        "К полудню всё стихло. На берегу сидели двое, грелись у костра и молчали, потому что "
        "говорить было не о чем, а спать никто не хотел."
    ),
]


def wrapped(*texts: str, width: int = 70, gap: str = "\n\n", indent: str = "") -> bytes:
    return gap.join(textwrap.fill(t, width, initial_indent=indent) for t in texts).encode()


def texts_of(data: bytes) -> list[str]:
    return [p.text for p in extract(data, "book.txt").paragraphs]


@pytest.mark.parametrize("width", [55, 70, 100])
def test_wrapped_lines_become_paragraphs(width):
    assert texts_of(wrapped(*LONG, *LONG, width=width)) == LONG * 2


def test_wrapped_paragraphs_told_by_the_red_line():
    assert texts_of(wrapped(*LONG, gap="\n", indent="    ")) == LONG


def test_wrapped_paragraphs_with_no_sign_but_a_short_last_line():
    assert texts_of(wrapped(*LONG, gap="\n")) == LONG


def test_verse_dialogue_and_headings_in_a_wrapped_book_stay_apart():
    verse = ["Спит маяк, и спит волна,", "Ходит по небу луна,", "Лодка в гавани одна."]
    speech = ["— Ты кто?", "— Никто.", "— Тогда садись."]
    first, second, third = (wrapped(t).decode() for t in LONG)
    book = ["Глава 1", first, "\n".join(verse), second, "Глава 2", "\n".join(speech), third]
    expected = ["Глава 1", LONG[0], *verse, LONG[1], "Глава 2", *speech, LONG[2]]
    assert texts_of("\n\n".join(book).encode()) == expected
    # The same without blank lines: only the lengths of the lines are left to go by.
    assert texts_of("\n".join(book).encode()) == expected


# A line of prose as long as the width, with no full stop at its end.
UNFINISHED = "Он долго стоял у самой воды и слушал, как волны бьют в старый причал"


def test_a_heading_after_an_unfinished_line_stays_a_heading():
    texts = LONG[:2] * 2
    story = wrapped(*texts, gap="\n").decode()
    data = f"Глава 1\n{story}\n{UNFINISHED}\nГлава 2\n{story}".encode()
    assert texts_of(data) == ["Глава 1", *texts, UNFINISHED, "Глава 2", *texts]
    _, chapters = detect_chapters(extract(data, "book.txt").paragraphs)
    assert [c.title for c in chapters] == ["Глава 1", "Глава 2"]


def test_a_reply_after_an_unfinished_reply_stays_apart():
    replies = ["— Я сидел у самой воды и слушал, как волны бьют в старый причал", "— Хорошо."]
    data = "\n".join(replies) + "\n\n" + wrapped(*LONG).decode()
    assert texts_of(data.encode()) == [*replies, *LONG]
    # A dash inside a sentence may begin a line too.
    dash = ["Старый каменный маяк на самом краю этой длинной и пустынной косы", "— это всё."]
    data = "\n".join(dash) + "\n\n" + wrapped(*LONG).decode()
    assert texts_of(data.encode()) == [" ".join(dash), *LONG]


def test_a_stanza_with_lines_as_long_as_the_book_is_wide_stays_verse():
    stanza = [
        "Спит над чёрною водою старый каменный маяк, и волна ему не снится,",
        "Ходит медленно по небу одинокая луна, освещая берег наш и птицу",
    ]
    for lines in (stanza, stanza * 2):
        data = wrapped(LONG[0]).decode() + "\n\n" + "\n".join(lines) + "\n\n"
        assert texts_of(data.encode() + wrapped(*LONG[1:])) == [LONG[0], *lines, *LONG[1:]]


def test_a_short_wrapped_file_is_joined_too():
    data = wrapped(*LONG[:2])
    assert [len(b.split("\n")) for b in data.decode().split("\n\n")] == [4, 4]
    assert texts_of(data) == LONG[:2]
    assert texts_of(wrapped(LONG[0])) == LONG[:1]
    # Short verse and short dialogue say nothing of the kind.
    verse = ["Спит маяк, и спит волна,", "Ходит по небу луна,", "Лодка в гавани одна,", "Тишина."]
    assert texts_of("\n".join(verse).encode()) == verse
    long_verse = [f"{line} и берег спит, и спит над берегом луна" for line in verse]
    assert texts_of("\n".join(long_verse).encode()) == long_verse


def test_a_prose_line_starting_with_a_heading_word_is_still_joined():
    lines = [
        "Он долго искал её по всем полкам и нашёл лишь под утро: та самая",
        "книга лежала на столе",
    ]
    data = "\n".join(lines) + "\n\n" + wrapped(*LONG, width=66).decode()
    assert texts_of(data.encode())[0] == " ".join(lines)


def test_words_split_between_lines_are_joined():
    lines = [
        "Старый смотритель медленно поднимался по лест-",
        "нице и считал ступени, а за стеной сырой ве-",
    ]
    joined = " ".join(
        texts_of("\n".join([*lines, "тер гудел внизу и бил в камни, и все молчали,"] * 5).encode())
    )
    assert "лестнице" in joined and "ветер гудел" in joined
    # A lone hyphen at the end of a line belongs to the word.
    lone = "Он обернулся и увидел, что на камнях у самой воды сидел и ждал кто-\nто.\n\n"
    assert texts_of(lone.encode() + wrapped(*LONG * 4))[0].endswith("ждал кто-то.")


def test_verse_and_one_line_paragraphs_are_not_joined():
    verse = ["Спит маяк, и спит волна,", "Ходит по небу луна,", "Лодка в гавани одна,", "Тишина."]
    assert texts_of("\n".join(verse * 5).encode()) == verse * 5
    speech = [f"— Это уже {n}-й раз за день." + " Хватит!" * (n % 5) for n in range(20)]
    assert texts_of("\n".join(speech).encode()) == speech
    assert texts_of("\n".join(LONG * 5).encode()) == LONG * 5


def test_cp1251_text_is_decoded():
    book = extract("Привет, мир.\n\nВторая строка.".encode("cp1251"), "book.txt")
    assert book.paragraphs[0].text == "Привет, мир."


def test_fb2():
    fb2 = """<?xml version="1.0" encoding="utf-8"?>
    <FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">
      <description><title-info>
        <author><first-name>Николай</first-name><last-name>Гоголь</last-name></author>
        <book-title>Вий</book-title>
      </title-info></description>
      <body>
        <section><title><p>Глава 1</p><p>Бурса</p></title><p>Первый абзац.</p></section>
        <section><title><p>Глава 2</p></title><p>Второй абзац.</p></section>
      </body>
    </FictionBook>""".encode()
    book = extract(fb2, "viy.fb2")
    assert (book.title, book.author) == ("Вий", "Николай Гоголь")
    assert [(p.text, p.heading) for p in book.paragraphs] == [
        ("Глава 1. Бурса", True),
        ("Первый абзац.", False),
        ("Глава 2", True),
        ("Второй абзац.", False),
    ]


def test_docx():
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    document = f"""<w:document xmlns:w="{w}"><w:body>
      <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Глава 1</w:t></w:r></w:p>
      <w:p><w:r><w:t>Первая </w:t></w:r><w:r><w:t>строка.</w:t></w:r></w:p>
      <w:p></w:p>
    </w:body></w:document>"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", document)
    book = extract(buffer.getvalue(), "book.docx")
    assert [(p.text, p.heading) for p in book.paragraphs] == [
        ("Глава 1", True),
        ("Первая строка.", False),
    ]


def test_sentence_starting_with_a_heading_word_is_not_a_heading():
    book = ["1. Начало", PROSE, "Книга лежала на столе.", PROSE, "2. Дорога", PROSE]
    book += ["Часть пути они прошли молча.", PROSE, "3. Конец", PROSE]
    method, chapters = detect_chapters(paragraphs(*book))
    assert method == "pattern"
    assert [c.title for c in chapters] == ["1. Начало", "2. Дорога", "3. Конец"]


@pytest.mark.parametrize("name", ["book.epub", "book.docx", "book.pdf", "book.fb2"])
def test_damaged_files_are_reported_as_unsupported(name):
    data = b"PK\x03\x04 not really a zip" if name.endswith(("epub", "docx")) else b"%PDF-1.4 broken"
    if name.endswith("fb2"):
        data = b""
    with pytest.raises(UnsupportedBook):
        extract(data, name)


def test_epub_with_url_encoded_file_names():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "META-INF/container.xml",
            '<container><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>',
        )
        archive.writestr(
            "OPS/book.opf",
            """<package xmlns="http://www.idpf.org/2007/opf"
                 xmlns:dc="http://purl.org/dc/elements/1.1/">
              <metadata><dc:title>Вий</dc:title><dc:creator>Гоголь</dc:creator></metadata>
              <manifest><item id="c1" href="Text/Chapter%201.xhtml"/></manifest>
              <spine><itemref idref="c1"/></spine>
            </package>""",
        )
        archive.writestr(
            "OPS/Text/Chapter 1.xhtml",
            "<html><body><h1>Глава 1</h1><div><p>Первый абзац.</p></div></body></html>",
        )
    book = extract(buffer.getvalue(), "viy.epub")
    assert (book.title, book.author) == ("Вий", "Гоголь")
    assert [(p.text, p.heading) for p in book.paragraphs] == [
        ("Глава 1", True),
        ("Первый абзац.", False),
    ]


def test_xml_entities_cannot_read_local_files(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET")
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    document = f"""<?xml version="1.0"?>
    <!DOCTYPE d [<!ENTITY leak SYSTEM "{secret.as_uri()}">]>
    <w:document xmlns:w="{w}"><w:body>
      <w:p><w:r><w:t>Before &leak; after</w:t></w:r></w:p>
    </w:body></w:document>"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", document)
    book = extract(buffer.getvalue(), "book.docx")
    assert "TOP-SECRET" not in " ".join(p.text for p in book.paragraphs)


def test_archive_that_unpacks_too_large_is_refused(monkeypatch):
    from app.importing import extract as module

    monkeypatch.setattr(module, "MAX_UNPACKED_BYTES", 1000)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", "0" * 100_000)  # compresses to almost nothing
    with pytest.raises(UnsupportedBook, match="unreasonable size"):
        extract(buffer.getvalue(), "bomb.docx")
