# =============================================================================
# FILE: nettrades-reader/reader/formats.py
# PURPOSE:
#   The text of a document, in parts that a person can be sent to: a page of a
#   PDF, a slide, a sheet, a section under its heading.
#
#       for part in read(file, "application/pdf"):
#           part   {"page": 3, "heading": "", "text": "..."}
#
#   page is the number that a reader sees: of the page, the slide or the sheet;
#   None where there is none. heading is the title above the text, the name of
#   the sheet, or "".
#
#   Word, Excel, PowerPoint and OpenDocument files are ZIP archives of XML. They
#   are read with Python's own library, and only the parts that hold text.
#   Nothing is run, no formula is computed and no address in a file is opened.
#
#   WHAT A PERSON DOESN'T SEE in the document isn't handed out either: hidden
#   text, sheets and slides, and what was deleted with changes tracked. Nobody
#   could check an answer that comes from there. A PDF is the exception: the
#   words that text recognition adds to a scan are invisible as well.
#
#   Runs only in the process that child.py has limited.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import datetime
import io
import posixpath
import re
import zipfile
from typing import BinaryIO, Iterator, Optional
from xml.etree import ElementTree

MAX_XML = 200 * 1024**2  # of one part of an archive, unpacked
MAX_CELLS = 2_000_000
MAX_COLUMNS = 500
BETWEEN = " | "  # the cells of a row

_OOXML = "application/vnd.openxmlformats-officedocument."
_ODF = "application/vnd.oasis.opendocument."


class Unreadable(Exception):
    """The document can't be read. The message is for the person."""


def _part(text: str, page: Optional[int] = None, heading: str = "") -> dict:
    return {"page": page, "heading": " ".join(heading.split())[:300], "text": text}


# -----------------------------------------------------------------------------
# Plain text
# -----------------------------------------------------------------------------
def _text(file: BinaryIO) -> Iterator[dict]:
    yield _part(file.read().decode("utf-8-sig", "replace"))


def _markdown(file: BinaryIO) -> Iterator[dict]:
    heading, lines, fence = "", [], False
    for line in file.read().decode("utf-8-sig", "replace").splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence  # a "#" in there is no heading
        title = None if fence else re.match(r"#{1,6}\s+(.*?)[\s#]*$", line)
        if title:
            yield _part("\n".join(lines), None, heading)
            heading, lines = title[1], []
        else:
            lines.append(line)
    yield _part("\n".join(lines), None, heading)


# -----------------------------------------------------------------------------
# PDF
# -----------------------------------------------------------------------------
def _pdf(file: BinaryIO) -> Iterator[dict]:
    import pypdfium2

    try:
        document = pypdfium2.PdfDocument(file)
    except pypdfium2.PdfiumError as e:
        if "assword" in str(e):
            raise Unreadable("this PDF needs a password") from None
        raise Unreadable("this PDF is damaged") from None
    for number in range(len(document)):
        try:
            page = document[number]
            words = page.get_textpage()
            text = words.get_text_bounded()
            words.close()
            page.close()
        except pypdfium2.PdfiumError:
            text = ""  # one damaged page doesn't take the others with it
        # PDFium marks a hyphen at the end of a line with U+FFFE.
        text = re.sub("[\ufffe\u00ad]\\s*", "", text).replace("\r\n", "\n")
        yield _part(text, number + 1)


# -----------------------------------------------------------------------------
# Archives of XML
# -----------------------------------------------------------------------------
class _Archive:
    def __init__(self, file: BinaryIO):
        try:
            self._zip = zipfile.ZipFile(file)
        except (zipfile.BadZipFile, ValueError, OSError):
            raise Unreadable("this document is damaged or has a password") from None
        # Some programs write "xl\sharedstrings.xml".
        self._names = {n.replace("\\", "/").lower(): n for n in self._zip.namelist()}

    def open(self, name: str) -> Optional[BinaryIO]:
        """A part, or None. Its real size counts, not the one it claims."""
        stored = self._names.get(name.lower())
        if stored is None:
            return None
        try:
            with self._zip.open(stored) as part:
                data = part.read(MAX_XML + 1)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError):
            raise Unreadable("this document is damaged or has a password") from None
        if len(data) > MAX_XML:
            raise Unreadable("this document is too large")
        return io.BytesIO(data)

    def tree(self, name: str) -> Optional[ElementTree.Element]:
        part = self.open(name)
        return None if part is None else ElementTree.parse(part).getroot()

    def related(self, name: str) -> dict:
        """What a part names by an ID: the names of other parts."""
        folder, _, own = name.rpartition("/")
        tree = self.tree(f"{folder}/_rels/{own}.rels")
        found = {}
        for r in tree if tree is not None else ():
            target = r.get("Target", "")
            if r.get("TargetMode") != "External":
                path = target[1:] if target[:1] == "/" else f"{folder}/{target}"
                found[r.get("Id")] = posixpath.normpath(path)
        return found


