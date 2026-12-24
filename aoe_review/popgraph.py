"""試合後の「統計 タイムライン」の積み上げグラフを読む（純粋な計算）。"""
import numpy as np


def label_colors(img, palette, distance):
    """画素ごとに最も近いプレイヤー番号の添字。遠い画素は -1。"""
    ref = np.array(list(palette.values()), np.int32)
    d = np.abs(img[:, :, None].astype(np.int32) - ref[None, None]).sum(-1)
    return np.where(d.min(2) < distance, d.argmin(2), -1)


def stack_order(labels, present_min=0.02):
    """グラフの上から下への並び順。左端の列での各色の中央の高さで決める。"""
    k = labels.max() + 1
    col = labels[:, 3:12]
    ys = []
    for i in range(k):
        m = col == i
        if m.mean() > present_min:
            ys.append((np.nonzero(m)[0].mean(), i))
    return [i for _, i in sorted(ys)]


def shares(labels, order):
    """列ごとに、各プレイヤーが占める割合 (人数, 列)。

    上から order の順に並ぶという制約のもとで、色の食い違いが最少になる境界を選ぶ。
    時代のアイコンや縦線が重なっていても、並び順に反する色として無視される。
    """
    h, w = labels.shape
    n = len(order)
    miss = np.stack([(labels != i) & (labels >= 0) for i in order])          # n,h,w
    cum = np.concatenate([np.zeros((n, 1, w), np.int32), np.cumsum(miss, 1)], 1)  # n,h+1,w
    # best[k][y] = 上から k 人ぶんが y 行目までを占めるときの最少の食い違い
    best = cum[0].astype(np.float32)
    back = []
    for k in range(1, n):
        g = best - cum[k]
        m = np.minimum.accumulate(g, 0)
        first = np.where(g <= m, np.arange(h + 1)[:, None], 0)
        back.append(np.maximum.accumulate(first, 0))
        best = m + cum[k]
    cuts = [np.full(w, h)]
    for b in reversed(back):
        cuts.append(b[cuts[-1], np.arange(w)])
    cuts.append(np.zeros(w, np.int64))
    cuts = np.array(cuts[::-1])
    out = np.diff(cuts, axis=0) / h
    # 縦線などで色がほとんど読めない列は、最寄りの読める列で埋める
    good = np.nonzero((labels >= 0).mean(0) > 0.5)[0]
    if len(good):
        near = good[np.abs(np.arange(w)[:, None] - good[None]).argmin(1)]
        out = out[:, near]
    return out


def smooth_median(a, width):
    pad = width // 2
    p = np.pad(a, ((0, 0), (pad, pad)), mode="edge")
    return np.median(np.lib.stride_tricks.sliding_window_view(p, width, axis=1), 2)


def populations(share, duration, own_index, own_pop, step=10):
    """割合を人数に直す。own_pop: {ゲーム内秒: HUD で読んだ自分の人口}

    総人口 = 自分の人口 / 自分の割合。戻り値は [(秒, 総人口, [各人口])]。
    """
    w = share.shape[1]
    out = []
    for t in range(0, int(duration) + 1, step):
        x = min(int(round(t / duration * (w - 1))), w - 1)
        near = [own_pop[s] for s in range(t - 3, t + 4) if s in own_pop]
        s = share[:, x]
        if not near or s[own_index] < 0.02:
            out.append((t, None, [None] * len(s)))
            continue
        total = float(np.median(near)) / s[own_index]
        out.append((t, round(total, 1), [round(float(v * total), 1) for v in s]))
    return out
