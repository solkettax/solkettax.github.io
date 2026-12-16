import hashlib
import json

import pytest

from importer import storage as db
from importer.export import export
from importer.drive import Drive, FOLDER, PDF, folder_id, sync
from samples import make_issue


class FakeDrive:
    def __init__(self):
        self.documents = {}
        self.reads = []
        self.list_failure = False

    def add(self, name, data):
        self.documents["sample"] = {
            "id": "sample", "name": name, "mimeType": PDF, "size": str(len(data)),
            "version": str(len(self.reads) + 2),
            "md5Checksum": hashlib.md5(data, usedforsecurity=False).hexdigest(),
        }, data

    def check_root(self, root):
        assert root == "root"

    def list_page(self, parent, token=None):
        if parent == "root" and token is None:
            return [], "next"
        if parent == "root" and token == "next":
            if self.list_failure:
                raise RuntimeError("Временная ошибка")
            return [{"id": "nested", "mimeType": FOLDER}], None
        assert parent == "nested"
        return [metadata for metadata, _ in self.documents.values()], None

    def download(self, source_id):
        self.reads.append(source_id)
        return self.documents[source_id][1]


def fixture_pdf(tmp_path, **kwargs):
    return make_issue(tmp_path / "synthetic.pdf", **kwargs).read_bytes()


def test_drive_lifecycle(tmp_path):
    home = tmp_path / "private"
    home.mkdir()
    (home / "vault").mkdir()
    drive = FakeDrive()
    drive.add("09.03.pdf", fixture_pdf(tmp_path))
    state = db.read(home)

    assert sync(drive, home, state, "root")["imported"] == 1
    key, revisions = next(iter(state["works"].items()))
    slug = revisions[-1]["slug"]
    assert not state["released"]
    drive.add("renamed.pdf", drive.documents["sample"][1])
    assert sync(drive, home, db.read(home), "root")["unchanged"] == 1
    assert len(drive.reads) == 1
    state = db.read(home)
    row = state["works"][key][-1]
    db.decide(state, row, row["revision"], ["card"])
    verified = tmp_path / "verified"
    export(home, state, verified)
    old_export = json.loads((verified / "publications.json").read_text())

    drive.add("renamed.pdf", fixture_pdf(tmp_path, title="Дорога к реке"))
    state = db.read(home)
    assert sync(drive, home, state, "root")["imported"] == 1
    assert list(state["works"]) == [key]
    assert len(state["works"][key]) == 2
    assert state["works"][key][-1]["slug"] == slug
    export(home, state, verified)
    assert json.loads((verified / "publications.json").read_text()) == old_export

    drive.documents.clear()
    drive.list_failure = True
    with pytest.raises(RuntimeError):
        sync(drive, home, state, "root")
    assert state["drive"]["root"]["sample"]["present"]
    drive.list_failure = False
    assert sync(drive, home, state, "root")["removed"] == 1
    assert next(iter(state["sources"].values()))["sourceStatus"] == "source_missing"
    assert key in state["works"]


def test_reject_unsafe_folder_reference():
    assert folder_id("https://drive.google.com/drive/u/0/folders/test-id?usp=sharing") == "test-id"
    with pytest.raises(ValueError):
        folder_id("https://example.com/drive/folders/test-id")


def test_drive_api_rejects_incomplete_listing():
    class Response:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def json(self):
            return {"incompleteSearch": True}

    class Session:
        def get(self, url, *, params, timeout):
            assert url == "https://www.googleapis.com/drive/v3/files"
            assert params["pageToken"] == "next"
            assert "'root' in parents and trashed = false" in params["q"]
            return Response()

    with pytest.raises(RuntimeError, match="неполный список"):
        Drive(Session()).list_page("root", "next")


def test_changed_download_is_retried_without_replacing_previous_revision(tmp_path):
    home = tmp_path / "private"
    home.mkdir()
    (home / "vault").mkdir()
    drive = FakeDrive()
    original = fixture_pdf(tmp_path)
    drive.add("09.03.pdf", original)
    state = db.read(home)
    sync(drive, home, state, "root")
    drive.add("09.03.pdf", fixture_pdf(tmp_path, title="Дорога к реке"))
    metadata, expected = drive.documents["sample"]
    drive.documents["sample"] = metadata, original
    assert sync(drive, home, state, "root")["failed"] == 1
    row = next(iter(state["sources"].values()))
    assert row["sourceRevision"] == 1
    drive.documents["sample"] = metadata, expected
    assert sync(drive, home, db.read(home), "root")["imported"] == 1
    assert next(iter(db.read(home)["sources"].values()))["sourceRevision"] == 2


def test_named_articles_on_shared_page_use_only_declared_titles(tmp_path):
    home = tmp_path / "private"
    home.mkdir()
    (home / "vault").mkdir()
    drive = FakeDrive()
    data = fixture_pdf(tmp_path)
    drive.add("09.03 — Соседняя заметка + Несуществующий заголовок.pdf", data)
    state = db.read(home)
    assert sync(drive, home, state, "root")["imported"] == 1
    row, = [chain[-1] for chain in state["works"].values()]
    assert row["title"] == "Соседняя заметка"
    assert row["genre"] == "Информационная заметка"
    assert row["reviewStatus"] == "needs_review"
    assert row["detectedSignature"] == "" and row["boundingBoxes"] == []
    source, = state["sources"].values()
    assert any("Несуществующий заголовок" in warning for warning in source["warnings"])

    drive.add("09.03 — Мост через реку + Соседняя заметка.pdf", data)
    assert sync(drive, home, state, "root")["unchanged"] == 1
    assert drive.reads == ["sample"]
    assert {history[-1]["title"] for history in state["works"].values()} == {
        "Мост через реку", "Соседняя заметка",
    }
    assert len(state["works"][row["id"]]) == 1

    drive.add("09.03 — Мост через реку.pdf", data)
    sync(drive, home, state, "root")
    assert state["works"][row["id"]][-1]["reviewStatus"] == "rejected"
    assert not state["released"]
