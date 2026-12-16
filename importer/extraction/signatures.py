"""Look for bylines, not just surnames. Uncertain matches never become authors."""
from difflib import SequenceMatcher
import re

from ..layout import clean

NAME = re.compile(r"(?<![а-яё])(?:серге[йяю]|сергеем|с\.?)\s*савенко(?![а-яё])", re.I)
BYLINE = re.compile(r"(?:(?:Сергей|С\.?)\s*Савенко)\s*[.,;]?", re.I)
PERSON = re.compile(r"(?<!\w)([А-ЯЁ][а-яё]+|[А-ЯЁ]\.)\s+([А-ЯЁ][а-яёА-ЯЁ-]{2,})\b")
PREFIX = re.compile(
    r"^(?:(?:материал|текст|полосу|беседу|репортаж)\s+(?:подготовил[аи]?|в[её]л[аи]?)\s+)?"
    r"(?:(?:курсант\w*|студент\w*)\s+(?:\d+(?:-?го)?\s+курса\s+)?(?:вумо\s+)?)?", re.I
)

AFFILIATED_BYLINE = re.compile(
    r"(?:Сергей|С\.?)\s*Савенко\s*,\s*"
    r"курсант(?:\s+\d+(?:-?(?:го|й))?\s+курса)?\s+ВУМО"
    r"(?:\s*,\s*[а-яё-]+(?:\s+[а-яё-]+)*\s+(?:область|край|республика))?\s*\.?",
    re.I,
)


def compact(text):
    return re.sub(r"[\s\u00ad-]+", "", text.casefold())


def fuzzy(text):
    for word in re.findall(r"(?:сергей|с\.)\s+([а-яё0-9]+)", text.casefold()):
        if SequenceMatcher(None, "савенко", word).ratio() >= .81:
            return True
    return False


def classify(text):
    packed = compact(text)
    if not (NAME.search(text) or re.search(r"(?:серге[йяю]|с\.)савенко[.,;]?$|савенко(?:сергей|с\.)", packed)):
        if fuzzy(text) or packed.strip(".") == "савенко":
            return "unknown", [], "Неполное или нечёткое совпадение. Проверьте имя."
        return None
    if re.match(r"^(?:фото(?:графии)?|сним(?:ки|ок))\b", text, re.I):
        return "photographer", [], "Подпись к фотографии. Авторство текста не установлено."
    if AFFILIATED_BYLINE.fullmatch(text):
        return "author", [], "Именная подпись с указанием курса и учебного заведения."
    residue = PREFIX.sub("", text)
    parts = re.split(r"\s+и\s+|\s*[,;]\s*", residue.strip(".,;"), flags=re.I)
    names = []
    target = False
    for part in parts:
        part = PREFIX.sub("", part)
        if BYLINE.fullmatch(part) or re.fullmatch(r"(?:сергей|с\.?)савенко", compact(part)):
            target = True
        elif match := PERSON.fullmatch(part):
            names.append(f"{match[1]} {match[2].title()}")
        else:
            # Even multiple names are not evidence of a shared byline in prose.
            break
    else:
        if target and re.match(r"^полосу\s+подготовил", text, re.I):
            multiple = names or re.match(r"^полосу\s+подготовили", text, re.I)
            return ("page_coeditor" if multiple else "page_editor", names,
                    "Общая подпись о подготовке полосы. Отдельные тексты не атрибутированы.")
        if target:
            return ("coauthor" if names else "author", names, "Именная подпись к материалу.")
    if re.match(r"^(?:курсант|полосу|материал|текст|репортаж)\b", text, re.I):
        return "unknown", [], "Формат подписи требует проверки."
    return "mention", [], "Имя внутри текста. Подпись автора не подтверждена."


def matches(items):
    for b in items:
        # Keep hard line breaks in detectedSignature, including hyphenated names.
        raw = "\n".join(line.text for line in b.lines)
        role = classify(clean(re.sub(r"-\s*\n", "", raw)))
        if role:
            yield b, raw, role
