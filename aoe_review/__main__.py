"""まだ解析していない録画を解析してから、閲覧画面を開く。

    python3 -m aoe_review            このフォルダの録画をすべて対象にする
    python3 -m aoe_review 録画.mp4   場所を指定して解析する

解析が終わった録画は消す(--keep を付けると残す)。
"""
import argparse
import json
import sys
import webbrowser
from pathlib import Path

from . import analyze, serve

VIDEOS = (".mp4", ".mkv", ".mov")


def main():
    conf = json.loads(analyze.CONFIG.read_text(encoding="utf-8"))["server"]
    ap = argparse.ArgumentParser(description="AoE DE の試合を振り返る")
    ap.add_argument("videos", nargs="*")
    ap.add_argument("--port", type=int, default=conf["port"])
    ap.add_argument("--no-open", action="store_true", help="ブラウザを開かない")
    ap.add_argument("--no-analyze", action="store_true", help="解析せずに画面だけ開く")
    ap.add_argument("--keep", action="store_true", help="解析が終わっても録画を消さない")
    a = ap.parse_args()
    videos = [Path(v) for v in a.videos] or sorted(p for p in serve.ROOT.iterdir() if p.suffix.lower() in VIDEOS)
    for v in videos if not a.no_analyze else []:
        if not analyze.up_to_date(serve.MATCHES / analyze.match_id(v)):
            analyze.main([str(v)] + ["--keep"] * a.keep)
    server = serve.make_server(a.port, conf["tries"])
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"閲覧画面: {url}  (終わるときは Ctrl+C)", flush=True)
    if not a.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
