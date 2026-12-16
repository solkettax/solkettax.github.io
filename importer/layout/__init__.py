"""Полосы, колонки и порядок чтения. Координаты в пунктах PDF."""
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import re

import fitz


def clean(text):
    return " ".join(text.split())


@dataclass
class Line:
    text: str
    rect: fitz.Rect
    size: float
    font: str
    vertical: bool


@dataclass(eq=False)
class Block:
    lines: list[Line]

    def __post_init__(self):
        self.rect = fitz.Rect()
        for line in self.lines:
            self.rect |= line.rect
        self.x, self.y, self.right, self.bottom = self.rect
        self.size = self.lines[0].size
        self.text = clean(" ".join(line.text for line in self.lines))

    def box(self, index):
        return [index, *self.rect]


def blocks(page):
    """Split runs of differing sizes and adjacent cells in merged PDF blocks."""
    result = []
    for group in page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)["blocks"]:
        current = []
        for raw in group["lines"]:
            spans = [s for s in raw["spans"] if s.get("alpha", 255)
                     and s.get("char_flags", 24) & 24]
            text = "".join(s["text"] for s in spans).strip()
            if not text:
                continue
            main = max(spans, key=lambda s: len(s["text"]))
            line = Line(text, fitz.Rect(raw["bbox"]), round(main["size"], 1),
                        main["font"], abs(raw["dir"][1]) > .5)
            if current:
                prev = current[-1]
                if (abs(prev.size - line.size) > 1 or line.vertical != prev.vertical
                        or line.rect.y0 < prev.rect.y0 - 1
                        or line.rect.x0 > prev.rect.x1 + line.size * 3):
                    result.append(Block(current))
                    current = []
            current.append(line)
        if current:
            result.append(Block(current))
    return result


def body_size(items):
    counts = Counter()
    for b in items:
        counts[b.size] += len(b.text)
    return counts.most_common(1)[0][0] if counts else 10


def order(items, size):
    """Read columns between spanning headlines, appending sidebars after prose."""
    items = sorted(items, key=lambda b: b.y)
    # A sidebar crossing several articles belongs after the main reading flow.
    heads = [b for b in items if b.size >= 2 * size and b.rect.width > 8 * size]
    sidebar = []
    if len(heads) > 1:
        for i, b in enumerate(items):
            later = [t.right for t in heads if t.y > b.y]
            if (later and b.text.isupper() and 1.15 * size < b.size < 1.55 * size
                    and b.y > heads[0].y and b.x > max(later)):
                side_x = b.x - 3 * size
                sidebar = [part for part in items[i:] if part.x >= side_x]
                break
    rows = []
    for b in items:
        if b in sidebar:
            continue
        if b in heads or not rows:
            rows.append([])
        rows[-1].append(b)
    rows.append(sidebar)
    ordered = []
    for row in rows:
        # Keep indented lines in their column even when each is its own PDF block.
        columns = []
        for b in sorted(row, key=lambda b: b.x):
            if not columns or b.x > columns[-1][0].x + 2 * size:
                columns.append([])
            columns[-1].append(b)
        for column in columns:
            ordered.extend(sorted(column, key=lambda b: b.y))
    return ordered


# Keep orthographic compounds and particle suffixes when joining printed lines.
COMPOUND = re.compile(
    r"(?:^|\s)(?:военно|северо|юго|северо-восточно|финансово|кое|вице|экс|пресс|"
    r"интернет|генерал|штаб|[а-яё]+[0-9]+|\d+)-$", re.I
)


def is_compound(before, text):
    if COMPOUND.search(before) or text[:1].isupper() or text[:1].isdigit():
        return True
    if re.search(r"\bпо-$", before, re.I) and re.match(r"[а-яё]+(?:ому|ему|ски|ьи)\b", text, re.I):
        return True
    if re.search(r"\bиз-$", before, re.I) and re.match(r"(?:за|под)\b", text, re.I):
        return True
    return (re.search(r"\b(?:кто|что|как|когда|где|какой|куда|который|всё)-$", before, re.I)
            and re.match(r"(?:то|нибудь|либо|таки)\b", text, re.I))