def _tag(element) -> str:
    """The name without its namespace. Files use two sets of namespaces, the
    names are the same."""
    return element.tag.rpartition("}")[2] if isinstance(element.tag, str) else ""


def _get(element, name: str) -> Optional[str]:
    """An attribute, whatever its namespace."""
    for key, value in element.items():
        if key.rpartition("}")[2] == name:
            return value
    return None


def _child(element, *names: str):
    """The element at the end of a path of names, or None."""
    for name in names:
        element = next((e for e in element if _tag(e) == name), None)
        if element is None:
            return None
    return element


def _inside(element, *names: str) -> list:
    """What is in the element at the end of a path of names."""
    found = _child(element, *names)
    return [] if found is None else list(found)


def _on(element) -> bool:
    """Whether a switch is there and isn't off."""
    return element is not None and _get(element, "val") not in ("0", "false", "off")


def _row(cells: list[str]) -> str:
    while cells and not cells[-1]:
        cells.pop()
    return BETWEEN.join(" ".join(c.split()) for c in cells)


# -----------------------------------------------------------------------------
# Word
# -----------------------------------------------------------------------------
_BREAKS = {"tab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-"}


def _word_line(paragraph) -> str:
    out = []

    def walk(element):
        for e in element:
            tag = _tag(e)
            if tag == "r":
                properties = _child(e, "rPr")
                if properties is not None and _on(_child(properties, "vanish")):
                    continue
                walk(e)
            elif tag == "t":
                out.append(e.text or "")
            elif tag in _BREAKS:
                out.append(_BREAKS[tag])
            elif tag == "p":  # in a text box
                walk(e)
                out.append("\n")
            # A drawing is there twice, the second time for old programs.
            elif tag not in ("del", "moveFrom", "Fallback", "pPr", "rPr"):
                walk(e)

    walk(paragraph)
    return "".join(out)


def _word_blocks(element, headings: dict) -> Iterator[tuple[bool, str]]:
    """(is it a heading, the text) of each paragraph and row."""
    for e in element:
        tag = _tag(e)
        if tag == "p":
            style = _child(e, "pPr", "pStyle")
            own = _child(e, "pPr", "outlineLvl")
            level = _get(own, "val") if own is not None else None
            if level is None and style is not None:
                level = headings.get(_get(style, "val"))
            line = _word_line(e)
            yield level is not None and level != "9" and bool(line.strip()), line
        elif tag == "tbl":
            for row in e:
                if _tag(row) == "tr":
                    cells = [
                        "\n".join(t for _, t in _word_blocks(c, headings))
                        for c in row
                        if _tag(c) == "tc"
                    ]
                    yield False, _row(cells)
        elif tag in ("sdt", "sdtContent", "ins", "moveTo", "customXml"):
            yield from _word_blocks(e, headings)


def _word_headings(archive: _Archive) -> dict:
    """The styles that are headings, whatever language their names are in."""
    tree, levels, based = archive.tree("word/styles.xml"), {}, {}
    for style in tree if tree is not None else ():
        if _tag(style) == "style":
            name = _get(style, "styleId")
            level, base = _child(style, "pPr", "outlineLvl"), _child(style, "basedOn")
            if level is not None:
                levels[name] = _get(level, "val")
            elif base is not None:
                based[name] = _get(base, "val")
    for name in based:
        base, seen = name, set()
        while base in based and base not in seen:
            seen.add(base)
            base = based[base]
        if base in levels:
            levels[name] = levels[base]
    return levels


