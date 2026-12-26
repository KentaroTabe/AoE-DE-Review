"""まだ解析していない録画を解析してから、閲覧画面を開く。

    python3 -m aoe_review            このフォルダの録画をすべて対象にする
    python3 -m aoe_review 録画.mp4   場所を指定して解析する

解析が終わった録画は消す(--keep を付けると残す)。読めない所があって残した録画は、次に開いたときに解析し直す。
"""
import argparse
import json
import sys
import webbrowser
from pathlib import Path

from . import analyze, discard, serve

VIDEOS = (".mp4", ".mkv", ".mov")


def pending(videos, matches, retries, asked=False):
    """解析する録画。まだの物と、うまくいかずに残してあって解析し直す物。asked: 場所を指定された録画なら、回数によらず解析し直す。"""
    out = []
    for v in videos:
        folder = matches / analyze.match_id(v)
        note = discard.held(folder)
        if not analyze.up_to_date(folder) or (note and asked) or discard.should_retry(note, retries):
            out.append(v)
    return out


def held_videos(matches):
    """別の場所から解析して残してある録画。書き換わって別の試合になった物は除く。"""
    out = []
    for f in sorted(matches.glob("*/held.json")):
        note = discard.held(f.parent)
        v = Path(note["video"]) if note else None
        if v and v.is_file() and analyze.match_id(v) == f.parent.name:
            out.append(v)
    return out


def main():
    settings = json.loads(analyze.CONFIG.read_text(encoding="utf-8"))
    conf = settings["server"]
    ap = argparse.ArgumentParser(description="AoE DE の試合を振り返る")
    ap.add_argument("videos", nargs="*")
    ap.add_argument("--port", type=int, default=conf["port"])
    ap.add_argument("--no-open", action="store_true", help="ブラウザを開かない")
    ap.add_argument("--no-analyze", action="store_true", help="解析せずに画面だけ開く")
    ap.add_argument("--keep", action="store_true", help="解析が終わっても録画を消さない")
    a = ap.parse_args()
    videos = [Path(v).resolve() for v in a.videos]
    if not videos:
        videos = sorted({*(p.resolve() for p in serve.ROOT.iterdir() if p.suffix.lower() in VIDEOS), *held_videos(serve.MATCHES)})
    for v in pending(videos, serve.MATCHES, settings["recording"]["retries"], bool(a.videos)) if not a.no_analyze else []:
        try:
            analyze.main([str(v)] + ["--keep"] * a.keep)
        except Exception as e:                  # 1本の失敗で、ほかの試合まで見られなくならないように
            print(f"  解析に失敗しました。録画は残してあります: {v.name}({type(e).__name__}: {e})", flush=True)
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
