"""Register an editorially verified online article from a local saved page."""
import argparse
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from . import storage as db
from .export import project

FIELDS = {"title", "subtitle", "description", "author", "authorRole", "coauthors",
          "publicationDate", "publisher", "genre", "publicSourceUrl"}


def register(home, state, page, fields):
    if not isinstance(fields, dict) or set(fields) - FIELDS:
        raise ValueError("Неизвестные поля карточки онлайн-публикации")
    existing = [chain[-1] for chain in state["works"].values()
                if chain[-1].get("publicSourceUrl") == fields.get("publicSourceUrl")
                and chain[-1].get("sourceKind") == "web"]
    project({**fields, "id": uuid4().hex, "slug": "online"}, ["card"])
    if existing:
        return existing[0]

    raw = page.read_bytes()
    if not raw or len(raw) > 10 * 1024**2:
        raise ValueError("Сохранённая копия HTML отсутствует или слишком велика")
    digest = hashlib.sha256(raw).hexdigest()
    archive = home / "vault" / (digest + ".html")
    db.atomic(archive, raw)

    source_id = uuid4().hex
    source = {
        "sourceFileId": source_id, "sourceRevision": 1, "sourceHash": digest,
        "sourcePath": str(archive), "sourceStatus": "ok", "lastStatus": "ok",
        "publicationDate": fields["publicationDate"], "issueNumber": "", "pageCount": 0,
        "hasText": True, "warnings": [], "processingErrors": [], "aliases": [str(archive)],
        "history": [], "displayName": page.name,
    }
    state["sources"][source_id] = source
    observed = {
        **fields, "sourceKind": "web", "boundingBoxes": [], "photoBoxes": [],
        "detectedSignature": fields["author"], "extractionMethod": "Ручная сверка онлайн-публикации",
        "reasons": ["Сверены подпись, дата и исходная ссылка."],
    }
    return db.new_row(state, source, observed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html", type=Path)
    parser.add_argument("metadata", type=Path)
    args = parser.parse_args()
    home = db.private_home()
    with db.lock(home / ".lock"):
        state = db.read(home)
        record = register(home, state, args.html, json.loads(args.metadata.read_text(encoding="utf-8-sig")))
        db.write(home, state)
    print(record["id"], record["revision"], record["reviewStatus"])


if __name__ == "__main__":
    main()
