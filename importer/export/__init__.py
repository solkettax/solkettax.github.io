"""Public schema v1. Every byte of media is freshly rasterized."""
import datetime
import hashlib
import ipaddress
import json
import math
import os
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit

import pymupdf as pdf
from PIL import Image, ImageChops, ImageDraw

ROLES = {"author", "coauthor", "page_editor", "page_coeditor", "photographer"}
PARTS = {"card", "text", "images", "crop"}
STRINGS = {"title", "subtitle", "description", "author", "authorRole", "publicationDate",
           "publisher", "issueNumber", "genre", "category", "publicSourceUrl"}
REQUIRED = {"title", "author", "authorRole", "publicationDate", "publisher", "genre"}
ARRAYS = {"coauthors", "regions", "tags"}
EDITABLE = STRINGS | ARRAYS | {"content", "pageNumber", "featured", "boundingBoxes",
                               "photoBoxes", "imageCredits", "photoAlts", "photoCaptions"}
MAX_BYTES = 1_000_000_000


def validate_parts(value):
    parts = set(value.split(","))
    if "card" not in parts or parts - PARTS:
        raise ValueError("Укажите card и нужные части из text,images,crop.")
    return sorted(parts)


def public_url(url):
    ref = urlsplit(url)
    host = (ref.hostname or "").rstrip(".")
    blocked = ("drive.google.com", "docs.google.com", "googleusercontent.com",
               "googleapis.com", "localhost", "local", "internal", "lan", "home")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return False
    return (ref.scheme == "https" and ref.netloc == host and not ref.query and not ref.fragment
            and not re.search(r"[\\\s?#]", url)
            and re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", host)
            and not any(host == b or host.endswith("." + b) for b in blocked))


def valid_string(value):
    return isinstance(value, str) and value.strip() and not re.search(
        r"[\x00-\x08\x0b-\x1f]|(?:private|secret)[_ -]?(?:marker|sentinel|canary)|sourceHash|sourceFileId|manualOverrides|file://|"
        r"drive\.google\.com|docs\.google\.com", value, re.I)


def project(row, parts):
    """Whitelist, including nested array types. Never copy source keys implicitly."""
    if sorted(parts) != validate_parts(",".join(parts)):
        raise ValueError("Повторяющиеся части решения")
    out = {k: row[k] for k in sorted(STRINGS | ARRAYS | {"id", "slug", "pageNumber", "featured"})
           if row.get(k) is not None and row[k] != ""}
    if row.get("authorRole") not in ROLES:
        raise ValueError("Проверьте роль автора")
    if "text" in parts and row.get("content"):
        out["content"] = row["content"]
    if "images" in parts and row.get("photoBoxes") and row.get("imageCredits"):
        out["imageCredits"] = row["imageCredits"]
    for key in REQUIRED | {"id", "slug"}:
        if not isinstance(out.get(key), str) or not out[key].strip():
            raise ValueError("Заполните поле " + key)
    if not re.fullmatch("[a-f0-9]{32}", out["id"]) or not re.fullmatch("[a-z0-9-]+", out["slug"]):
        raise ValueError("Неверный ID или адрес")
    out["id"] = hashlib.sha256(("public:" + out["id"]).encode()).hexdigest()[:32]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", out["publicationDate"]):
        raise ValueError("Укажите дату в формате ГГГГ-ММ-ДД")
    datetime.date.fromisoformat(out["publicationDate"])
    if "publicSourceUrl" in out and not public_url(out["publicSourceUrl"]):
        raise ValueError("Разрешена только открытая ссылка HTTPS без параметров")
    pages = out.get("pageNumber")
    print_issue = "issueNumber" in out or "pageNumber" in out
    if print_issue:
        if not isinstance(out.get("issueNumber"), str) or not out["issueNumber"].strip():
            raise ValueError("Укажите номер печатного выпуска")
        if type(pages) is not list or not pages or not all(type(p) is int and p > 0 for p in pages):
            raise ValueError("Укажите печатные полосы списком положительных целых чисел")
    elif "publicSourceUrl" not in out or parts != ["card"]:
        raise ValueError("Онлайн-публикация допускает только карточку со ссылкой на оригинал")
    for k, v in out.items():
        if k in ARRAYS | {"imageCredits"}:
            ok = isinstance(v, list) and all(valid_string(s) for s in v)
        elif k == "featured":
            ok = type(v) is bool
        elif k == "pageNumber":
            continue
        else:
            ok = valid_string(v)
        if not ok:
            raise ValueError("Недопустимое значение поля " + k)
    if out.get("content") and out["authorRole"] == "author":
        n = len(out["content"].split())
        out.update(wordCount=n, characterCount=len(out["content"]), readingTime=max(1, math.ceil(n / 200)))
    return out