def _word(file: BinaryIO) -> Iterator[dict]:
    archive = _Archive(file)
    tree = archive.tree("word/document.xml")
    body = _child(tree, "body") if tree is not None else None
    if body is None:
        raise Unreadable("this Word document is damaged")
    headings = _word_headings(archive)
    heading, lines = "", []
    for is_heading, text in _word_blocks(body, headings):
        if is_heading:
            yield _part("\n".join(lines), None, heading)
            heading, lines = text, []
        else:
            lines.append(text)
    yield _part("\n".join(lines), None, heading)
    notes = archive.tree("word/footnotes.xml")
    if notes is not None:
        lines = [t for n in notes for _, t in _word_blocks(n, {})]
        if any(line.strip() for line in lines):
            yield _part("\n".join(lines), None, "Footnotes")


# -----------------------------------------------------------------------------
# Excel
# -----------------------------------------------------------------------------
_DATES = {14, 15, 16, 17, 22, 27, 30, 36, 50, 57}
_TIMES = {18, 19, 20, 21, 45, 46, 47}


def _date_styles(archive: _Archive) -> list[bool]:
    """For each style of a cell, whether its number is a date."""
    tree = archive.tree("xl/styles.xml")
    if tree is None:
        return []
    own = {}
    for f in _inside(tree, "numFmts"):
        # What is quoted or in brackets is text and colours, not a date.
        code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", f.get("formatCode", ""))
        own[f.get("numFmtId")] = bool(re.search("[yd]", code, re.I))
    styles = []
    for x in _inside(tree, "cellXfs"):
        number = x.get("numFmtId", "0")
        styles.append(own.get(number, number.isdigit() and int(number) in _DATES))
    return styles


def _day(value: str, since: datetime.datetime) -> str:
    try:
        moment = since + datetime.timedelta(days=float(value))
    except (ValueError, OverflowError):
        return value
    moment = (moment + datetime.timedelta(milliseconds=500)).replace(microsecond=0)
    text = moment.isoformat(sep=" ")
    return text.removesuffix(" 00:00:00")


def _all_text(element) -> str:
    """The text of a string with several formats, without its phonetic help."""
    return "".join(
        (e.text or "") if _tag(e) == "t" else _all_text(e)
        for e in element
        if _tag(e) != "rPh"
    )


def _column(reference: str) -> int:
    number = 0
    for c in re.match("[A-Z]*", reference)[0]:
        number = number * 26 + ord(c) - 64
    return number - 1


def _excel(file: BinaryIO) -> Iterator[dict]:
    archive = _Archive(file)
    book = archive.tree("xl/workbook.xml")
    if book is None:
        raise Unreadable("this workbook is damaged")
    shared = archive.tree("xl/sharedStrings.xml")
    strings = [_all_text(s) for s in shared] if shared is not None else []
    dates = _date_styles(archive)
    properties = _child(book, "workbookPr")
    mac = properties is not None and properties.get("date1904") in ("1", "true")
    since = datetime.datetime(1904, 1, 1) if mac else datetime.datetime(1899, 12, 30)
    parts, cells = archive.related("xl/workbook.xml"), 0

    def value(cell) -> str:
        kind = cell.get("t", "n")
        if kind == "inlineStr":
            inline = _child(cell, "is")
            return _all_text(inline) if inline is not None else ""
        found = _child(cell, "v")
        text = (found.text or "") if found is not None else ""
        if kind == "s":
            number = int(text) if text.isdigit() else -1
            return strings[number] if 0 <= number < len(strings) else ""
        if kind == "b":
            return "TRUE" if text == "1" else "FALSE"
        style = cell.get("s", "")
        if kind == "n" and text and style.isdigit() and int(style) < len(dates):
            if dates[int(style)]:
                return _day(text, since)
        return text

    for number, sheet in enumerate(_inside(book, "sheets"), 1):
        if sheet.get("state", "visible") != "visible":
            continue
        part = archive.open(parts.get(_get(sheet, "id"), ""))
        if part is None:
            continue
        rows = []
        for _, element in ElementTree.iterparse(part):
            if _tag(element) != "row":
                continue
            row: list[str] = []
            for cell in element:
                at = _column(cell.get("r", "")) if cell.get("r") else len(row)
                if at < 0 or at >= MAX_COLUMNS:
                    continue
                row += [""] * (at + 1 - len(row))
                row[at] = value(cell)
            cells += len(row)
            if cells > MAX_CELLS:
                break
            text = "" if element.get("hidden") in ("1", "true") else _row(row)
            if text:
                rows.append(text)
            element.clear()
        yield _part("\n".join(rows), number, sheet.get("name", ""))


