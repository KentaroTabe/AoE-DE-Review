"""切り出した HUD 画像の配列から値を読む（ファイルにも動画にも触らない）。

どの関数も (N, 高さ, 幅, 3) の uint8 を受け取り、コマごとの読みを返す。読めないコマは None。
"""
import numpy as np

from . import samples
from .glyphs import HEIGHT, TEMPLATES, match, read_text

_AGES = {int(k): np.array(v, np.float32)
         for k, v in samples.load("age_icons.json")["ages"].items()}


def _channel(a, how):
    return a.max(3) if how == "max" else a.min(3)


def read_numbers(top, conf):
    """資源・担当人数・人口。{項目: [文字列 or None]}"""
    out = {}
    for name, c in conf.items():
        strip = _channel(top[:, c["y"]:c["y"] + HEIGHT, c["x"][0]:c["x"][1]], c["channel"])
        scores, names = match(strip, TEMPLATES[c["glyphs"]])
        out[name] = [read_text(s, names, c["threshold"])[0] or None for s in scores]
    return out


def read_clock(clock, conf):
    """ゲーム内の経過時間（秒）。"""
    y = conf["y"]
    x0 = min(conf["slots"]) - 6
    strip = clock[:, y:y + HEIGHT, x0:max(conf["slots"]) + 7].max(3)
    scores, names = match(strip, TEMPLATES["clock"])
    digits, ok = [], np.ones(len(clock), bool)
    for x in conf["slots"]:
        s = scores[:, x - x0 - 1:x - x0 + 2].max(1)
        ok &= s.max(1) >= conf["threshold"]
        digits.append(np.array([int(n) for n in names])[s.argmax(1)])
    h, m, s = (digits[i] * 10 + digits[i + 1] for i in (0, 2, 4))
    ok &= (m < 60) & (s < 60)
    return [int(v) if o else None for v, o in zip(h * 3600 + m * 60 + s, ok)]


def classify_age(patch, threshold):
    p = patch.astype(np.float32).ravel()
    p = p - p.mean()
    p /= np.linalg.norm(p) + 1e-6
    best = max(((float(p @ ((t - t.mean()).ravel() / np.linalg.norm(t - t.mean()))), a)
                for a, t in _AGES.items()))
    return best[1] if best[0] >= threshold else None


def classify_color(row, palette, distance):
    """文字色に最も近いプレイヤー番号。row: (高さ, 幅, 3)"""
    px = row.reshape(-1, 3).astype(np.float32)
    px = px[(px.max(1) > 110)]
    if len(px) < 12:
        return None
    names = list(palette)
    ref = np.array([palette[n] for n in names], np.float32)
    d = np.sqrt(((px[:, None] - ref[None]) ** 2).sum(2))
    near = d.min(1) < distance
    if near.sum() < 10:
        return None
    votes = np.bincount(d[near].argmin(1), minlength=len(names))
    return names[int(votes.argmax())]


def text_color(patch, palette, distance, pixels):
    """文字の色のプレイヤー番号。字の縁や枠の飾りは色がくすむので、いちばん鮮やかな所だけで決める。"""
    px = patch.reshape(-1, 3).astype(np.float32)
    vivid = np.argsort(px.max(1) - px.min(1))[-pixels:]
    color = np.median(px[vivid], 0)
    d, pid = min((float(np.linalg.norm(color - np.array(c))), p) for p, c in palette.items())
    return pid if d < distance else None


def is_struck(text, limit):
    """文字に横線が通っているか。線のある1行だけ、字のすき間まで周りの行より明るい。text: 字の範囲の明るさ (高さ, 幅)"""
    if not text.size:
        return False
    rows = np.percentile(text[4:8].astype(float), 10, axis=1) / max(1.0, np.percentile(text, 95))
    return bool(rows.max() - np.median(rows) > limit)


def read_scores(score, conf, palette):
    """各コマのスコア欄。[{プレイヤー番号: (個人点, チーム平均, 時代, 行の上端 y, 取り消し線)}]"""
    n = len(score)
    out = [dict() for _ in range(n)]
    x0, x1 = conf["x"]
    for r in range(conf["bottom_row"], conf["bottom_row"] - conf["rows"], -1):
        y = conf["row0"] + conf["pitch"] * r
        if y < 0:
            break
        strip = score[:, y:y + HEIGHT, x0:x1].max(3)
        scores, names = match(strip, TEMPLATES["score"])
        for i in range(n):
            text = read_text(scores[i], names, conf["threshold"])[0]
            parts = text.split("/")
            if len(parts) != 2 or not all(parts):
                continue
            pid = text_color(score[i, y:y + HEIGHT, x0:x1], palette, conf["color_distance"], conf["color_pixels"])
            if pid is None or pid in out[i]:
                continue
            ay = y + conf["age_dy"]
            patch = score[i, ay:ay + conf["age_h"], conf["age_x"][0]:conf["age_x"][1]]
            age = classify_age(patch, conf["age_threshold"]) if ay >= 0 and patch.shape[0] == conf["age_h"] else None
            # 脱落したプレイヤーの行には横線が通る
            text_, _, xa, xb = read_text(scores[i], names, conf["threshold"])
            struck = is_struck(strip[i, :, max(xa - 2, 0):xb + 3], conf["struck_line"])
            out[i][pid] = (int(parts[0]), int(parts[1]), age, y, struck)
    return out


