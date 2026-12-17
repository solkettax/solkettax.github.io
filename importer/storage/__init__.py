"""Private source vault, ordered revisions and a single-writer catalogue."""
import hashlib
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pymupdf as pdf

from ..export import ARRAYS, EDITABLE, STRINGS, checked, project, snapshot

ROOT = Path(__file__).resolve().parents[2]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def private_home():
    home = Path(os.environ.get("PRESS_HOME", Path.home() / ".savenko-press")).expanduser().resolve()
    if home.is_relative_to(ROOT) or ROOT.is_relative_to(home):
        raise ValueError("PRESS_HOME должен находиться отдельно от репозитория")
    home.mkdir(parents=True, mode=0o700, exist_ok=True)
    for name in ("vault", "review", "preview", "state.json", ".lock"):
        if (home / name).is_symlink():
            raise ValueError("Ссылки в закрытой папке не допускаются")
    (home / "vault").mkdir(mode=0o700, exist_ok=True)
    return home


@contextmanager
def lock(path):
    if path.is_symlink():
        raise ValueError("Небезопасный путь блокировки")
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def read(home):
    path = home / "state.json"
    if not path.exists():
        return dict(version=1, sources={}, works={}, released={}, errors={})
    state = json.loads(path.read_text(encoding="utf-8"))
    if state["version"] != 1:
        raise ValueError("Неподдерживаемая версия каталога")
    return state


def write(home, state):
    atomic(home / "state.json", json.dumps(state, ensure_ascii=False, allow_nan=False).encode())


def slugify(title, used):
    table = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                     "a b v g d e yo zh z i y k l m n o p r s t u f kh ts ch sh shch _ y _ e yu ya".split()))
    stem = "".join(table.get(c, c) for c in title.lower())
    stem = re.sub("[^a-z0-9]+", "-", stem)[:85].strip("-") or "material"
    value = stem
    n = 1
    while value in used:
        n += 1
        value = f"{stem}-{n}"
    return value


def new_row(state, source, extracted, old=None, manual=None, status="needs_review", errors=None):
    rows = state["works"]
    key = old["id"] if old else uuid4().hex
    slug = old["slug"] if old else slugify(extracted.get("title", ""),
                                            {chain[-1]["slug"] for chain in rows.values()})
    if manual is None:
        manual = old["manualOverrides"] if old else {}
    row = {**extracted, **manual, "id": key, "slug": slug, "revision": len(rows.get(key, [])) + 1,
           "extracted": extracted, "manualOverrides": manual, "processingErrors": errors or [],
           "reviewStatus": status, "approvalHistory": list(old["approvalHistory"]) if old else [],
           "createdAt": old["createdAt"] if old else now(), "revisedAt": now(),
           **{k: source[k] for k in ("sourceHash", "sourceRevision", "sourceFileId", "sourcePath")}}
    rows.setdefault(key, []).append(row)
    return row


def match(old, candidate):
    """Match only within one source, by extracted identity before manual edits."""
    previous = old["extracted"]
    if previous.get("filenameSelected") or candidate.get("filenameSelected"):
        from ..extraction.selection import title_key
        if title_key(previous.get("title", "")) != title_key(candidate.get("title", "")):
            return 0
    same_page = previous.get("pageNumber") == candidate.get("pageNumber")
    same_role = previous.get("authorRole") == candidate.get("authorRole")
    same_title = previous.get("title") == candidate.get("title")
    same_name = previous.get("detectedSignature") == candidate.get("detectedSignature")
    if not (same_title or (same_page and (same_name or same_role))):
        return 0
    return 8*same_title + 4*same_page + 2*same_role + same_name


def layout_changes(home, row):
    """Keep automatic text separate from manual text so a replacement can reflow it."""
    from ..layout import reflow
    values = row["manualOverrides"]
    if row.get("sourceKind") == "web":
        if row.get("boundingBoxes") or row.get("photoBoxes") or row.get("content"):
            raise ValueError("Онлайн-карточка содержит только ссылку и редакционные сведения")
        return
    path = snapshot(home, row)
    with pdf.open(path) as doc:
        for key in ("boundingBoxes", "photoBoxes"):
            checked(doc, row.get(key, []))
    if "boundingBoxes" in values and "content" not in values:
        row["content"] = reflow(path, row["boundingBoxes"])


