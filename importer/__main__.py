"""Локальная обработка документов без сети."""
import argparse
import json
import sys
from pathlib import Path

from . import storage as db
from .export import export, validate_parts


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    for name in ("scan", "scan-folder"):
        sub.add_parser(name).add_argument("path", type=Path)
    sub.add_parser("sync-drive").add_argument("folder")
    for name in ("list", "sources"):
        sub.add_parser(name).add_argument("--json", action="store_true")
    sub.add_parser("review").add_argument("id", nargs="?")
    for name in ("edit", "approve", "reject", "reprocess", "history"):
        command = sub.add_parser(name)
        command.add_argument("id")
        if name == "approve":
            command.add_argument("--parts", default="card")
            command.add_argument("--revision", type=int, required=True)
        if name == "edit":
            command.add_argument("patch", type=Path)
    create = sub.add_parser("add")
    create.add_argument("source")
    create.add_argument("patch", type=Path)
    sub.add_parser("export").add_argument("--output", type=Path)
    preview = sub.add_parser("preview")
    preview.add_argument("--parts", default="card")
    preview.add_argument("--select", type=Path)
    return p


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def execute(args, home):
    state = db.read(home)
    works = state["works"]
    action = args.action
    if action == "sync-drive":
        from .drive import Drive, folder_id, sync

        root = folder_id(args.folder)
        drive = Drive.connect()
        try:
            counts = sync(drive, home, state, root)
        finally:
            drive.session.close()
        print(json.dumps(counts))
        return 1 if counts["failed"] else 0
    if getattr(args, "id", None):
        if args.id not in works:
            raise ValueError("Неизвестный идентификатор работы")
        row = works[args.id][-1]
    if action in ("scan", "scan-folder", "reprocess"):
        if action == "scan-folder":
            folder = args.path.resolve()
            if not folder.is_dir():
                raise ValueError("Папка не найдена")
            paths = sorted({f.resolve() for f in folder.rglob("*") if f.suffix.lower() == ".pdf"
                            and not f.is_symlink() and f.is_file() and not f.is_relative_to(home / "vault")})
            for source in state["sources"].values():
                for path in source["aliases"]:
                    if Path(path).is_relative_to(folder) and not Path(path).exists():
                        db.problem(state, path, "source_missing", "Файл отсутствует")
        elif action == "reprocess":
            paths = [Path(state["sources"][row["sourceFileId"]]["sourcePath"])]
        else:
            paths = [args.path]
        failed = 0
        for path in paths:
            display_name = state["sources"][row["sourceFileId"]].get("displayName") if action == "reprocess" else None
            src = db.scan(state, home, path, action == "reprocess", display_name=display_name)
            if not src:
                failed = 1
                print(path.name, state["errors"][str(path.resolve())]["processingErrors"], file=sys.stderr)
            else:
                print(path.name, src["sourceStatus"], *src["warnings"])
            db.write(home, state)
        if not paths:
            db.write(home, state)
        return failed
    if action in ("list", "sources", "history"):
        if action == "list":
            rows = [{**v[-1], "sourceStatus": state["sources"][v[-1]["sourceFileId"]]["sourceStatus"]}
                    for v in works.values()]
        elif action == "history":
            rows = works[args.id]
        else:
            rows = list(state["sources"].values())
            rows.extend(e for k, e in state["errors"].items()
                        if not any(s["sourcePath"] == k for s in rows))
        if action == "history" or args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            for record in rows:
                keys = ("id", "sourceFileId", "revision", "reviewStatus", "title", "authorRole", "sourceStatus",
                        "sourcePath", "warnings", "processingErrors")
                print(" · ".join(str(record[k]) for k in keys if record.get(k)))
        return 0
    if action == "review":
        from .review import review
        print(review(home, state, args.id))
        return 0
    if action == "export":
        dest = db.ROOT / "content"
        if args.output:
            dest = args.output.resolve()
            if (dest.is_relative_to(db.ROOT) or db.ROOT.is_relative_to(dest)
                    or home.is_relative_to(dest) or dest.is_relative_to(home)):
                raise ValueError("Укажите отдельную папку вне репозитория и PRESS_HOME")
        print(dest, export(home, state, dest))
        return 0
    if action == "preview":
        dest = home / "preview"
        print(dest, export(home, state, dest, True, validate_parts(args.parts),
                          read_json(args.select) if args.select else None))
        return 0
    if action == "add":
        row = db.add(state, home, args.source, read_json(args.patch))
    elif action == "edit":
        row = db.edit(state, home, row, read_json(args.patch))
    elif action == "approve":
        db.decide(state, row, args.revision, validate_parts(args.parts))
    elif action == "reject":
        db.decide(state, row, row["revision"], [])
    db.write(home, state)
    print(row["id"], row["revision"], row["reviewStatus"])
    return 0


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        home = db.private_home()
        with db.lock(home / ".lock"):
            return execute(args, home)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        print("Ошибка:", error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
