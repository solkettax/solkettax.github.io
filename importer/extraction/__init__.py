"""Закрытые кандидаты. Никакая оценка уверенности не заменяет одобрение."""
from datetime import date
from collections import Counter
from pathlib import Path
import re

import fitz

from ..layout import blocks, clean, body_size, order, prose, captions, CONTINUE
from .signatures import matches
from .selection import select_titles


MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
DATE = re.compile(r"(\d{1,2})\s+(" + "|".join(MONTHS) + r")\s+(\d{4})", re.I)
PRINTED = re.compile(r"^(?:с(?:тр)?\.?\s*)?(\d{1,3})$", re.I)


def header(page, items):
    """Align neighbouring folio lines to a date or issue line, including footers."""
    lines = [line for b in items for line in b.lines if
             line.rect.y0 < page.rect.height * .18 or line.rect.y1 > page.rect.height * .90]
    anchors = [l for l in lines if DATE.search(l.text) and "№" in l.text]
    if not anchors:
        anchors = [l for l in lines if DATE.search(l.text) or "№" in l.text]
    band = [l for l in lines if any(abs(a.rect.y0 - l.rect.y0) < a.size * .75 for a in anchors)]
    line = clean(" ".join(l.text for l in anchors if "выходит" not in l.text.lower()))
    serial = re.search(r"№\s*(\d+)", line)
    published = ""
    if m := DATE.search(line):
        day, month, year = m.groups()
        try:
            published = date(int(year), MONTHS.index(month.lower()) + 1, int(day)).isoformat()
        except ValueError:
            pass
    number = next((int(m[1]) for l in band if (m := PRINTED.fullmatch(l.text))), None)
    section = next((clean(l.text).capitalize() for l in band
                    if l.text.isupper() and not DATE.search(l.text) and len(l.text) > 2), "")
    return published, serial[1] if serial else "", number, section, band


class Sheet:
    def __init__(self, page):
        self.page = page
        self.index = page.number
        self.items = blocks(page)
        self.date, self.issue, self.number, self.section, band = header(page, self.items)
        self.visible = [b for b in self.items if not any(l in band for l in b.lines)]
        self.size = body_size(self.visible)
        self.headlines = [b for b in self.visible if b.size >= 1.65 * self.size
                          and len(b.text) > 4 and len(b.text) < 280]
        self.top = max((l.rect.y1 for l in band if l.rect.y1 < page.rect.height / 3), default=0)

    def title(self, byline, left, right):
        heads = [b for b in self.headlines if left <= b.x < right and b.y < byline.y
                 and b.x < byline.right]
        if not heads:
            return None
        # Ignore decorative drop caps, pull quotes and subordinate type.
        large = max(b.size for b in heads)
        return max((b for b in heads if b.size >= .9 * large), key=lambda b: b.y)

    def region(self, byline, whole):
        rect = fitz.Rect(self.page.rect)
        rect.y0 = self.top
        if whole:
            return rect, None
        # Vertical rules stop the search at independent side columns.
        rules = [d["rect"] for d in self.page.get_drawings() if d["type"] == "s"]
        for rule in rules:
            if rule.width < 2 and rule.height > 4 * self.size and rule.y0 <= byline.y <= rule.y1:
                if rule.x0 > byline.right:
                    rect.x1 = min(rect.x1, rule.x0)
                if rule.x1 < byline.x:
                    rect.x0 = max(rect.x0, rule.x1)
        title = self.title(byline, rect.x0, rect.x1)
        if title:
            rect.y0 = max(rect.y0, title.y - 1.6 * self.size)
            rect.x0 = max(rect.x0, title.x - 1.5 * self.size)
            for head in self.headlines:
                if abs(title.y - head.y) < self.size and head.x > title.right:
                    rect.x1 = min(rect.x1, head.x)
                if head.y > max(byline.bottom, title.bottom) and rect.x0 <= head.x < rect.x1:
                    rect.y1 = min(rect.y1, head.y - self.size)
            for rule in rules:
                if (rule.height < 2 and rule.width >= rect.width * .55 and
                        rule.y0 > max(byline.bottom, title.bottom)):
                    rect.y1 = min(rect.y1, rule.y0 - self.size)
        return rect, title

    def segment(self, byline, whole=False):
        rect, title = self.region(byline, whole)
        selected = [b for b in self.visible if rect.contains(b.rect)]
        subtitle = category = ""
        omit = [byline, title]
        if title:
            for b in selected:
                if b.y < title.y and abs(b.x - title.x) < self.size * 2:
                    category = b.text.capitalize()
                    omit.append(b)
                elif (b != title and b.size > self.size * 1.2 and abs(b.x - title.x) < self.size
                      and abs(b.y - title.bottom) < self.size * 1.5):
                    subtitle = b.text
                    omit.append(b)
        images = []
        for image in self.page.get_image_info():
            box = fitz.Rect(image["bbox"]) & self.page.rect
            if rect.contains(box) and min(box.width, box.height) > self.size * 2:
                images.append([self.index, *box])
        omit.extend(captions(selected, images, self.size))
        ordered = order(selected, self.size)
        text = prose(ordered, self.size, omit)
        return {
            "title": title.text if title else "",
            "subtitle": subtitle,
            "category": category,
            "content": text,
            "imageCredits": list(dict.fromkeys(b.text for b in ordered if
                                                b.text.lower().startswith("фото"))),
            "boundingBoxes": [b.box(self.index) for b in ordered],
            "photoBoxes": images,
            "pageNumber": [self.number or self.index + 1],
            "continuations": [b for b in ordered if CONTINUE.search(b.text)]
        }