def reconcile(state, home, source, candidates, selected=False):
    old = [chain[-1] for chain in state["works"].values()
           if chain[-1]["sourceFileId"] == source["sourceFileId"]]
    pairs = sorted(((0 if row["extracted"].get("manualEntry") else match(row, c), i, j) for i, row in enumerate(old)
                    for j, c in enumerate(candidates)), reverse=True)
    matched = {}
    taken = set()
    for score, i, j in pairs:
        if score and i not in taken and j not in matched:
            matched[j] = old[i]
            taken.add(i)
    for j, candidate in enumerate(candidates):
        prev = matched.get(j)
        if prev and prev["sourceHash"] == source["sourceHash"] and prev["extracted"] == candidate:
            continue
        status = ("detected" if not prev and candidate.get("confidence", 0) >= .9
                  and candidate.get("authorRole") in ("author", "coauthor") else "needs_review")
        row = new_row(state, source, candidate, prev, status=status)
        if prev and row["manualOverrides"]:
            try:
                layout_changes(home, row)
            except (ValueError, RuntimeError) as err:
                row.update(reviewStatus="error", processingErrors=[str(err)])
    for i, row in enumerate(old):
        if i in taken:
            continue
        if selected and row["reviewStatus"] not in ("published", "rejected"):
            new_row(state, source, row["extracted"], row, status="rejected",
                    errors=["Работа отсутствует в списке заголовков в имени PDF."])
        elif row["sourceHash"] != source["sourceHash"]:
            new_row(state, source, row["extracted"], row, status="error",
                    errors=["Подпись не найдена в новой версии. Сравните с прошлой ревизией."])


def locate(state, path):
    return next((s for s in state["sources"].values() if path in s["aliases"]), None)


def problem(state, path, status, message):
    source = locate(state, path)
    if source and source["sourcePath"] == path:
        alternate = next((p for p in source["aliases"] if p != path and Path(p).is_file()
                          and not state["errors"].get(p)), None)
        if alternate:
            source["sourcePath"] = alternate
        else:
            source.update(sourceStatus=status, processingErrors=[message])
    state["errors"][path] = dict(sourcePath=path, sourceStatus=status, processingErrors=[message])


def scan(state, home, path, force=False, *, display_name=None, data=None):
    from ..extraction import extract
    from ..extraction.selection import declared_titles
    path = path.resolve()
    name = str(path)
    try:
        if data is None:
            data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        source = locate(state, name)
        duplicate = next((s for s in state["sources"].values() if digest == s["sourceHash"]), None)
        if not source and not duplicate:
            past = next((s for s in state["sources"].values() if any(
                entry["sourceHash"] == digest for entry in s["history"])), None)
            if past:
                state["errors"].pop(name, None)
                return past
        if duplicate and declared_titles(display_name or path.name):
            force = True
        if not source and duplicate and force:
            source = duplicate
            if name not in source["aliases"]:
                source["aliases"].append(name)
        if duplicate and not force:
            if source and source is not duplicate:
                source["aliases"].remove(name)
                if source["sourcePath"] == name:
                    source.update(sourcePath=next(iter(source["aliases"]), ""),
                                  sourceStatus="source_missing")
            state["errors"].pop(name, None)
            if name not in duplicate["aliases"]:
                duplicate["aliases"].append(name)
            if (duplicate["sourceStatus"] in ("error", "source_missing")
                    or not Path(duplicate["sourcePath"]).is_file()):
                duplicate.update(sourcePath=name, sourceStatus=duplicate["lastStatus"], processingErrors=[])
                for chain in state["works"].values():
                    if chain[-1]["sourceFileId"] == duplicate["sourceFileId"]:
                        chain[-1]["sourcePath"] = name
            return duplicate
        # Run on the exact bytes that are hashed, retaining the basename for date checks.
        with tempfile.TemporaryDirectory(dir=home) as tmp:
            local = Path(tmp) / path.name
            local.write_bytes(data)
            result = extract(local, display_name=display_name) if display_name else extract(local)
        atomic(home / "vault" / (digest + ".pdf"), data)
    except Exception as e:
        status = "source_missing" if isinstance(e, FileNotFoundError) else "error"
        problem(state, name, status, str(e))
        return None

    state["errors"].pop(name, None)
    if source is None:
        source = dict(sourceFileId=uuid4().hex, aliases=[name], sourceRevision=0, history=[])
        state["sources"][source["sourceFileId"]] = source
    changed = source.get("sourceHash") != digest
    if changed:
        if source["sourceRevision"]:
            source["history"].append({k: source[k] for k in ("sourceHash", "sourceRevision", "sourcePath")})
            source["aliases"] = [name]
        source["sourceRevision"] += 1
    status = "needs_ocr" if not result["hasText"] else (
        "source_changed" if source["sourceRevision"] > 1 else "ok")
    source.update({k: result[k] for k in ("publicationDate", "issueNumber", "pageCount", "hasText", "warnings")})
    source.update(sourceHash=digest, sourcePath=name, sourceStatus=status, lastStatus=status, processingErrors=[])
    source["displayName"] = display_name or path.name
    reconcile(state, home, source, result["candidates"], result.get("filenameSelection", False))
    return source