# -----------------------------------------------------------------------------
# PowerPoint
# -----------------------------------------------------------------------------
def _slide_blocks(element) -> Iterator[tuple[str, str]]:
    """(what the shape is for, its text), in the order of the file."""
    for shape in element:
        tag = _tag(shape)
        if tag == "sp":
            looks = _child(shape, "nvSpPr", "cNvPr")
            if looks is not None and looks.get("hidden") in ("1", "true"):
                continue
            place = _child(shape, "nvSpPr", "nvPr", "ph")
            body = _child(shape, "txBody")
            if body is not None:
                kind = place.get("type", "body") if place is not None else ""
                yield kind, _paragraphs(body)
        elif tag == "graphicFrame":
            for table in shape.iter():
                if _tag(table) == "tbl":
                    rows = (r for r in table if _tag(r) == "tr")
                    yield "", "\n".join(
                        _row([_paragraphs(c) for c in row if _tag(c) == "tc"])
                        for row in rows
                    )
        elif tag in ("grpSp", "AlternateContent", "Choice"):
            yield from _slide_blocks(shape)


def _paragraphs(body) -> str:
    lines = []
    for p in body.iter():
        if _tag(p) == "p":
            runs = [
                (_child(e, "t").text or "") if _child(e, "t") is not None else "\n"
                for e in p
                if _tag(e) in ("r", "fld", "br")
            ]
            lines.append("".join(runs))
    return "\n".join(lines)


def _powerpoint(file: BinaryIO) -> Iterator[dict]:
    archive = _Archive(file)
    show = archive.tree("ppt/presentation.xml")
    if show is None:
        raise Unreadable("this presentation is damaged")
    parts = archive.related("ppt/presentation.xml")
    for number, entry in enumerate(_inside(show, "sldIdLst"), 1):
        # id is there twice: the number of the slide, and what it is stored as.
        stored = next((v for k, v in entry.items() if k.endswith("}id")), "")
        name = parts.get(stored, "")
        slide = archive.tree(name) if name else None
        if slide is None or slide.get("show") in ("0", "false"):
            continue
        title, texts = "", []
        for kind, text in _slide_blocks(_inside(slide, "cSld", "spTree")):
            if kind in ("title", "ctrTitle") and not title:
                title = text
            elif kind not in ("sldNum", "dt", "ftr"):
                texts.append(text)
        for other in archive.related(name).values():
            if other.startswith("ppt/notesSlides/"):
                notes = archive.tree(other)
                shapes = [] if notes is None else _inside(notes, "cSld", "spTree")
                texts += [t for k, t in _slide_blocks(shapes) if k == "body"]
        yield _part("\n".join(t for t in texts if t.strip()), number, title)


# -----------------------------------------------------------------------------
# OpenDocument
# -----------------------------------------------------------------------------
def _odf_line(element) -> str:
    out = [element.text or ""]
    for e in element:
        tag = _tag(e)
        if tag == "s":
            out.append(" " * min(int(_get(e, "c") or 1), 100))
        elif tag in ("tab", "line-break"):
            out.append("\t" if tag == "tab" else "\n")
        elif tag == "page-number" and e.text == "<number>":
            pass  # LibreOffice's place for a number that it fills in itself
        elif tag not in ("annotation", "tracked-changes", "hidden-text"):
            out.append(_odf_line(e))
        out.append(e.tail or "")
    return "".join(out)


def _repeated(element, name: str) -> int:
    count = _get(element, name) or "1"
    return int(count) if count.isdigit() else 1