def checked(doc, boxes):
    if not isinstance(boxes, list) or len(boxes) > 4000:
        raise ValueError("Нужен список областей")
    result = []
    for box in boxes:
        if (not isinstance(box, list) or len(box) != 5 or type(box[0]) is not int
                or not 0 <= box[0] < len(doc)
                or not all(type(v) in (float, int) and math.isfinite(v) for v in box[1:])):
            raise ValueError("Область задаётся как [индекс PDF, x0, y0, x1, y1]")
        rect = pdf.Rect(box[1:])
        bounds = doc[box[0]].rect
        if rect.width < .1 or rect.height < .1 or not (bounds + (-.5, -.5, .5, .5)).contains(rect):
            raise ValueError("Проверьте границы на полосе " + str(box[0] + 1))
        result.append((box[0], rect & bounds))
    return result


def crop(path, boxes, exclude=(), *, mask_photos=False, allowed=(), scale=2.8):
    """Only paint selected pixels. Keep physical offsets, stack separate pages."""
    with pdf.open(path) as doc:
        pages = {}
        for page, area in checked(doc, boxes):
            pages.setdefault(page, []).append(area)
        if not pages:
            raise ValueError("Нет областей для вырезки")
        removed = checked(doc, list(exclude))
        photos = checked(doc, list(allowed))
        bounds = {}
        for page, areas in pages.items():
            total = pdf.Rect()
            for area in areas:
                total |= area
            bounds[page] = total
        width = max(r.width for r in bounds.values())
        height = sum(r.height for r in bounds.values()) + 8 * (len(pages) - 1)
        scale = min(scale, 5000 / width, 12000 / height, math.sqrt(30e6 / (width * height)))
        matrix = pdf.Matrix(scale, scale)
        layers = []
        for i, rect in bounds.items():
            page = doc[i]
            pix = page.get_pixmap(matrix=matrix, clip=rect, alpha=False, annots=False)
            layer = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

            def stencil(areas, inset=False):
                mask = Image.new("L", layer.size)
                draw = ImageDraw.Draw(mask)
                for area in areas:
                    r = area * matrix
                    start, end = (math.ceil, math.floor) if inset else (math.floor, math.ceil)
                    left, top = start(r.x0) - pix.x, start(r.y0) - pix.y
                    right, bottom = end(r.x1) - pix.x - 1, end(r.y1) - pix.y - 1
                    if min(right - left, bottom - top) >= 0:
                        draw.rectangle((left, top, right, bottom), fill=255)
                return mask

            mask = stencil(pages[i], True)
            hide = [r for p, r in removed if p == i]
            if mask_photos:
                hide.extend(pdf.Rect(info["bbox"]) for info in page.get_image_info())
            if hide:
                hidden = ImageChops.subtract(stencil(hide), stencil([r for p, r in photos if p == i], True))
                mask = ImageChops.subtract(mask, hidden)
            layer.paste("white", (0, 0, *layer.size), ImageChops.invert(mask))
            layers.append(layer)
        gap = max(1, round(8 * scale))
        size = max(im.width for im in layers), sum(im.height for im in layers) + gap * (len(layers)-1)
        if size[1] > 16000:
            raise ValueError("Слишком много полос для вырезки")
        result = Image.new("RGB", size, "white")
        y = 0
        for layer in layers:
            result.paste(layer, (0, y))
            y += layer.height + gap
        return result


def render_crop(path, row, images):
    allowed = row.get("photoBoxes", []) if images else []
    # Excluded photos must also disappear from large, overlapping page rectangles.
    removed = row["extracted"].get("photoBoxes", []) + row.get("photoBoxes", [])
    return crop(path, row.get("boundingBoxes", []) + allowed, removed,
                mask_photos=True, allowed=allowed)


