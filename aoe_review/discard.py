"""解析が終わった録画を消す。録画が無くても困らないと確かめられたときだけ消す。

消せなかった録画は、理由を held.json に残す。次に開いたときに解析し直し、うまくいけば消す。
"""
import hashlib
import json
from pathlib import Path

from . import extract, media


def stamp(video):
    """録画が書き換わったかを見るための印。"""
    s = Path(video).stat()
    return s.st_size, s.st_mtime_ns


def unread(quality, limit):
    """読めなかったコマの割合が limit を超えた項目。"""
    n = quality["samples"]
    return [k for k, v in quality["missing"].items() if not n or v / n > limit]


def problems(video, before, out, conf):
    """録画を消してはいけない理由の一覧。空なら消してよい。保存したファイルを読み直して調べる。"""
    out, bad = Path(out), []
    if stamp(video) != before:
        bad.append("解析の間に録画が書き換わった(録画の途中かもしれない)")
    data = json.loads((out / "data.json").read_text(encoding="utf-8"))
    raw = extract.load(out / "readings.pkl.gz")
    if not raw["clock"] or len(raw["clock"]) != len(raw["scores"]) or "stills" not in raw:
        bad.append("保存した読み取り結果がそろっていない")
    if abs(media.probe(out / "map.mp4")["duration"] - media.probe(video)["duration"]) > conf["duration_slack_seconds"]:
        bad.append("ミニマップの動画の長さが録画と違う")
    if media.has_audio(video) and not media.has_audio(out / "map.mp4"):
        bad.append("音声が残っていない")
    lost = [s["file"] for s in data["setup"] + data["post"] if not (out / s["file"]).is_file()]
    if lost:
        bad.append("残すはずの画面が無い: " + "、".join(lost))
    q = data["quality"]
    found, told = q["players"]
    if told and told != found:
        bad.append(f"プレイヤーが {told} 人のはずなのに {found} 人しか見つからない")
    if q["unnamed"]:
        bad.append(f"名前と文明を読めないプレイヤーが {len(q['unnamed'])} 人いる")
    if [p for p, v in q["score_seen"].items() if v < conf["min_score_share"]]:
        bad.append("スコア欄を読めないプレイヤーがいる")
    weak = unread(data["quality"], conf["max_unread"])
    if weak:
        bad.append("読めなかった数字が多い: " + "、".join(weak))
    return bad


def tool_mark(folder=Path(__file__).parent):
    """解析のプログラムと設定の印。変わっていれば、前に失敗した録画も読める見込みがある。"""
    h = hashlib.sha1()
    for p in sorted(p for p in Path(folder).iterdir() if p.is_file() and not p.name.startswith(".")):
        h.update(p.name.encode() + p.read_bytes())
    return h.hexdigest()[:10]


def held(out):
    """消さずに残した録画の記録。無ければ None。"""
    f = Path(out) / "held.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def release(out):
    (Path(out) / "held.json").unlink(missing_ok=True)


def hold(out, video, before, reasons, again=False):
    """残した理由と、同じプログラムで解析し直した回数を記録する。again: 同じ回の中での確かめ直し。"""
    old, mark = held(out), tool_mark()
    tries = old["tries"] + (not again) if old and old["tool"] == mark else 0
    note = {"video": str(Path(video).resolve()), "stamp": list(before), "reasons": reasons, "tool": mark, "tries": tries}
    (Path(out) / "held.json").write_text(json.dumps(note, ensure_ascii=False, indent=1), encoding="utf-8")
    return note


def should_retry(note, retries):
    """解析し直す意味があるか。同じプログラムでは retries 回まで、プログラムか設定が変わればまた試す。"""
    return bool(note) and (note["tool"] != tool_mark() or note["tries"] < retries)


def discard(video, before, out, conf, say=print, again=False):
    """確かめてから録画を消す。消したら True。消せないときは理由を残す。"""
    try:
        bad = problems(video, before, out, conf)
    except Exception as e:                      # 確かめられないなら消さない
        bad = [f"保存した結果を確かめられない({type(e).__name__}: {e})"]
    if bad:
        note = hold(out, video, before, bad, again)
        say("  録画は消さずに残しました。理由: " + " / ".join(bad))
        say("  次に開いたときに解析し直し、うまくいけば消します。" if should_retry(note, conf["retries"]) else
            "  解析し直しても同じでした。ツールか設定を直すと、次に開いたときにまた解析し直します。")
        return False
    size = Path(video).stat().st_size
    Path(video).unlink()
    release(out)
    say(f"  録画を消しました({size / 1e9:.1f}GB): {Path(video).name}")
    return True
