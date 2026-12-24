"""生産アイコンの見本帳。見本は全試合で共有し、初めて見るアイコンは仮の名前で足す。"""
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

from . import hud

DEFAULT = Path(__file__).parent / "icons"
KINDS = ("villager", "unit", "tech", "age")


class Library:
    def __init__(self, folder=DEFAULT):
        self.folder = Path(folder)
        self.path = self.folder / "library.json"
        self.items = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else []

    def art(self):
        return [(i["key"], np.asarray(Image.open(self.folder / i["file"]).convert("RGB"), np.float32)) for i in self.items]

    def kind(self, key):
        return next((i["kind"] for i in self.items if i["key"] == key), "tech")

    def canonical(self):
        """同じ名前の見本は同じアイコンとして扱う（待機中の黄色い姿だけが別の見本になったときなど）。"""
        first = {}
        return {i["key"]: first.setdefault((i["kind"], i["name"]), i["key"]) for i in self.items}

    def add(self, art, kind, name=None, verified=False):
        a = np.clip(art, 0, 255).astype(np.uint8)
        key = "i" + hashlib.sha1(a.tobytes()).hexdigest()[:8]
        if any(i["key"] == key for i in self.items):
            return key
        self.folder.mkdir(parents=True, exist_ok=True)
        Image.fromarray(a).save(self.folder / f"{key}.png")
        number = 1 + sum(i["name"].startswith("未登録") for i in self.items)
        self.items.append({"key": key, "file": f"{key}.png", "kind": kind,
                           "name": name or f"未登録{number}", "verified": verified})
        return key

    def rename(self, key, name=None, kind=None):
        for i in self.items:
            if i["key"] == key:
                if name:
                    i["name"], i["verified"] = name, True
                if kind in KINDS:
                    i["kind"] = kind
                return i
        return None

    def save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")


def _similarity(art, items, conf):
    if not items:
        return -1.0, None
    lum = np.stack([a for _, a in items] + [art]).astype(np.float32) @ np.array([0.3, 0.59, 0.11], np.float32)
    v = hud.icon_vectors(lum, conf)
    s = v[:-1] @ v[-1]
    k = int(s.argmax())
    return float(s[k]), items[k][0]


def learn(library, tiles, conf):
    """枠の画像の束から、見本帳に無いアイコンを足す。足した鍵の一覧を返す。"""
    if len(tiles) < conf["discover"]["min_samples"]:
        return []
    f, edge, yellow = hud.tile_features(tiles, conf)
    added = []
    for _, _, idx in hud.cluster_icons(f, conf):
        art = hud.base_art(tiles[idx], edge[idx], yellow[idx])
        score, _ = _similarity(art, library.art(), conf)
        # 待機中(黄)の姿しか無いものは絵が荒れるので、緩めの基準で既存の見本と同じとみなす
        limit = conf["same_icon_waiting"] if yellow[idx].mean() > 0.8 else conf["same_icon"]
        if score >= limit:
            continue
        added.append(library.add(art, "unit" if has_count(tiles[idx], conf) else "tech"))
    return added


def has_count(tiles, conf):
    """中央に個数が出る枠はユニット、出ない枠は研究。"""
    x, y, _, _ = conf["box"]
    x0 = conf["count_x"][0] - x
    y0 = conf["count_y"] - y
    strip = tiles[:, y0:y0 + hud.HEIGHT, x0:x0 + conf["count_x"][1] - conf["count_x"][0]].min(3)
    scores, names = hud.match(strip, hud.TEMPLATES["worker"])
    return float(np.mean([bool(hud.centered_count(s, names, conf)) for s in scores])) > 0.5
