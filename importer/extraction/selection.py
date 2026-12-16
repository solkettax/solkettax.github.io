"""Owner-supplied article titles in filenames. Only exact matches are selected."""
from pathlib import Path
import re


DATE_PREFIX = re.compile(r"^\d{1,2}[.-]\d{1,2}(?:[.-]\d{2,4})?\s+[—–-]\s+")


def title_key(text):
    return "".join(char for char in text.casefold().replace("ё", "е") if char.isalnum())


def declared_titles(filename):
    stem = Path(filename).stem
    explicit = DATE_PREFIX.match(stem)
    if not explicit and " + " not in stem:
        return []
    value = stem[explicit.end():] if explicit else stem
    return list(dict.fromkeys(part.strip() for part in value.split(" + ") if part.strip()))


def select_titles(filename, sheets, signed, warnings):
    requested = declared_titles(filename)
    headings = {}
    for sheet in sheets:
        for block in sheet.visible:
            if block.size >= 1.15 * sheet.size and not any(line.vertical for line in block.lines):
                headings.setdefault(title_key(block.text), []).append((sheet, block))

    if not requested:
        # Legacy names such as 21.10.pdf still trigger normal signature detection.
        stem = Path(filename).stem
        if title_key(stem) not in headings:
            return signed, False
        requested = [stem]

    candidates = []
    visited = set()
    for title in requested:
        key = title_key(title)
        if key in visited:
            continue
        visited.add(key)
        byline_matches = [row for row in signed if title_key(row["title"]) == key
                          and row["authorRole"] in ("author", "coauthor")]
        title_matches = headings.get(key, [])
        if len(byline_matches) > 1 or len(title_matches) > 1:
            warnings.append(f"Несколько материалов с заголовком «{title}». Уточните полосу вручную.")
        elif byline_matches:
            row = byline_matches[0]
            row["filenameSelected"] = True
            row["reasons"].append("Заголовок выбран владельцем в названии PDF.")
            candidates.append(row)
        elif title_matches:
            sheet, block = title_matches[0]
            candidates.append({
                "title": block.text,
                "publicationDate": sheet.date,
                "issueNumber": sheet.issue,
                "pageNumber": [sheet.number or sheet.index + 1],
                "publisher": "Красный воин",
                "author": "Сергей Савенко",
                "authorRole": "author",
                "genre": "Информационная заметка",
                "detectedSignature": "",
                "confidence": .7,
                "extractionMethod": "Заголовок в имени PDF",
                "context": block.text,
                "boundingBoxes": [],
                "photoBoxes": [],
                "filenameSelected": True,
                "reasons": ["Заголовок указан владельцем в имени PDF и найден на полосе.",
                            "Личной газетной подписи нет. Проверьте авторство и отметьте границы заметки."],
            })
        else:
            warnings.append(f"Заголовок «{title}» из имени PDF не найден. Проверьте написание.")
    return candidates, True
