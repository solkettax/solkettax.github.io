"""Loopback-only preview. Never serve a workspace parent or a symlink."""
import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

home = Path(os.environ.get("PRESS_HOME", Path.home()/".savenko-press"))
review = "--review" in sys.argv
local = "--local" in sys.argv or review
root = home / "review" if review else (home / "local-dist" if local else Path("dist"))
if root.is_symlink():
    sys.exit("Папка сборки не может быть ссылкой.")
base = root.resolve()
if not (base / "index.html").is_file():
    sys.exit("Сначала соберите сайт.")
port = 4323 if review else (4321 if local else 4322)


class Preview(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(base), **kwargs)

    def send_head(self):
        path = Path(self.translate_path(self.path)).resolve()
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return self.send_error(403)
        if not path.is_relative_to(base) or (path.is_dir() and not (path / "index.html").resolve().is_relative_to(base)):
            return self.send_error(404)
        return super().send_head()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        if local:
            self.send_header("X-Robots-Tag", "noindex")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        super().end_headers()

    def list_directory(self, path):
        return self.send_error(404)

    def log_message(self, *args):
        pass


print(f"http://127.0.0.1:{port}/", flush=True)
ThreadingHTTPServer(("127.0.0.1", port), Preview).serve_forever()
