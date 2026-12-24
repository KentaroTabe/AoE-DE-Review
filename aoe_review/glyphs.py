"""HUD の数字を字形の見本と照合して読む（純粋な計算だけ）。"""
import numpy as np

from . import samples


def load_templates():
    """項目群の名前 → [(文字, 字形)]。"""
    data = samples.load("glyphs.json")
    return {
        name: [(g["char"], np.array(g["rows"], np.float32)) for g in glyphs]
        for name, glyphs in data["groups"].items()
    }


TEMPLATES = load_templates()
HEIGHT = 11


def match(strip, templates):
    """strip: (N, 11, W) の明るさ。各位置・各文字の正規化相関 (N, W, C) と文字の一覧を返す。

    位置は字形の中心の列。同じ文字に複数の見本があれば、高いほうを採る。
    """
    strip = np.asarray(strip, np.float32)
    n, h, w = strip.shape
    names = sorted({c for c, _ in templates})
    out = np.full((n, w, len(names)), -1.0, np.float32)
    pad = 6
    padded = np.pad(strip, ((0, 0), (0, 0), (pad, pad)), mode="edge")
    windows = {}
    for c, t in templates:
        tw = t.shape[1]
        if tw not in windows:
            win = np.lib.stride_tricks.sliding_window_view(padded, tw, axis=2)
            start = pad - tw // 2
            win = win.transpose(0, 2, 1, 3)[:, start:start + w].reshape(n, w, h * tw)
            win = win - win.mean(2, keepdims=True)
            # ノイズだけの平坦な場所で相関が跳ねないよう、分母に下限を置く
            windows[tw] = win / (np.linalg.norm(win, axis=2, keepdims=True) + 60.0)
        tz = (t - t.mean()).ravel()
        k = names.index(c)
        out[:, :, k] = np.maximum(out[:, :, k], windows[tw] @ (tz / np.linalg.norm(tz)))
    return out, names


def read_text(scores, names, threshold, gap=(5, 11), suppress=4):
    """1コマ分の相関 (W, C) を左から読む。(文字列, 最低の相関, 左端, 右端) を返す。

    字の間隔が gap を外れたら別のかたまりとし、一番長いものを採る。字の送りは8画素だが、
    中心の取り方が左右に数画素ぶれる(「8」は山が2つある)ので、その分の幅を見込む。
    """
    best = scores.max(1).copy()
    kind = scores.argmax(1)
    picks = []
    while True:
        x = int(best.argmax())
        if best[x] < threshold:
            break
        picks.append((x, names[kind[x]], float(best[x])))
        best[max(0, x - suppress):x + suppress + 1] = -1
    if not picks:
        return "", 0.0, None, None
    picks.sort()
    runs, cur = [], [picks[0]]
    for p in picks[1:]:
        if gap[0] <= p[0] - cur[-1][0] <= gap[1]:
            cur.append(p)
        else:
            runs.append(cur)
            cur = [p]
    runs.append(cur)
    run = max(runs, key=lambda r: (len(r), sum(p[2] for p in r)))
    return "".join(p[1] for p in run), min(p[2] for p in run), run[0][0], run[-1][0]
