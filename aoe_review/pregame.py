"""試合前の設定画面を見つけ、設定の一覧を読む。"""
import difflib

import numpy as np
from PIL import Image

from . import media


def open_tab(img, conf):
    """設定画面なら、開いているタブの名前を返す。違えば None。

    開いているタブは明るく、ほかは暗い。背景だけの画面も明るいので、両方を確かめる。
    """
    def near(box, rgb):
        x, y, w, h = box
        return np.abs(np.median(img[y:y + h, x:x + w].reshape(-1, 3), axis=0) - rgb).max() <= conf["distance"]

    lit = [name for name, box in conf["tabs"].items() if near(box, conf["open_rgb"])]
    dark = [name for name, box in conf["tabs"].items() if near(box, conf["closed_rgb"])]
    return lit[0] if len(lit) == 1 and len(dark) == len(conf["tabs"]) - 1 else None


def last_of_each_tab(frames, conf):
    """[(秒, 画像)] から、タブごとに最後の1枚を選ぶ。始める直前の設定が、その試合の設定だから。"""
    last = {}
    for t, img in frames:
        tab = open_tab(img, conf)
        if tab:
            last[tab] = (t, img)
    return [(tab, *last[tab]) for tab in conf["tabs"] if tab in last]


def screens(path, conf, end, size):
    """試合が始まる end 秒までの設定画面。[(タブ, 秒, 画像)]"""
    c = conf["setup"]
    w, h = conf["frame"]["width"], conf["frame"]["height"]
    frames = media.stream(path, conf, 0, int(end * c["fps"]), c["fps"], {"all": [0, 0, w, h]}, size)
    return last_of_each_tab(((i / c["fps"], f["all"].copy()) for i, f in enumerate(frames)), c)


def panel(img, conf):
    """設定の欄だけを、文字認識に向く大きさに広げる。"""
    x, y, w, h = conf["panel"]
    return Image.fromarray(img[y:y + h, x:x + w]).resize((w * conf["scale"], h * conf["scale"]), Image.BICUBIC)


def fields(words, conf):
    """認識した文字を [(項目, 値)] に組む。項目名の小さな誤読は、知っている項目名に寄せる。値は直さない。"""
    s = conf["scale"]
    left = sorted((y / s, t) for x, y, _, t in words if x / s < conf["value_x"])
    right = [(y / s, x, t) for x, y, _, t in words if x / s >= conf["value_x"]]
    known = {k.replace(" ", ""): k for k in conf["labels"]}
    out = []
    for y, label in left:
        near = difflib.get_close_matches(label.replace(" ", ""), known, 1, conf["label_match"])
        value = " ".join(t for _, _, t in sorted((v for v in right if abs(v[0] - y) <= conf["row_reach"]), key=lambda v: v[1]))
        out.append((known[near[0]] if near else label, value or None))
    return out