def edit(state, home, old, patch):
    if not isinstance(patch, dict) or set(patch) - EDITABLE:
        raise ValueError("Разрешены только редактируемые поля")
    values = {**old["manualOverrides"], **patch}
    for key in list(values):
        value = values[key]
        if value is None:
            del values[key]
        elif key in STRINGS | {"content"} and not isinstance(value, str):
            raise ValueError("Нужна строка в поле " + key)
        elif key in ARRAYS | {"photoAlts", "photoCaptions", "imageCredits"} and (
                not isinstance(value, list) or not all(isinstance(s, str) for s in value)):
            raise ValueError("Нужен список строк в поле " + key)
        elif key == "featured" and type(value) is not bool:
            raise ValueError("Нужен true или false")
        elif key == "pageNumber" and (not isinstance(value, list)
                or not all(type(v) is int and v > 0 for v in value)):
            raise ValueError("Нужен список печатных полос")
    if values == old["manualOverrides"] and old["reviewStatus"] not in ("rejected", "error"):
        return old
    row = new_row(state, old, old["extracted"], old, values)
    layout_changes(home, row)
    return row


def add(state, home, src_id, patch):
    source = state["sources"][src_id]
    data = {"manualEntry": True, "authorRole": "unknown", "detectedSignature": "",
            "context": "", "reasons": ["Ручной ввод"], "confidence": 0,
            "extractionMethod": "Ручной ввод", "title": patch.get("title", ""),
            "publicationDate": source["publicationDate"], "issueNumber": source["issueNumber"],
            "boundingBoxes": [], "photoBoxes": []}
    if not isinstance(data["title"], str) or not data["title"]:
        raise ValueError("Укажите заголовок")
    old = new_row(state, source, data)
    return edit(state, home, old, patch)


def decide(state, row, revision, parts):
    if revision != row["revision"]:
        raise ValueError("Ревизия устарела. Сверьте материал заново.")
    if parts:
        source = state["sources"][row["sourceFileId"]]
        if (source["sourceStatus"] in ("error", "source_missing") or row["reviewStatus"] == "error"
                or hashlib.sha256(Path(source["sourcePath"]).read_bytes()).hexdigest() != row["sourceHash"]):
            raise ValueError("Проверьте источник и повторите импорт")
        project(row, parts)
        status = "approved"
    else:
        status = "rejected"
        state["released"].pop(row["id"], None)
    row["reviewStatus"] = status
    row["approvalHistory"].append(dict(status=status, revision=revision, parts=parts, at=now()))