def tiles_of(queue, conf):
    """生産欄を枠の位置ごとに切り分ける。(N, 枠, 高さ, 幅, 3)"""
    p = conf["pitch"]
    x, y, w, h = conf["box"]
    k = min(conf["max_slots"], queue.shape[2] // p)
    return np.stack([queue[:, y:y + h, j * p + x:j * p + x + w] for j in range(k)], 1)


def green_edge(tint, threshold):
    """列ごとの緑みから、緑の塗りの右端の列を求める。左が緑・右が元の色、の境目で矛盾の最も少ない所。"""
    green = tint > threshold
    n = len(tint)
    left = np.concatenate([np.zeros((n, 1)), np.cumsum(~green, 1)], 1)
    right = np.concatenate([np.cumsum(green[:, ::-1], 1)[:, ::-1], np.zeros((n, 1))], 1)
    return (left + right).argmin(1)


def edge_on_green_art(tint, art, conf):
    """絵そのものが緑を含むアイコンの、進捗の緑の右端。塗られた列と塗られていない列の、予想される緑みとの食い違いで決める。

    tint: (列) 枠の緑み  art: (高さ, 幅, 3) 塗りの無い絵
    """
    base, slope = conf["green_paint"]
    plain = (art[..., 1] - art[..., 0]).mean(0)
    painted = base + slope * (art @ np.array([0.3, 0.59, 0.11], np.float32)).mean(0)
    off = np.concatenate([[0], np.cumsum(np.abs(tint - painted))])
    on = np.concatenate([np.cumsum(np.abs(tint - plain)[::-1])[::-1], [0]])
    return int((off + on).argmin())


def tile_features(tiles, conf):
    """枠の塗り(進捗の緑・待機の黄)を除いた明るさと、進捗・待機の有無。

    緑は元の明るさを R に、黄は B に残すので、塗られた列だけ読む色を替える。
    tiles: (M, 高さ, 幅, 3) → 明るさ (M, 高さ, 幅), 緑の列数 (M,), 黄 (M,)
    """
    t = tiles.astype(np.float32)
    r, g, b = t[..., 0], t[..., 1], t[..., 2]
    w = t.shape[2]
    lum = 0.3 * r + 0.59 * g + 0.11 * b
    yellow = ((np.minimum(r, g) - b).mean(1) > 60).mean(1) > 0.8
    edge = green_edge((g - r).mean(1), conf["green_tint"])
    painted = np.arange(w)[None] < edge[:, None]
    f = np.where(painted[:, None], r, lum)
    f = np.where(yellow[:, None, None], b, f)
    return f, np.where(yellow, 0, edge), yellow


def icon_vectors(features, conf):
    """アイコン照合用に、中央の数字を除いて正規化したベクトル。"""
    x, y, w, h = conf["digit_box"]
    keep = np.ones(features.shape[1:], bool)
    keep[y:y + h, x:x + w] = False
    v = features[:, keep]
    v = v - v.mean(1, keepdims=True)
    return v / (np.linalg.norm(v, axis=1, keepdims=True) + 10.0)


def discover_icons(queue, conf, start=0):
    """背景が動いても動かない枠を集める。(ベクトルの元になる明るさ, 進捗の列数, コマ, 枠) を返す。"""
    c = conf["discover"]
    step = c["step"]
    tiles = tiles_of(queue, conf)
    n, k = tiles.shape[:2]
    f, edge, yellow = tile_features(tiles.reshape((-1,) + tiles.shape[2:]), conf)
    v = icon_vectors(f, conf).reshape(n, k, -1)
    x0, x1 = c["reference_x"]
    ref = queue[:, 5:45, x0:x1].astype(np.float32).mean(3).reshape(n, -1)
    ref = ref - ref.mean(1, keepdims=True)
    ref /= np.linalg.norm(ref, axis=1, keepdims=True) + 1.0
    moving = (ref[:-step] * ref[step:]).sum(1) < c["moving_match"]
    still = (v[:-step] * v[step:]).sum(2) > c["static_match"]
    hit = np.argwhere(still & moving[:, None])
    keep = [(i, j) for i, j in hit if all(still[i, :j + 1])]       # 枠は左から詰まる
    if not keep:
        return np.zeros((0,) + f.shape[1:], np.float32), [], []
    i, j = np.array(keep).T
    e = edge.reshape(n, k)[i, j]
    return f.reshape((n, k) + f.shape[1:])[i, j], e, list(zip((i + start).tolist(), j.tolist()))


def unknown_tiles(queue, frames, conf):
    """見本に無いアイコンの枠を取り出す。(枠の画像, [(コマ, 枠)])"""
    where = [(i, t["slot"]) for i, f in enumerate(frames) for t in f if t["icon"] is None]
    if not where:
        return None, []
    tiles = tiles_of(queue, conf)
    return np.stack([tiles[i, j] for i, j in where]), where


def base_art(tiles, edges, yellow):
    """同じアイコンの枠の画像から、塗りの無い絵を合成する。(高さ, 幅, 3)

    列ごとに、緑の塗りがまだ届いていないコマだけの中央値を採る。塗られた姿しか無い列は、
    緑の下の明るさが R に残ることを使って灰色で埋める。
    """
    t = tiles.astype(np.float32)
    w = t.shape[2]
    out = np.zeros(t.shape[1:], np.float32)
    for c in range(w):
        clear = (edges + 1 < c) & ~yellow if c else (edges == 0) & ~yellow
        if clear.any():
            out[:, c] = np.median(t[clear, :, c], 0)
        else:
            green = ~yellow
            src = t[green, :, c, 0] if green.any() else t[:, :, c, 2]
            out[:, c] = np.clip((np.median(src, 0) - 13) / 0.9, 0, 255)[:, None]
    return out


def cluster_icons(features, conf):
    """似たアイコンをまとめる。[(枚数, 代表の明るさ)] を枚数の多い順に返す。"""
    c = conf["discover"]
    v = icon_vectors(features, conf)
    left = np.arange(len(v))
    out = []
    while len(left):
        r = v[left]
        seed = r[np.argmax((r[:: max(1, len(r) // 200)] @ r.T > c["merge"]).sum(1)) * max(1, len(r) // 200)]
        for _ in range(3):
            m = r @ seed > c["merge"]
            if not m.any():
                break
            seed = r[m].mean(0)
            seed /= np.linalg.norm(seed)
        m = r @ seed > c["merge"]
        if not m.any():
            break
        if m.sum() >= c["min_samples"]:
            out.append((int(m.sum()), np.median(features[left[m]], 0), left[m]))
        left = left[~m]
    return sorted(out, key=lambda x: -x[0])


def centered_count(scores, names, conf):
    """枠の中央に置かれた個数。中心からずれる字は、絵を数字と見誤ったものとして捨てる。"""
    text, _, a, b = read_text(scores, names, conf["count_threshold"])
    if not text:
        return ""
    center = conf["count_center"]
    if abs((a + b) / 2 - center) <= conf["count_center_slack"]:
        return text
    x0, x1 = int(center - 3), int(center + 4)
    part = scores[x0:x1]
    if part.max() < conf["count_threshold"]:
        return ""
    return names[int(part.max(0).argmax())]


def read_queue(queue, conf, library):
    """生産欄。library: [(名前, 塗りの無い絵 RGB)]。コマごとに枠の一覧を返す。

    state は normal / waiting(黄=人口上限か、同じ施設の順番待ち)。
    """
    n = len(queue)
    out = [[] for _ in range(n)]
    if not library or n == 0:
        return out
    tiles = tiles_of(queue, conf)
    k = tiles.shape[1]
    flat = tiles.reshape((-1,) + tiles.shape[2:])
    f, edge, yellow = tile_features(flat, conf)
    art = np.stack([a for _, a in library]).astype(np.float32)
    lib = icon_vectors(art @ np.array([0.3, 0.59, 0.11], np.float32), conf)
    sim = icon_vectors(f, conf) @ lib.T
    best = sim.argmax(1)
    top = sim.max(1)
    greenish = green_edge((art[..., 1] - art[..., 0]).mean(1), conf["green_tint"]) > 0
    for m in np.nonzero(greenish[best] & ~yellow & (top >= conf["icon_match"]))[0]:
        t = flat[m].astype(np.float32)
        edge[m] = edge_on_green_art((t[..., 1] - t[..., 0]).mean(0), art[best[m]], conf)
    # 枠は左から詰まるので、確かな枠より左はすべて枠とみなす
    strong = (top >= conf["icon_match"]).reshape(n, k)
    count = (strong * np.arange(1, k + 1)).max(1)
    cx0, cx1 = conf["count_x"]
    cy = conf["count_y"]
    w = conf["box"][2]
    for i in np.nonzero(count)[0]:
        c = count[i]
        strip = np.stack([queue[i, cy:cy + HEIGHT, j * conf["pitch"] + cx0:j * conf["pitch"] + cx1] for j in range(c)]).min(3)
        scores, names = match(strip, TEMPLATES["worker"])
        for j in range(c):
            m = i * k + j
            text = centered_count(scores[j], names, conf)
            out[i].append({
                "slot": j,
                "icon": library[best[m]][0] if top[m] >= conf["icon_match"] else None,
                "match": round(float(top[m]), 2),
                "state": "waiting" if yellow[m] else "normal",
                "progress": 0.0 if yellow[m] else round(int(edge[m]) / w, 2),
                "count": int(text) if text else None,
            })
    return out
