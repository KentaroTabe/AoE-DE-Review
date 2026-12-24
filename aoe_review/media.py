"""ffmpeg を使った動画の読み出しと、OS 標準の文字認識の呼び出し。"""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,codec_name:format=duration:format_tags=creation_time,title", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True)
    d = json.loads(r.stdout)
    s = d["streams"][0]
    return {"width": s["width"], "height": s["height"], "codec": s["codec_name"],
            "duration": float(d["format"]["duration"]), "tags": d["format"].get("tags", {})}


def pack(regions):
    """切り出す領域を1枚に縦積みする配置。({名前: (y, 高さ, 幅)}, 幅, 高さ)"""
    y, place = 0, {}
    for n, (_, _, w, h) in regions.items():
        place[n] = (y, h, w)
        y += h + h % 2
    return place, max(r[2] for r in regions.values()), y


def stream(path, conf, start, count, fps, regions, source_size=None, record=None):
    """start 秒から count コマ、regions だけを切り出した {名前: 画像} を順に返す。

    record=(領域, 動画の設定, 保存先) を渡すと、同じ区間のその領域を動画としても書き出す(読み出しは1回で済む)。
    """
    place, w, h = pack(regions)
    w += w % 2
    fw, fh = conf["frame"]["width"], conf["frame"]["height"]
    names = list(regions)
    fit = f"scale={fw}:{fh}:flags=bicubic," if source_size != (fw, fh) else ""
    f = "[0:v]"
    if record:
        (x, y, rw, rh), v, to = record
        f += f"split=2[main][rec];[rec]fps={v['fps']}:start_time=0,{fit}crop={rw}:{rh}:{x}:{y}[r];[main]"
    f += f"fps={fps}:start_time=0,{fit}"
    f += f"split={len(names)}"
    f += "".join(f"[s{i}]" for i in range(len(names))) + ";"
    for i, n in enumerate(names):
        x, y, rw, rh = regions[n]
        f += f"[s{i}]crop={rw}:{rh}:{x}:{y},format=rgb24,pad={w}:{place[n][1] + place[n][1] % 2}[c{i}];"
    f += "".join(f"[c{i}]" for i in range(len(names)))
    f += f"vstack=inputs={len(names)}[o]" if len(names) > 1 else "null[o]"
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-hwaccel", "auto", "-ss", str(start), "-i", str(path), "-an",
           "-filter_complex", f, "-map", "[o]", "-frames:v", str(count), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    if record:
        cmd += ["-map", "[r]", "-frames:v", str(int(count / fps * v["fps"])), "-c:v", "libx264", "-preset", v["preset"], "-crf", str(v["crf"]),
                "-g", str(int(v["fps"] * v["key_seconds"])), "-bf", "0", "-pix_fmt", "yuv420p", "-y", str(to)]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    size = w * h * 3
    try:
        for _ in range(count):
            b = p.stdout.read(size)
            if len(b) < size:
                break
            a = np.frombuffer(b, np.uint8).reshape(h, w, 3)
            yield {n: a[y:y + rh, :rw] for n, (y, rh, rw) in place.items()}
        if record and p.wait():
            raise RuntimeError("ミニマップの動画を書き出せませんでした")
    finally:
        p.stdout.close()
        p.terminate()
        p.wait()


def start_sound(path, to, kbps):
    """録画の音声だけを軽いステレオで書き出し始める。時間がかかるので、映像を読む間に裏で進める。音声が無ければ None。"""
    if not has_audio(path):
        return None
    return subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(path), "-map", "0:a:0", "-c:a", "aac",
                             "-b:a", f"{kbps}k", "-ac", "2", str(to)])


def join(parts, to, sound=None):
    """同じ設定で書き出した動画を、画質を落とさずに1本につなぎ、音声のファイルがあれば付ける。"""
    listing = Path(parts[0]).with_suffix(".txt")
    listing.write_text("".join(f"file '{Path(p).resolve()}'\n" for p in parts), encoding="utf-8")
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", str(listing)]
                   + (["-i", str(sound), "-map", "0:v", "-map", "1:a"] if sound else [])
                   + ["-c", "copy", "-movflags", "+faststart", str(to)], check=True)


def has_audio(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, check=True)
    return bool(r.stdout.strip())


def ocr_tool(cache):
    """文字認識の補助プログラムを用意する。使えない環境では None。"""
    exe = Path(cache) / "ocr"
    src = HERE / "ocr.swift"
    if exe.exists() and exe.stat().st_mtime >= src.stat().st_mtime:
        return exe
    if not shutil.which("swiftc"):
        return None
    exe.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["swiftc", "-O", str(src), "-o", str(exe)], capture_output=True)
    return exe if r.returncode == 0 else None


def parse_ocr(text, images):
    """補助プログラムの出力を {画像: [(x, y, 確からしさ, 文字列)]} に直す。読み終えた画像だけを含む。"""
    found, done = {str(p): [] for p in images}, set()
    for line in text.splitlines():
        c = line.split("\t")
        if len(c) == 5 and c[0] in found:
            found[c[0]].append((int(c[1]), int(c[2]), float(c[3]), c[4]))
        elif len(c) == 2 and c[1] == "done":
            done.add(c[0])
    return {k: v for k, v in found.items() if k in done}


def ocr(exe, images, cache, timeout):
    """画像の文字を読む。({画像のパス: [(x, y, 確からしさ, 文字列)]}, 読めなかった枚数)

    macOS が写真の解析などで文字認識を使っていると長く待たされるので、timeout 秒で打ち切る。
    読めた結果は画像の中身ごとに cache（JSON）へ残し、次からはそれを使う。
    """
    cache = Path(cache)
    known = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    key = {str(p): hashlib.sha1(Path(p).read_bytes()).hexdigest() for p in images}
    rest = [p for p in key if key[p] not in known]
    if exe is not None and rest:
        try:
            text = subprocess.run([str(exe)] + rest, capture_output=True, timeout=timeout).stdout
        except subprocess.TimeoutExpired as e:
            text = e.stdout or b""
        got = parse_ocr(text.decode("utf-8", "replace"), rest)
        known.update({key[p]: v for p, v in got.items()})
        cache.write_text(json.dumps(known, ensure_ascii=False), encoding="utf-8")
    return {p: [tuple(w) for w in known.get(k, [])] for p, k in key.items()}, sum(k not in known for k in key.values())