def _odf_rows(table) -> Iterator[str]:
    cells = 0
    for e in table:
        tag = _tag(e)
        if tag in ("table-row-group", "table-header-rows", "table-rows"):
            yield from _odf_rows(e)
        elif tag == "table-row" and _get(e, "visibility") in (None, "visible"):
            row: list[str] = []
            for cell in e:
                if _tag(cell) in ("table-cell", "covered-table-cell"):
                    text = "\n".join(t for _, t in _odf_blocks(cell))
                    count = _repeated(cell, "number-columns-repeated")
                    row += [text] * min(count, MAX_COLUMNS - len(row))
            cells += len(row)
            text = _row(row)
            if text:
                yield text
            if cells > MAX_CELLS:
                return


def _odf_blocks(element) -> Iterator[tuple[bool, str]]:
    for e in element:
        tag = _tag(e)
        if tag in ("h", "p"):
            line = _odf_line(e)
            yield tag == "h" and bool(line.strip()), line
        elif tag == "table":
            for row in _odf_rows(e):
                yield False, row
        elif tag == "section" and _get(e, "display") == "none":
            continue
        elif tag not in ("annotation", "tracked-changes", "notes", "forms"):
            yield from _odf_blocks(e)


def _odf_body(file: BinaryIO, kind: str):
    tree = _Archive(file).tree("content.xml")
    body = _child(tree, "body", kind) if tree is not None else None
    if body is None:
        raise Unreadable("this document is damaged or has a password")
    return tree, body


def _odf_text(file: BinaryIO) -> Iterator[dict]:
    heading, lines = "", []
    for is_heading, text in _odf_blocks(_odf_body(file, "text")[1]):
        if is_heading:
            yield _part("\n".join(lines), None, heading)
            heading, lines = text, []
        else:
            lines.append(text)
    yield _part("\n".join(lines), None, heading)


def _odf_hidden(tree) -> set:
    """The styles of sheets and slides that aren't shown."""
    hidden = set()
    for style in _inside(tree, "automatic-styles"):
        for p in style:
            if _get(p, "display") == "false" or _get(p, "visibility") == "hidden":
                hidden.add(_get(style, "name"))
    return hidden


def _odf_sheet(file: BinaryIO) -> Iterator[dict]:
    tree, body = _odf_body(file, "spreadsheet")
    hidden = _odf_hidden(tree)
    tables = [t for t in body if _tag(t) == "table"]
    for number, table in enumerate(tables, 1):
        if _get(table, "style-name") not in hidden:
            text = "\n".join(_odf_rows(table))
            yield _part(text, number, _get(table, "name") or "")


def _odf_slides(file: BinaryIO) -> Iterator[dict]:
    tree, body = _odf_body(file, "presentation")
    hidden = _odf_hidden(tree)
    pages = [p for p in body if _tag(p) == "page"]
    for number, page in enumerate(pages, 1):
        if _get(page, "style-name") in hidden:
            continue
        title, lines = "", []
        for frame in page:
            text = "\n".join(t for _, t in _odf_blocks(frame))
            if _get(frame, "class") == "title" and not title:
                title = text
            else:
                lines.append(text)
        yield _part("\n".join(t for t in lines if t.strip()), number, title)


READERS = {
    "application/pdf": _pdf,
    _OOXML + "wordprocessingml.document": _word,
    _OOXML + "spreadsheetml.sheet": _excel,
    _OOXML + "presentationml.presentation": _powerpoint,
    _ODF + "text": _odf_text,
    _ODF + "spreadsheet": _odf_sheet,
    _ODF + "presentation": _odf_slides,
    "text/plain": _text,
    "text/csv": _text,
    "text/markdown": _markdown,
    "application/json": _text,
    "application/x-ndjson": _text,
}


def read(file: BinaryIO, media_type: str) -> Iterator[dict]:
    """The parts of a document that have text, and pages without any: those
    are pictures, such as scans, and whoever asked should know."""
    try:
        for part in READERS[media_type](file):
            part["text"] = re.sub("[\x00-\x08\x0b-\x1f\x7f]", "", part["text"]).strip()
            if part["text"] or part["heading"] or part["page"]:
                yield part
    except (ElementTree.ParseError, zipfile.BadZipFile, ValueError, LookupError):
        raise Unreadable("this document is damaged") from None
    except RecursionError:
        raise Unreadable("this document is nested too deeply") from None
