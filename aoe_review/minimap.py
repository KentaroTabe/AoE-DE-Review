"""ミニマップの色から、各プレイヤーの点と、敵どうしの接触候補を求める（純粋な計算）。"""
import numpy as np


def diamond(shape, corners):
    """地図のひし形の内側。corners: 上・右・下・左の頂点 [x, y]"""
    h, w = shape
    y, x = np.mgrid[0:h, 0:w]
    inside = np.ones(shape, bool)
    pts = corners + corners[:1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        inside &= (x1 - x0) * (y - y0) - (y1 - y0) * (x - x0) >= 0
    return inside


def classify(frames, conf, inside):
    """(N,H,W,3) → プレイヤー番号の画像 (N,H,W)。0 は誰の点でもない。"""
    f = frames.astype(np.int16)
    out = np.zeros(f.shape[:3], np.uint8)
    best = np.full(f.shape[:3], 10 ** 6, np.int32)
    for pid, c in conf["colors"].items():
        d = np.abs(f - np.array(c["rgb"], np.int16)).sum(-1)
        hit = (d < c["distance"]) & (d < best)
        out[hit] = int(pid)
        best[hit] = d[hit]
    out[:, ~inside] = 0
    return out


def solid(labels, pids, size):
    """size×size の塊に含まれる点だけを残す。川岸や地図の縁の、細い線状の誤認を除く。"""
    out = np.zeros_like(labels)
    for p in pids:
        m = labels == p
        core = m.copy()
        for ax in (1, 2):
            for _ in range(size - 1):
                n = np.zeros_like(core)
                a, b = [slice(None)] * 3, [slice(None)] * 3
                a[ax], b[ax] = slice(None, -1), slice(1, None)
                n[tuple(a)] = core[tuple(a)] & core[tuple(b)]
                core = n
        for ax in (1, 2):
            for _ in range(size - 1):
                n = core.copy()
                a, b = [slice(None)] * 3, [slice(None)] * 3
                a[ax], b[ax] = slice(None, -1), slice(1, None)
                n[tuple(b)] |= core[tuple(a)]
                core = n
        out[core] = p
    return out


def moving(labels, pid, half_window, max_ratio):
    """前後の時間でたまにしか現れない点 = 動いているとみなす点。"""
    m = (labels == pid)
    c = np.concatenate([np.zeros((1,) + m.shape[1:], np.int32), np.cumsum(m, 0, dtype=np.int32)])
    n = len(m)
    lo = np.maximum(np.arange(n) - half_window, 0)
    hi = np.minimum(np.arange(n) + half_window + 1, n)
    ratio = (c[hi] - c[lo]) / (hi - lo)[:, None, None]
    return m & (ratio < max_ratio)


def grow(mask, r):
    """四角く r 画素ふくらませる。"""
    out = mask.copy()
    for ax in (1, 2):
        acc = out.copy()
        for d in range(1, r + 1):
            a = [slice(None)] * 3
            b = [slice(None)] * 3
            a[ax], b[ax] = slice(d, None), slice(None, -d)
            acc[tuple(a)] |= out[tuple(b)]
            acc[tuple(b)] |= out[tuple(a)]
        out = acc
    return out


def cells(mask, size):
    n, h, w = mask.shape
    gh, gw = h // size, w // size
    return mask[:, :gh * size, :gw * size].reshape(n, gh, size, gw, size).sum((2, 4))


def crowded(mask, size, minimum):
    """周り3×3升に minimum 画素以上ある所。建物の集まりを、数画素だけの金鉱などと区別する。"""
    c = np.pad(cells(mask, size), ((0, 0), (1, 1), (1, 1)))
    around = np.lib.stride_tricks.sliding_window_view(c, (3, 3), axis=(1, 2)).sum((-1, -2)) >= minimum
    big = around.repeat(size, 1).repeat(size, 2)
    out = np.zeros_like(mask)
    out[:, :big.shape[1], :big.shape[2]] = big
    return out & mask


def contact_cells(labels, teams, pids, conf):
    """プレイヤーごとの、敵と近づいている点の升目 {番号: (N, 升目の行, 列)}。

    資源の点はプレイヤーの色に似ていることがあるので、動いている点と、密集した建物だけを
    プレイヤーの点として扱う。どちらも動いていない隣り合わせは接触としない。
    """
    size = conf["cell"]
    move = {p: moving(labels, p, conf["half_window"], conf["moving_ratio"]) for p in pids}
    real = {p: move[p] | crowded(labels == p, size, conf["crowd_min"]) for p in pids}
    out = {}
    for p in pids:
        foes = [q for q in pids if teams[q] != teams[p]]
        foe = np.logical_or.reduce([real[q] for q in foes])
        foe_moving = np.logical_or.reduce([move[q] for q in foes])
        c = (move[p] & grow(foe, conf["reach"])) | (real[p] & grow(foe_moving, conf["reach"]))
        out[p] = cells(c, size).astype(np.uint8)
    return out


def _cells_job(args):
    labels, teams, pids, conf = args
    return contact_cells(solid(labels, pids, conf["dot"]), teams, pids, conf)


def contacts(labels, teams, conf, run=map):
    """敵対する2色が近くに居て、少なくとも一方が動いている升目を集め、時空間でまとめる。

    teams: {プレイヤー番号: チーム番号}  run: 区切った時間ごとの計算を並列にするときの map
    戻り値: [{start, end, x, y, players:{番号: 点の画素数の最大}, strength}]（start/end はコマ番号）
    """
    present = np.bincount(labels.ravel(), minlength=256)
    pids = [p for p in teams if present[p]]
    if len({teams[p] for p in pids}) < 2:
        return []
    n, size, block, pad = len(labels), conf["cell"], conf["block"], conf["half_window"]
    jobs = [(labels[max(0, a - pad):a + block + pad], teams, pids, conf) for a in range(0, n, block)]
    per = {p: [] for p in pids}
    for a, part in zip(range(0, n, block), run(_cells_job, jobs)):
        lead = a - max(0, a - pad)
        for p in pids:
            per[p].append(part[p][lead:lead + min(block, n - a)])
    per = {p: np.concatenate(v).astype(np.int32) for p, v in per.items()}
    hot = sum(per.values())
    active = hot >= conf["cell_min"]
    idx = np.argwhere(active)
    where = {tuple(v): i for i, v in enumerate(idx.tolist())}
    parent = list(range(len(idx)))

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    r = conf["join_cells"]
    for i, (t, y, x) in enumerate(idx.tolist()):
        for dt in range(0, conf["join_steps"] + 1):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    j = where.get((t + dt, y + dy, x + dx))
                    if j is not None and j != i:
                        a, b = root(i), root(j)
                        if a != b:
                            parent[a] = b
    groups = {}
    for i in range(len(idx)):
        groups.setdefault(root(i), []).append(i)
    out = []
    for g in groups.values():
        v = idx[g]
        weight = hot[v[:, 0], v[:, 1], v[:, 2]].astype(float)
        t0, t1 = int(v[:, 0].min()), int(v[:, 0].max())
        players = {}
        for p, c in per.items():
            s = c[v[:, 0], v[:, 1], v[:, 2]]
            by_t = np.bincount(v[:, 0] - t0, weights=s)
            if by_t.max() >= conf["player_min"]:
                players[p] = int(by_t.max())
        if len({teams[p] for p in players}) < 2 or t1 - t0 + 1 < conf["min_steps"]:
            continue
        out.append({
            "start": t0, "end": t1,
            "x": round(float((v[:, 2] * weight).sum() / weight.sum() * size + size / 2), 1),
            "y": round(float((v[:, 1] * weight).sum() / weight.sum() * size + size / 2), 1),
            "players": players, "strength": int(weight.sum()),
        })
    return sorted(out, key=lambda e: e["start"])


def box_sum(a, rx, ry):
    """各位置のまわり (2rx+1) x (2ry+1) の合計。"""
    c = np.pad(a.astype(np.float64), ((ry + 1, ry), (rx + 1, rx))).cumsum(0).cumsum(1)
    w, h = 2 * rx + 1, 2 * ry + 1
    return c[h:, w:] - c[:-h, w:] - c[h:, :-w] + c[:-h, :-w]


def homes(labels, pids, conf, fps):
    """各プレイヤーの拠点のおおよその位置。動かずに残った点(建物)の数が最も多い所。

    初めて見えた所を拠点にすると攻めてきた軍を、残った時間で数えると先に見つけた離れの建物を、拠点と取り違える。
    """
    out = {}
    seen = labels[::max(1, int(conf["every_seconds"] * fps))]
    for p in pids:
        run = np.zeros(seen.shape[1:], np.int32)          # 同じ点が続いているコマ数
        kept = np.zeros(seen.shape[1:], bool)
        for f in seen:
            run = np.where(f == p, run + 1, 0)
            kept |= run >= conf["hold_samples"]
        if not kept.any():
            continue
        near = box_sum(kept, *conf["reach"])
        y, x = np.unravel_index(near.argmax(), near.shape)
        out[p] = [int(x), int(y)]
    return out
