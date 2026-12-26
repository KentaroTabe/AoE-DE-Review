"""生産アイコンの見本帳。見本は全試合で共有し、初めて見るアイコンは自動で足す。

録画から切り出した見本と、名前を引くための絵(catalog)がある。枠の読み取りに使うのは録画の見本だけ。
catalog の壁や見張り台の絵は単純で、読み取りに使うと地面の明暗の境目に当たるため。
"""
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

from . import hud

DEFAULT = Path(__file__).parent / "icons"
KINDS = ("villager", "unit", "tech", "age", "building")


class Library:
    def __init__(self, folder=DEFAULT):
        self.folder = Path(folder)
        self.path = self.folder / "library.json"
        self.items = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else []

    def art(self, catalog=False):
        """録画の見本の絵。catalog=True なら名前を引くための絵。"""
        return [(i["key"], np.asarray(Image.open(self.folder / i["file"]).convert("RGB"), np.float32))
                for i in self.items if bool(i.get("catalog")) == catalog]

    def kind(self, key):
        return next((i["kind"] for i in self.items if i["key"] == key), "tech")

    def canonical(self):
        """同じ名前の見本は同じアイコンとして扱う（待機中の黄色い姿だけが別の見本になったときなど）。"""
        first = {}
        for i in sorted(self.items, key=lambda i: bool(i.get("catalog"))):      # 録画の見本を優先
            first.setdefault((i["kind"], i["name"]), i["key"])
        return {i["key"]: first[i["kind"], i["name"]] for i in self.items}

    def add(self, art, kind, name=None, verified=False, catalog=False):
        a = np.clip(art, 0, 255).astype(np.uint8)
        key = "i" + hashlib.sha1(a.tobytes()).hexdigest()[:8]
        if any(i["key"] == key for i in self.items):
            return key
        self.folder.mkdir(parents=True, exist_ok=True)
        Image.fromarray(a).save(self.folder / f"{key}.png")
        number = 1 + sum(i["name"].startswith("未登録") for i in self.items)
        self.items.append({"key": key, "file": f"{key}.png", "kind": kind,
                           "name": name or f"未登録{number}", "verified": verified, **({"catalog": True} if catalog else {})})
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


def similarity(art, items, conf):
    """最も似た見本との似具合と、その鍵。"""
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
        if not in_progress(edge[idx], conf["discover"]["min_progress"]):
            continue
        art = hud.base_art(tiles[idx], edge[idx], yellow[idx])
        score, _ = similarity(art, library.art(), conf)
        # 待機中(黄)の姿しか無いものは絵が荒れるので、緩めの基準で既存の見本と同じとみなす
        limit = conf["same_icon_waiting"] if yellow[idx].mean() > 0.8 else conf["same_icon"]
        if score >= limit:
            continue
        kind, name = "unit" if has_count(tiles[idx], conf) else "tech", None
        score, near = similarity(art, library.art(catalog=True), conf)
        if score >= conf["same_icon"]:
            kind, name = next((i["kind"], i["name"]) for i in library.items if i["key"] == near)
        added.append(library.add(art, kind, name))
    return added


def in_progress(edges, least):
    """進捗の緑が伸びていく枠だけがアイコン。画面が止まっている間の地面は、動かなくても進捗が無い。"""
    return len(np.unique(edges[edges > 0])) >= least


def has_count(tiles, conf):
    """中央に個数が出る枠はユニット、出ない枠は研究。"""
    x, y, _, _ = conf["box"]
    x0 = conf["count_x"][0] - x
    y0 = conf["count_y"] - y
    strip = tiles[:, y0:y0 + hud.HEIGHT, x0:x0 + conf["count_x"][1] - conf["count_x"][0]].min(3)
    scores, names = hud.match(strip, hud.TEMPLATES["worker"])
    return float(np.mean([bool(hud.centered_count(s, names, conf)) for s in scores])) > 0.5
