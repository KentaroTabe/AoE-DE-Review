"""試合後の統計画面を集め、表と人口グラフを読む。"""
import re

import numpy as np
from PIL import Image

from . import hud, media, popgraph

PLATE = (118, 290)          # 名札の左右（1920x1080）
ROW0, PITCH = 262, 63       # 名札の1行目の中央と行の間隔


def screens(path, conf, start, duration, size):
    """静止している画面だけを、重複を除いて返す。[(秒, 画像)]"""
    c = conf["postgame"]
    w, h = conf["frame"]["width"], conf["frame"]["height"]
    count = int((duration - start) * c["fps"])
    if count <= 0:
        return []
    kept, prev, run = [], None, 0
    for i, f in enumerate(media.stream(path, conf, start, count, c["fps"], {"all": [0, 0, w, h]}, size)):
        img = f["all"].copy()
        small = img[4::20, 4::20].astype(np.int16)
        still = prev is not None and np.abs(small - prev).mean() < c["stable_diff"]
        run = run + 1 if still else 0
        prev = small
        if run == c["min_seconds"] * c["fps"] - 1:
            if all(np.abs(small - s).mean() > c["same_diff"] for _, _, s in kept):
                kept.append((start + i / c["fps"], img, small))
    return [(t, img) for t, img, _ in kept]


def plot_area(img, conf):
    """グラフの枠の中だけ。"""
    x, y, w, h = conf["postgame"]["plot"]
    return img[y:y + h, x:x + w]


def read_graph(plot, conf, palette):
    """plot_area の画像が人口グラフなら (並び順の番号, 割合) を返す。違えば None。"""
    names = list(palette)
    labels = popgraph.label_colors(plot, palette, conf["postgame"]["color_distance"])
    if (labels >= 0).mean() < conf["postgame"]["plot_colored"]:
        return None
    order = popgraph.stack_order(labels)
    if len(order) < 2:
        return None
    share = popgraph.smooth_median(popgraph.shares(labels, order), conf["postgame"]["median"])
    return [names[i] for i in order], share


def text_color(patch, palette, distance, pixels):
    """文字の色のプレイヤー番号。字の縁や枠の飾りは色がくすむので、いちばん鮮やかな所だけで決める。"""
    px = patch.reshape(-1, 3).astype(np.float32)
    vivid = np.argsort(px.max(1) - px.min(1))[-pixels:]
    color = np.median(px[vivid], 0)
    d, pid = min((float(np.linalg.norm(color - np.array(c))), p) for p, c in palette.items())
    return pid if d < distance else None


def timeline_names(img, words, palette, scale, distance, pixels):
    """タイムラインの左に並ぶ、色付きの名前と文明。{番号: (名前, 文明)}  words は img を scale 倍にして読んだ文字。"""
    lines = {}
    for x, y, _, text in sorted(words, key=lambda w: w[1]):
        cy = int(y / scale)
        pid = text_color(img[max(0, cy - 10):cy + 10], palette, distance, pixels)
        if pid is not None:
            lines.setdefault(pid, []).append(text.strip())
    return {p: (v[0], v[1]) for p, v in lines.items() if len(v) == 2}


def read_table(img, words, conf, palette):
    """統計の表を読む。(題, 列名, {プレイヤー番号: [値]})。表でなければ None。"""
    title = next((t for x, y, _, t in words if y < 110 and "統計" in t), None)
    header = sorted((x, t) for x, y, _, t in words if 190 <= y <= 222 and x > 340)
    if title is None or not header:
        return None
    rows = {}
    for r in range(8):
        y = ROW0 + PITCH * r
        pid = hud.classify_color(img[y - 14:y + 14, PLATE[0]:PLATE[1]], palette, 70)
        if pid is None:
            continue
        cells = [None] * len(header)
        for x, cy, conf_, t in words:
            if abs(cy - y) < 24 and x > 340:
                k = min(range(len(header)), key=lambda i: abs(header[i][0] - x))
                if abs(header[k][0] - x) < 110:
                    cells[k] = t.strip()
        rows[pid] = cells
    if not rows:
        return None
    return title, [t for _, t in header], rows


def to_number(text):
    m = re.fullmatch(r"[-ー−]?\d[\d,]*", text or "")
    return int(text.replace(",", "").replace("ー", "-").replace("−", "-")) if m else None
