"""動画を1回だけ読み、HUD の読みを保存する。以降の計算は保存した読みだけで行う。"""
import gzip
import pickle
import tempfile
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from . import hud, icons, media, minimap


def cuts_of(total, n, unit):
    """total コマを、unit の倍数で区切った n 以下の区間に分ける。区切りの一覧を返す。"""
    return sorted({total * i // n // unit * unit for i in range(n)} | {0, total})


def _segment(args):
    """動画の1区間を読む。生産欄だけは見本帳が要るので、画像のまま一時ファイルに置く。

    ミニマップは、読みながら動画としても書き出す。
    """
    path, conf, index, first, count, size, folder = args
    fps, mc = conf["sample_fps"], conf["minimap"]
    every = int(fps / mc["fps"])
    region = conf["regions"]["minimap"]
    inside = minimap.diamond((region[3], region[2]), mc["corners"])
    out = {"numbers": {k: [] for k in conf["numbers"]}, "clock": [], "scores": [], "labels": []}
    queue = open(Path(folder) / f"queue{index}.raw", "wb")
    buf = []
    done = 0

    def flush():
        nonlocal done
        if not buf:
            return
        a = {k: np.stack([f[k] for f in buf]) for k in buf[0]}
        for k, v in hud.read_numbers(a["top"], conf["numbers"]).items():
            out["numbers"][k] += v
        out["clock"] += hud.read_clock(a["clock"], conf["clock"])
        out["scores"] += hud.read_scores(a["score"], conf["score"], conf["player_colors"])
        queue.write(a["queue"].tobytes())
        pick = [i for i in range(len(buf)) if (first + done + i) % every == 0]
        if pick:
            out["labels"].append(np.packbits(_planes(minimap.classify(a["minimap"][pick], mc, inside)), axis=-1))
        done += len(buf)
        buf.clear()

    record = (region, mc["video"], Path(folder) / f"map{index}.mp4")
    for f in media.stream(path, conf, first / fps, count, fps, conf["regions"], size, record):
        buf.append(f)
        if len(buf) >= conf["batch_frames"]:
            flush()
    flush()
    queue.close()
    out["count"] = done
    out["labels"] = np.concatenate(out["labels"]) if out["labels"] else None
    return out


def _planes(labels):
    """プレイヤー番号の画像を、ビットの面に分けて小さく保存できる形にする。(N, 4, H, W)"""
    return np.stack([(labels >> b) & 1 for b in range(4)], 1).astype(bool)


def unpack_labels(packed, width):
    bits = np.unpackbits(packed, axis=-1, count=width)
    return sum((bits[:, b] << b) for b in range(4)).astype(np.uint8)


def _queue_part(folder, index, conf):
    w, h = conf["regions"]["queue"][2:]
    return np.memmap(Path(folder) / f"queue{index}.raw", np.uint8, "r").reshape(-1, h, w, 3)


def _discover(args):
    folder, index, conf = args
    q = _queue_part(folder, index, conf)
    c = conf["queue"]
    found = []
    for a in range(0, len(q), 200):
        part = np.asarray(q[a:a + 202])
        _, _, where = hud.discover_icons(part, c)
        if where:
            tiles = hud.tiles_of(part, c)
            found.append(np.stack([tiles[i, j] for i, j in where]))
    return np.concatenate(found) if found else None


def _read_queue(args):
    folder, index, conf, art = args
    q = _queue_part(folder, index, conf)
    c = conf["queue"]
    frames, unknown = [], []
    for a in range(0, len(q), 200):
        part = np.asarray(q[a:a + 200])
        r = hud.read_queue(part, c, art)
        t, _ = hud.unknown_tiles(part, r, c)
        if t is not None:
            unknown.append(t)
        frames += r
    return frames, (np.concatenate(unknown) if unknown else None)


def run(path, conf, library, out, log=print):
    info = media.probe(path)
    fps = conf["sample_fps"]
    total = int(info["duration"] * fps)
    cuts = cuts_of(total, conf["segments"], int(fps / conf["minimap"]["fps"]))      # 地図を読む間隔の倍数で区切る
    n = len(cuts) - 1
    size = (info["width"], info["height"])
    with tempfile.TemporaryDirectory(prefix="aoe_review_") as folder, Pool(n) as pool:
        log(f"  動画を読んでいます({info['duration'] / 60:.0f}分ぶん、{n}区間を並列)…")
        sound = Path(folder) / "sound.m4a"
        recorder = media.start_sound(path, sound, conf["minimap"]["video"]["audio_kbps"])
        parts = pool.map(_segment, [(str(path), conf, i, cuts[i], cuts[i + 1] - cuts[i], size, folder) for i in range(n)], chunksize=1)
        # 途中の区間でコマが足りないと時刻がずれるので、足りなければ止める
        for i, p in enumerate(parts[:-1]):
            if p["count"] != cuts[i + 1] - cuts[i]:
                raise RuntimeError(f"動画の区間 {i} を最後まで読めませんでした({p['count']}/{cuts[i + 1] - cuts[i]} コマ)")
        if recorder and recorder.wait():
            raise RuntimeError("録画の音声を書き出せませんでした")
        media.join([Path(folder) / f"map{i}.mp4" for i in range(n)], Path(out) / "map.mp4", sound if recorder else None)
        log("  生産欄のアイコンを調べています…")
        found = [t for t in pool.map(_discover, [(folder, i, conf) for i in range(n)]) if t is not None]
        added = icons.learn(library, np.concatenate(found), conf["queue"]) if found else []
        jobs = lambda: [(folder, i, conf, library.art()) for i in range(n)]
        queue = pool.map(_read_queue, jobs())
        unknown = [u for _, u in queue if u is not None]
        if unknown:                 # 見本に無い枠が残ったら、足してもう一度読む
            more = icons.learn(library, np.concatenate(unknown), conf["queue"])
            if more:
                added += more
                queue = pool.map(_read_queue, jobs())
    return {
        "info": info, "fps": fps, "file": Path(path).name,
        "numbers": {k: sum((p["numbers"][k] for p in parts), []) for k in conf["numbers"]},
        "clock": sum((p["clock"] for p in parts), []),
        "scores": sum((p["scores"] for p in parts), []),
        "queue": sum((q for q, _ in queue), []),
        "labels": np.concatenate([p["labels"] for p in parts if p["labels"] is not None]),
        "new_icons": added,
    }


def relabel(raw, video, conf, pids):
    """pids のプレイヤーの地図の点だけを、残してあるミニマップの動画から読み直す。色の決まりを直したときに、録画が無くても使える。"""
    mc = conf["minimap"]
    w, h = conf["regions"]["minimap"][2:]
    inside = minimap.diamond((h, w), mc["corners"])
    small = {**conf, "frame": {"width": w, "height": h}}
    every = int(raw["fps"] / mc["fps"])
    out, buf = [], []

    def flush():
        new = minimap.classify(np.stack(buf), mc, inside)
        a = sum(map(len, out))
        old = unpack_labels(raw["labels"][a:a + len(new)], w)
        if len(old) != len(new):
            raise RuntimeError("ミニマップの動画の長さが合いません")
        old[np.isin(old, pids)] = 0
        out.append(np.packbits(_planes(np.where((old == 0) & np.isin(new, pids), new, old)), axis=-1))
        buf.clear()

    for i, f in enumerate(media.stream(video, small, 0, len(raw["clock"]), raw["fps"], {"map": [0, 0, w, h]}, (w, h))):
        if i % every == 0:
            buf.append(f["map"])
            if len(buf) == conf["batch_frames"]:
                flush()
    if buf:
        flush()
    labels = np.concatenate(out)
    if len(labels) != len(raw["labels"]):
        raise RuntimeError("ミニマップの動画の長さが合いません")
    return labels


def save(raw, path):
    """点の配列はほとんどが 0 なので、よく縮む。"""
    with gzip.open(path, "wb", compresslevel=3) as f:
        pickle.dump(raw, f, protocol=4)


def load(path):
    with gzip.open(path, "rb") as f:
        return pickle.load(f)
