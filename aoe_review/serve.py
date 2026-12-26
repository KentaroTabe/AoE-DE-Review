"""閲覧画面を出す小さなサーバ。この Mac の中からしか開けない(127.0.0.1)。"""
import errno
import json
import mimetypes
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import analyze, opening
from .icons import Library

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
MATCHES = ROOT / "matches"
CHUNK = 1 << 20
ID = re.compile(r"[0-9a-f]{10}")
LOCK = threading.Lock()


def parse_range(header, size):
    """Range ヘッダを (始まり, 終わり) に直す。無ければ None、範囲外なら False。"""
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", header or "")
    if not m or (not m.group(1) and not m.group(2)):
        return None
    if m.group(1):
        a = int(m.group(1))
        b = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
    else:
        a, b = max(0, size - int(m.group(2))), size - 1
    return (a, b) if a <= b and a < size else False


def recording(folder):
    """元の録画の場所。消したか移したなら None。"""
    src = folder / "source.json"
    v = Path(json.loads(src.read_text(encoding="utf-8"))["video"]) if src.exists() else None
    return v if v and v.is_file() else None


def list_matches(folder=None):
    out = []
    for d in sorted((folder or MATCHES).glob("*/data.json")):
        j = json.loads(d.read_text(encoding="utf-8"))
        out.append({"id": j["id"], "meta": j["meta"], "recording": bool(recording(d.parent)),
                    "players": [{k: p[k] for k in ("id", "name", "civ", "team", "own")} for p in j["players"]]})
    return sorted(out, key=lambda m: m["meta"].get("recorded") or "", reverse=True)


def list_openings(goal, folder=None):
    """各試合の、開始から goal の時代に入るまでの要約。古い形の結果は比べられないので除く。"""
    conf = json.loads(analyze.CONFIG.read_text(encoding="utf-8"))["opening"]
    kinds = {i["key"]: i["kind"] for i in Library().items}
    found = [json.loads(d.read_text(encoding="utf-8")) for d in sorted((folder or MATCHES).glob("*/data.json"))]
    return [opening.summary(j, kinds, conf, goal) for j in found if j.get("version") == analyze.VERSION]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, value, status=200):
        b = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _file(self, path, base):
        path = path.resolve()
        if base.resolve() not in path.parents or not path.is_file():
            return self._json({"error": "見つかりません"}, 404)
        self._send(path)

    def _send(self, path):
        size = path.stat().st_size
        r = parse_range(self.headers.get("Range"), size)
        if r is False:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        a, b = r or (0, size - 1)
        self.send_response(206 if r else 200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(b - a + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-cache")
        if r:
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(path, "rb") as f:
            f.seek(a)
            left = b - a + 1
            while left > 0:
                d = f.read(min(CHUNK, left))
                if not d:
                    break
                try:
                    self.wfile.write(d)
                except (BrokenPipeError, ConnectionResetError):
                    return
                left -= len(d)

    def _local(self):
        """別のサイトから名前を偽って呼ばれるのを防ぐ。"""
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._local():
            return self._json({"error": "この Mac からだけ開けます"}, 403)
        p = self.path.split("?")[0]
        if p == "/":
            return self._file(WEB / "index.html", WEB)
        if p == "/api/matches":
            return self._json(list_matches())
        if p.startswith("/api/openings/") and p[14:] in opening.GOALS:
            return self._json(list_openings(p[14:]))
        if p == "/api/icons":
            return self._json(Library().items)
        if p.startswith("/icons/"):
            lib = Library()
            return self._file(lib.folder / p[7:], lib.folder)
        m = re.fullmatch(r"/match/([0-9a-f]{10})/([\w.]+)", p)
        if m:
            d = MATCHES / m.group(1)
            if m.group(2) == "video":
                v = recording(d)
                if v:
                    return self._send(v)
                return self._json({"error": "録画ファイルが元の場所にありません"}, 404)
            if m.group(2) == "notes":
                f = d / "notes.json"
                return self._json(json.loads(f.read_text(encoding="utf-8")) if f.exists() else [])
            return self._file(d / m.group(2), d)
        return self._file(WEB / p.lstrip("/"), WEB)

    def do_POST(self):
        origin = self.headers.get("Origin")
        if not self._local() or (origin and origin.split("//")[-1] != self.headers.get("Host")):
            return self._json({"error": "許可されていません"}, 403)
        n = int(self.headers.get("Content-Length") or 0)
        if n > CHUNK:
            return self._json({"error": "大きすぎます"}, 413)
        try:
            body = json.loads(self.rfile.read(n))
        except ValueError:
            return self._json({"error": "読めない内容です"}, 400)
        with LOCK:
            if self.path == "/api/icons" and isinstance(body, dict):
                lib = Library()
                item = lib.rename(body.get("key"), str(body.get("name") or "").strip()[:40], body.get("kind"))
                if not item:
                    return self._json({"error": "そのアイコンはありません"}, 404)
                lib.save()
                return self._json(item)
            m = re.fullmatch(r"/match/([0-9a-f]{10})/notes", self.path)
            if m and isinstance(body, list) and (MATCHES / m.group(1)).is_dir():
                try:
                    notes = [{"t": float(x["t"]), "text": str(x["text"])[:500]} for x in body]
                except (KeyError, TypeError, ValueError):
                    return self._json({"error": "読めない内容です"}, 400)
                (MATCHES / m.group(1) / "notes.json").write_text(json.dumps(notes, ensure_ascii=False, indent=1), encoding="utf-8")
                return self._json(notes)
        return self._json({"error": "見つかりません"}, 404)


class Server(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        """ブラウザが途中で接続を切るのはふつうのこと(動画の読み飛ばしなど)なので、何も出さない。"""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


def make_server(port, tries=1):
    """port が使われていたら、続く番号の空きを使う。"""
    for p in range(port, port + tries):
        try:
            return Server(("127.0.0.1", p), Handler)
        except OSError as e:
            if e.errno != errno.EADDRINUSE or p == port + tries - 1:
                raise
