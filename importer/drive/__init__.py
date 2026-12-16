"""Read-only Google Drive import into the existing private review queue."""

import hashlib
import re
from urllib.parse import urlsplit

from .. import storage as db

FOLDER = "application/vnd.google-apps.folder"
PDF = "application/pdf"
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
BASE = "https://www.googleapis.com/drive/v3/files"
MAX_PDF_BYTES = 128 * 1024**2
ID_PATTERN = re.compile(r"[A-Za-z0-9_-]+")


def file_id(value):
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise ValueError("Некорректный идентификатор Google Drive")
    return value


def folder_id(value):
    if ID_PATTERN.fullmatch(value):
        return value
    url = urlsplit(value)
    if url.scheme == "https" and url.netloc == "drive.google.com":
        match = re.fullmatch(r"/drive/(?:u/\d+/)?folders/([A-Za-z0-9_-]+)/?", url.path)
        if match:
            return match.group(1)
    raise ValueError("Укажите ID или ссылку на папку Google Drive")


class Drive:
    def __init__(self, session):
        self.session = session

    @classmethod
    def connect(cls):
        try:
            import google.auth
            from google.auth.transport.requests import AuthorizedSession
        except ImportError as exc:
            raise RuntimeError("Установите зависимости из requirements-drive.txt") from exc
        try:
            credentials, _ = google.auth.default(scopes=[SCOPE])
            return cls(AuthorizedSession(credentials))
        except google.auth.exceptions.GoogleAuthError as exc:
            raise RuntimeError("Не удалось получить учётные данные Google Drive") from exc

    def request(self, suffix="", **kwargs):
        try:
            response = self.session.get(BASE + suffix, timeout=(10, 90), **kwargs)
        except Exception as exc:
            raise RuntimeError("Не удалось подключиться к Google Drive") from exc
        if not 200 <= response.status_code < 300:
            response.close()
            raise RuntimeError(f"Google Drive вернул HTTP {response.status_code}")
        return response

    def check_root(self, root):
        with self.request("/" + file_id(root), params={
            "fields": "mimeType,trashed", "supportsAllDrives": "true",
        }) as response:
            metadata = response.json()
        if metadata["mimeType"] != FOLDER or metadata.get("trashed"):
            raise ValueError("Корневая папка Google Drive недоступна")

    def list_page(self, parent, token=None):
        params = dict(
            q=f"'{file_id(parent)}' in parents and trashed = false "
              f"and (mimeType = '{FOLDER}' or mimeType = '{PDF}')",
            fields="nextPageToken,incompleteSearch,files(id,name,mimeType,version,size,md5Checksum)",
            pageSize=100,
            supportsAllDrives="true",
            includeItemsFromAllDrives="true",
        )
        if token:
            params["pageToken"] = token
        with self.request(params=params) as response:
            payload = response.json()
        if payload.get("incompleteSearch"):
            raise RuntimeError("Google Drive вернул неполный список")
        return payload.get("files", []), payload.get("nextPageToken")

    def download(self, source_id):
        data = bytearray()
        with self.request("/" + file_id(source_id),
                          params={"alt": "media", "supportsAllDrives": "true"}, stream=True) as response:
            for chunk in response.iter_content(chunk_size=256 * 1024):
                if len(data) + len(chunk) > MAX_PDF_BYTES:
                    raise ValueError("Размер PDF превышает 128 МиБ")
                data.extend(chunk)
        return data


def inventory(drive, root):
    files = {}
    seen = set()
    folders = [file_id(root)]
    while folders:
        parent = folders.pop()
        if parent in seen:
            continue
        seen.add(parent)
        token = None
        tokens = set()
        while True:
            entries, token = drive.list_page(parent, token)
            for entry in entries:
                identifier = file_id(entry["id"])
                if entry["mimeType"] == FOLDER:
                    folders.append(identifier)
                elif entry["mimeType"] == PDF:
                    files[identifier] = entry
            if token is None:
                break
            if token in tokens:
                raise RuntimeError("Google Drive повторил токен следующей страницы")
            tokens.add(token)
    return files


def sync(drive, home, state, root):
    # A failed listing leaves both the previous inventory and source status intact.
    drive.check_root(root)
    files = inventory(drive, root)
    roots = state.setdefault("drive", {})
    previous = roots.setdefault(root, {})
    cache = home / "drive" / hashlib.sha256(root.encode()).hexdigest()
    for folder in (cache.parent, cache):
        if folder.is_symlink():
            raise ValueError("Ссылки в кэше Google Drive не допускаются")
        folder.mkdir(exist_ok=True, mode=0o700)

    counts = dict(imported=0, unchanged=0, removed=0, failed=0)
    # First remove stale cache entries so another missing alias is never treated as active.
    missing = [key for key, old in previous.items() if key not in files and old.get("present")]
    for key in missing:
        (cache / (file_id(key) + ".pdf")).unlink(missing_ok=True)
    for key in missing:
        path = cache / (file_id(key) + ".pdf")
        db.problem(state, str(path), "source_missing", "Файл вышел из области синхронизации")
        previous[key]["present"] = False
        counts["removed"] += 1
    db.write(home, state)

    for key, metadata in files.items():
        path = cache / (key + ".pdf")
        if path.is_symlink():
            raise ValueError("Ссылки в кэше Google Drive не допускаются")
        old = previous.get(key)
        version = str(metadata.get("version") or "")
        checksum = metadata.get("md5Checksum")
        name = metadata.get("name") or key
        same_content = old and (checksum == old.get("checksum") if checksum else
                                version and version == old.get("version"))
        try:
            if old and old.get("present") and not old.get("lastError") and same_content and path.is_file():
                if name != old.get("name"):
                    if not db.scan(state, home, path, force=True, display_name=name):
                        raise ValueError("PDF требует проверки")
                counts["unchanged"] += 1
            else:
                size = int(metadata.get("size", 0))
                if size > MAX_PDF_BYTES:
                    raise ValueError("Размер PDF превышает 128 МиБ")
                data = drive.download(key)
                if (size and len(data) != size) or (checksum and
                        hashlib.md5(data, usedforsecurity=False).hexdigest() != checksum):
                    raise ValueError("PDF изменился во время скачивания")
                if not db.scan(state, home, path, display_name=name, data=data):
                    raise ValueError("PDF требует проверки")
                db.atomic(path, data)
                counts["imported"] += 1
            previous[key] = dict(version=version, checksum=checksum, name=name, present=True)
        except (OSError, RuntimeError, ValueError) as exc:
            counts["failed"] += 1
            previous.setdefault(key, {"name": name, "present": False})["lastError"] = str(exc)
        db.write(home, state)
    return counts