def snapshot(home, row):
    key = row["sourceHash"]
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("Неверный ключ источника")
    path = home / "vault" / (key + ".pdf")
    if hashlib.sha256(path.read_bytes()).hexdigest() != key:
        raise ValueError("Повреждена закрытая копия PDF")
    return path


def render(home, row, parts, directory):
    out = project(row, parts)
    if not {"images", "crop"}.intersection(parts):
        return out
    path = snapshot(home, row)

    def save(image, suffix):
        name = f'{out["id"]}-{suffix}.webp'
        image.save(directory / name, "WEBP", quality=91, method=5)
        return "/media/" + name

    if "crop" in parts and row.get("boundingBoxes"):
        out["newspaperCrop"] = save(render_crop(path, row, "images" in parts), "crop")
    if "images" in parts and row.get("photoBoxes"):
        out["images"] = []
        for i, box in enumerate(row["photoBoxes"]):
            item = {"alt": out["title"]}
            for field, key in [("photoAlts", "alt"), ("photoCaptions", "caption")]:
                values = row.get(field, [])
                if not isinstance(values, list) or not all(s == "" or valid_string(s) for s in values):
                    raise ValueError("Проверьте поле " + field)
                if i < len(values) and values[i]:
                    item[key] = values[i]
            item["src"] = save(crop(path, [box]), str(i+1))
            out["images"].append(item)
    return out


def verify_folder(directory):
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise ValueError("Небезопасный путь экспорта")
    if directory.exists():
        for path in directory.rglob("*"):
            rel = path.relative_to(directory).as_posix()
            if path.is_symlink() or not (rel == "media" and path.is_dir()
                    or path.is_file() and re.fullmatch(r"publications\.json|media/[A-Za-z0-9_-]+\.webp", rel)):
                raise ValueError("Посторонние файлы в папке экспорта. Укажите пустой каталог.")


def choose(state, preview, default_parts, selection):
    if selection is not None and (not isinstance(selection, dict) or set(selection) - state["works"].keys()):
        raise ValueError("Проверьте список ID")
    for key, chain in state["works"].items():
        row = chain[-1]
        if preview:
            if row["reviewStatus"] in ("rejected", "error") or row["authorRole"] not in ROLES:
                continue
            if selection is None:
                yield row, default_parts
            elif key in selection:
                yield row, validate_parts(selection[key])
            continue
        if row["reviewStatus"] == "approved":
            row["reviewStatus"] = "published"
            state["released"][key] = json.loads(json.dumps(row))
        if key in state["released"]:
            saved = state["released"][key]
            decision = saved["approvalHistory"][-1]
            if decision["status"] != "approved" or decision["revision"] != saved["revision"]:
                raise ValueError("Отсутствует решение по этой ревизии")
            yield saved, decision["parts"]


def export(home, state, dest, preview=False, default_parts=None, selection=None):
    from ..storage import lock, write
    dest.parent.mkdir(parents=True, exist_ok=True)
    stage = dest.with_name("." + dest.name + ".stage")
    backup = dest.with_name("." + dest.name + ".previous")
    with lock(dest.with_name("." + dest.name + ".lock")):
        for folder in (dest, stage, backup):
            verify_folder(folder)
        if backup.exists():
            if dest.exists():
                shutil.rmtree(backup)
            else:
                os.replace(backup, dest)
        if stage.exists():
            shutil.rmtree(stage)
        media = stage / "media"
        media.mkdir(parents=True)
        try:
            rows = [render(home, row, parts, media) for row, parts in
                    choose(state, preview, default_parts, selection)]
            rows.sort(key=lambda r: (r["publicationDate"], r["slug"]), reverse=True)
            data = json.dumps(rows, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
            (stage / "publications.json").write_text(data, encoding="utf-8")
            verify_folder(stage)
            if sum(p.stat().st_size for p in stage.rglob("*") if p.is_file()) > MAX_BYTES:
                raise ValueError("Объём экспорта превышает 1 ГБ")
            if dest.exists():
                os.replace(dest, backup)
            try:
                os.replace(stage, dest)
                if not preview:
                    write(home, state)
            except BaseException:
                if dest.exists():
                    os.replace(dest, stage)
                if backup.exists():
                    os.replace(backup, dest)
                raise
            if backup.exists():
                shutil.rmtree(backup)
            return len(rows)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