def genre(text, category):
    if len(re.findall(r"^\s*[–—-]", text, re.M)) > 4 and text.count("?") >= 3:
        return "Интервью"
    if re.search(r"репортаж", category, re.I):
        return "Репортаж"
    if re.search(r"\b(?:родился|родилась|детств\w*|по профессии|биограф\w*)\b", text, re.I):
        return "Портретный очерк"
    return "Статья"


def candidate(sheet, byline, raw, role_info, sheets):
    role, names, why = role_info
    whole = role.startswith("page_")
    result = sheet.segment(byline, whole)
    reasons = [why]
    if not whole:
        for mark in result["continuations"]:
            number = re.search(r"\b(\d{1,3})\b", mark.text)
            other = next((s for s in sheets if number and s.number == int(number[1])), None)
            if not other or sheet == other:
                continue
            reciprocal = next((b for b in other.visible if CONTINUE.match(b.text)
                               and re.search(rf"\b{sheet.number}\b", b.text)), None)
            if not reciprocal:
                continue
            segment = other.segment(reciprocal)
            earlier = other.index < sheet.index
            if earlier and segment["title"]:
                result["title"] = segment["title"]
            for key in ("content", "imageCredits", "boundingBoxes", "photoBoxes", "pageNumber"):
                a, b = (segment[key], result[key]) if earlier else (result[key], segment[key])
                result[key] = a + ("\n\n" if key == "content" else []) + b
            reasons.append("Встречные ссылки на продолжение в колонтитулах материала.")
    result.pop("continuations")
    if whole:
        result["title"] = sheet.section or "Подготовка полосы"
    reliable = bool(result["title"] and sheet.number and sheet.issue and sheet.date)
    result["title"] = result["title"] or "Требуется проверка заголовка"
    if reliable:
        reasons.append("Найдены заголовок, номер, печатная полоса и дата.")
    else:
        reasons.append("Часть выходных данных или заголовок требуют ручной сверки.")
    if result["photoBoxes"]:
        reasons.append("Фотографии внутри границ. Проверьте принадлежность и разрешения.")
    near = sorted(sheet.visible, key=lambda b: abs(byline.y - b.y) + abs(byline.x - b.x))[:3]
    return {
        **result,
        "publicationDate": sheet.date, "issueNumber": sheet.issue, "publisher": "Красный воин",
        "author": clean(raw), "detectedSignature": raw, "authorRole": role, "coauthors": names,
        "genre": "Подготовка полосы" if whole else genre(result["content"], result["category"]),
        "context": clean(" ".join(b.text for b in near))[:420],
        "confidence": .25 if role in {"unknown", "mention"} else (.9 if reliable else .55),
        "reasons": reasons, "extractionMethod": "PyMuPDF: текстовый слой и геометрия полосы"
    }


def extract(path: Path, *, display_name=None) -> dict:
    try:
        doc = fitz.open(path)
    except (fitz.FileDataError, fitz.EmptyFileError) as exc:
        raise ValueError("Повреждённый или пустой PDF") from exc
    with doc:
        if not doc.is_pdf or doc.needs_pass or not len(doc):
            raise ValueError("Недоступный, пустой или защищённый PDF")
        sheets = [Sheet(p) for p in doc]
        warnings, candidates = [], []
        pairs = Counter((s.date, s.issue) for s in sheets if s.date and s.issue)
        published, issue = pairs.most_common(1)[0][0] if pairs else ("", "")
        for sheet in sheets:
            if not sheet.date or not sheet.issue:
                sheet.date, sheet.issue = published, issue
        if not (published and issue):
            warnings.append("Нет даты или номера в колонтитулах. Требуется проверка.")
        file_date = re.search(r"(?<!\d)(\d{1,2})[.-](\d{1,2})(?!\d)", Path(display_name or path).stem)
        if published and file_date:
            expected = date.fromisoformat(published)
            if (expected.day, expected.month) != tuple(map(int, file_date.groups())):
                warnings.append("Дата в имени файла отличается от даты в колонтитуле.")
        for sheet in sheets:
            if not sheet.items:
                warnings.append(f"Страница PDF {sheet.index + 1} без текста. Нужна OCR или ручная проверка.")
                continue
            for b, raw, info in matches(sheet.visible):
                if not sheet.number:
                    warnings.append(f"Печатная полоса не определена. Использована страница PDF {sheet.index + 1}.")
                candidates.append(candidate(sheet, b, raw, info, sheets))
        candidates, selected = select_titles(display_name or path.name, sheets, candidates, warnings)
        return {"filenameSelection": selected, "publicationDate": published, "issueNumber": issue, "pageCount": len(doc),
                "hasText": any(s.items for s in sheets), "warnings": warnings, "candidates": candidates}