CREDIT = re.compile(r"^(?:ФОТО\b|(?:Полосу|Материал|Текст) подготовил|"
                    r"(?:Курсант\w*\s+)?(?:[А-ЯЁ][а-яё]+|[А-ЯЁ]\.)\s+[А-ЯЁ-]{3,}\.?$)", re.S)
CONTINUE = re.compile(r"^(?:\(?\s*(?:Продолжение|Окончание|Начало)\s+(?:на|со?|см\.)\s+)", re.I)


def join_line(before, text):
    if before.endswith("\u00ad"):
        return before[:-1] + text
    if before.endswith("-") and len(before) > 1 and before[-2].isalnum():
        if is_compound(before, text):
            return before + text
        return before[:-1] + text
    return before + " " + text if before else text


def prose(items, size, omit=()):
    paragraphs = []
    # Exclude visually separate reference insets from flowing prose. They are
    # still included in the edition crop, where their original placement survives.
    labels = [b for b in items if b.text.upper() in {"СПРАВКА", "ДЛЯ СПРАВКИ", "НАША СПРАВКА"}]
    sections = sum(b.size >= 2 * size and b.rect.width > 8 * size for b in items) > 1
    for block in items:
        if (block in omit or block.lines[0].vertical or CREDIT.search(block.text)
                or CONTINUE.search(block.text)):
            continue
        if any(abs(block.x - label.x) < size and 0 < block.y - label.bottom < size
               for label in labels):
            continue
        if block.size > size * 1.14:
            if (sections and len(block.text) > 4 and
                    (block.size >= 2 * size or block.size > 1.5 * size and block.text.isupper())):
                paragraphs.append(block.text)
            continue
        for i, line in enumerate(block.lines):
            text = clean(line.text)
            same_row = i and abs(line.rect.y0 - block.lines[i-1].rect.y0) < size * .3
            # Fully justified text can be split into one PDF line per word.
            start = not same_row and (
                not paragraphs or line.rect.x0 > block.x + size * .85
                or (i == 0 and paragraphs[-1].endswith((".", "!", "?", "…", "»", ":"))
                    and (text[:1].isupper() or re.match(r"[–—-]\s", text))))
            if start and not (paragraphs and paragraphs[-1].endswith(("-", "\u00ad"))):
                paragraphs.append(text)
            elif paragraphs:
                paragraphs[-1] = join_line(paragraphs[-1], text)
            else:
                paragraphs.append(text)
    return "\n\n".join(paragraphs).replace("\u00ad", "")


def captions(items, images, size):
    """Short photo captions in a different typeface from the running text."""
    fonts = Counter()
    for b in items:
        for line in b.lines:
            if abs(line.size - size) < .5:
                fonts[line.font] += len(line.text)
    body = fonts.most_common(1)[0][0] if fonts else None
    for _, x, _, right, bottom in images:
        for b in items:
            if (0 < b.y - bottom < 1.2 * size and abs(b.x - x) < size
                    and b.right <= right + size and len(b.lines) <= 3
                    and b.lines[0].font != body):
                yield b


def reflow(path: Path, boxes: list) -> str:
    """Respect edited box order and exclude every line outside selection."""
    cache, selected, seen, omit = {}, [], set(), set()
    with fitz.open(path) as doc:
        for index, *coords in boxes:
            if index not in cache:
                page = doc[index]
                parts = blocks(page)
                images = [[index, *i["bbox"]] for i in page.get_image_info()]
                exclude = set(captions(parts, images, body_size(parts)))
                cache[index] = parts, exclude
            rect = fitz.Rect(coords)
            parts, exclude = cache[index]
            for block in parts:
                lines = []
                for line in block.lines:
                    if id(line) in seen:
                        continue
                    if (rect & line.rect).get_area() >= line.rect.get_area() * .96:
                        seen.add(id(line))
                        lines.append(line)
                if lines:
                    selected.append(Block(lines))
                    if block in exclude:
                        omit.add(selected[-1])
    return prose(selected, body_size(selected), omit)
