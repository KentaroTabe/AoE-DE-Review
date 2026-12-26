"""名前の付いたアイコンの絵を、生産欄での見え方に直して、名前を引くための絵として見本帳に足す。

    python3 -m aoe_review.import_icons フォルダ

フォルダの中は tech/名前.png(42x42 の研究アイコン)、unit/名前.png(80x80 のユニットの絵)、building/名前.png(80x80 の建物の絵)。
同じ名前の見本がすでにあれば、似ていないときだけ足す。録画で初めて見つけたアイコンに、似た絵の名前が付く。
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from . import analyze, icons


def as_tile(image, place, box):
    """絵を place = [大きさ, 左, 上] で枠に置いたときの、照合に使う範囲の画像。"""
    size, x, y = place
    w, h = box[2:]
    canvas = Image.new("RGB", (w, h))
    canvas.paste(image.convert("RGB").resize((size, size), Image.LANCZOS), (-x, -y))
    return np.asarray(canvas, np.float32)


def kind_of(folder, name, conf):
    if folder == "building":
        return "building"
    if folder == "unit":
        return "villager" if name in conf["villagers"] else "unit"
    return "age" if name in conf["ages"] else "tech"


def add_all(library, folder, conf):
    """足した見本の名前の一覧を返す。"""
    c = conf["catalog"]
    units = {p.stem for p in Path(folder, "unit").glob("*.png")}
    jobs = [(p, "unit", c["unit"]) for p in sorted(Path(folder, "unit").glob("*.png"))]
    jobs += [(p, "tech", c["tech"]) for p in sorted(Path(folder, "tech").glob("*.png"))]
    jobs += [(p, "building", c["building"]) for p in sorted(Path(folder, "building").glob("*.png"))]
    # 上位のユニットへの改良は、ユニットと同じ絵が研究の大きさで出ることがある
    techs = {p.stem for p in Path(folder, "tech").glob("*.png")}
    jobs += [(p, "tech", c["elite"]) for p in sorted(Path(folder, "unit").glob("*.png")) if p.stem in techs]
    added = []
    info = {i["key"]: i for i in library.items}
    known = [(info[k], a) for k, a in library.art() + library.art(catalog=True)]
    for p, group, place in jobs:
        kind = kind_of(group, p.stem, c)
        name = p.stem + c["upgrade_suffix"] if group == "tech" and p.stem in units else p.stem
        art = as_tile(Image.open(p), place, conf["box"])
        same = [(i["key"], a) for i, a in known if (i["kind"], i["name"]) == (kind, name)]
        if icons.similarity(art, same, conf)[0] >= conf["same_icon"]:
            continue
        library.add(art, kind, name, True, catalog=True)
        added.append(name)
    return added


def main():
    conf = json.loads(analyze.CONFIG.read_text(encoding="utf-8"))["queue"]
    library = icons.Library()
    added = add_all(library, sys.argv[1], conf)
    library.save()
    print(f"{len(added)}種を足しました(合計 {len(library.items)})")


if __name__ == "__main__":
    main()
