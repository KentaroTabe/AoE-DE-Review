"""生産欄の読みを、予約・完成・取消・待機の記録に変える（純粋な計算）。

生産欄は施設ごとに1枠で、並びは進捗の大きい順に入れ替わる。枠そのものに番号は無いので、
隣り合うコマの間で「同じアイコンで、進捗が少し進んだ枠」を同じ施設とみなしてつなぐ。
"""


def _align(prev, cur, conf):
    """同じアイコンの枠どうしを、進捗の順を保って対応づける。入力は (添字, 枠) を進捗の大きい順に並べたもの。"""
    n, m = len(prev), len(cur)
    skip = 1.0
    cost = [[0.0] * (m + 1) for _ in range(n + 1)]
    move = [[None] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        for j in range(m + 1):
            if i == j == 0:
                continue
            best = None
            if i and (best is None or cost[i - 1][j] + skip < best[0]):
                best = (cost[i - 1][j] + skip, "a")
            if j and (best is None or cost[i][j - 1] + skip < best[0]):
                best = (cost[i][j - 1] + skip, "b")
            if i and j:
                p, c = prev[i - 1][1], cur[j - 1][1]
                step = c["progress"] - p["progress"]
                if -conf["progress_jitter"] <= step <= conf["progress_step"]:
                    change = (c["count"] or 1) - (p["count"] or 1)
                    v = cost[i - 1][j - 1] + abs(step) + 0.2 * min(abs(change), 3)
                    if v < best[0]:
                        best = (v, "ab")
            cost[i][j], move[i][j] = best
    out = []
    i, j = n, m
    while i or j:
        k = move[i][j]
        if k == "ab":
            out.append((prev[i - 1][0], cur[j - 1][0]))
        i -= k in ("a", "ab")
        j -= k in ("b", "ab")
    return out


def _pair(prev, cur, conf, techs):
    """前のコマの枠と今のコマの枠を対応づける。[(前の添字, 今の添字, 種類)] を返す。"""
    out = []
    left_a, left_b = set(range(len(prev))), set(range(len(cur)))

    def take(a, b, kind):
        out.append((a, b, kind))
        left_a.discard(a)
        left_b.discard(b)

    for icon in {p["icon"] for p in prev}:
        a = [(i, p) for i, p in enumerate(prev) if p["icon"] == icon]
        b = [(i, c) for i, c in enumerate(cur) if c["icon"] == icon]
        if not b:
            continue
        if icon in techs:            # 同じ研究が同時に2つ進むことはない
            take(a[0][0], b[0][0], "same")
            continue
        key = lambda x: -x[1]["progress"]
        for x, y in _align(sorted(a, key=key), sorted(b, key=key), conf):
            take(x, y, "same")
    for a in sorted(left_a):
        p = prev[a]
        if p["icon"] in techs or p["progress"] < conf["done_progress"]:
            continue
        for b in sorted(left_b):
            if cur[b]["icon"] == p["icon"] and cur[b]["progress"] <= conf["restart_progress"]:
                take(a, b, "restart")
                break
    # 兵種の改良が終わると、生産途中の枠の絵が、進捗はそのままで新しい兵種に変わる
    for a in sorted(left_a):
        p = prev[a]
        if p["icon"] in techs or p["progress"] >= conf["done_progress"]:
            continue
        for b in sorted(left_b):
            c = cur[b]
            if (c["icon"] not in techs and c["icon"] != p["icon"] and p["count"] == c["count"]
                    and abs(c["progress"] - p["progress"]) <= conf["rename_step"]):
                take(a, b, "renamed")
                break
    return out


def steady_counts(frames, max_len=2):
    """枠の個数が数コマだけ跳ねて元に戻る読みを直す。同じ種類・同じ並びの枠どうしで比べる。"""
    out = [None if f is None else [dict(t) for t in f] for f in frames]
    for i in range(1, len(out)):
        a = out[i - 1]
        if not a or not out[i]:
            continue
        for k in range(1, max_len + 1):
            if i + k >= len(out) or not out[i + k]:
                break
            c = out[i + k]
            if [t["icon"] for t in a] != [t["icon"] for t in c]:
                continue
            for j, t in enumerate(out[i]):
                if j < len(a) and t["icon"] == a[j]["icon"] and a[j]["count"] == c[j]["count"] != t["count"]:
                    t["count"] = a[j]["count"]
    return out


def track(frames, conf, techs=(), partial=None):
    """frames: コマごとの枠の一覧（None は読めないコマ）。

    partial: {コマ: 読めた枠} 一部の枠だけ読めないコマ。研究は同時に1つしか無いので、枠のつながりが分からなくても
    進捗だけは追える。追わないと、読めない間に終わった研究を取消と数えてしまう。

    戻り値は出来事の一覧。kind は
      queued   予約が n 件増えた
      done     1件完成した
      canceled 完成前に n 件消えた（取消か、施設の破壊か、待機中の撤回かは区別できない）
    i はコマ番号、lane は同じ施設とみなした枠の通し番号。
    """
    events = []
    lanes = []            # 前のコマの各枠の lane
    prev = []
    last = 0
    next_lane = 0
    spans = []            # [{lane, icon, start, end, waiting:[コマ], done}]
    open_spans = {}
    for i, cur in enumerate(frames):
        if cur is None:
            seen = {t["icon"]: t for t in (partial or {}).get(i, ()) if t["icon"] in techs}
            prev = [dict(p, progress=seen[p["icon"]]["progress"], state=seen[p["icon"]]["state"])
                    if p["icon"] in seen and seen[p["icon"]]["progress"] >= p["progress"] else p for p in prev]
            continue
        gap = i - last
        last = i
        c2 = conf
        if gap > 1:       # 読めなかった分だけ、進捗の進みを大きめに許す
            c2 = dict(conf, progress_step=min(1.0, conf["progress_step"] * gap))
        pairs = _pair(prev, cur, c2, techs)
        now = [None] * len(cur)
        seen = set()
        for a, b, kind in pairs:
            seen.add(a)
            now[b] = lanes[a]
            p, c = prev[a], cur[b]
            before, after = p["count"] or 1, c["count"] or 1
            if p["icon"] in techs:
                before = after = 1
            if kind == "renamed":
                open_spans[lanes[a]]["icon"] = c["icon"]
            if kind == "restart":
                events.append({"i": i, "kind": "done", "icon": p["icon"], "n": 1, "lane": lanes[a]})
                before -= 1
            if after > before:
                events.append({"i": i, "kind": "queued", "icon": c["icon"], "n": after - before, "lane": lanes[a]})
            elif after < before:
                events.append({"i": i, "kind": "canceled", "icon": c["icon"], "n": before - after, "lane": lanes[a]})
        for a, p in enumerate(prev):
            if a in seen:
                continue
            tech = p["icon"] in techs
            n = 1 if tech else p["count"] or 1
            ln = lanes[a]
            finished = p["progress"] >= c2["tech_done_progress" if tech else "done_progress"] and p["state"] != "waiting"
            if finished:
                events.append({"i": i, "kind": "done", "icon": p["icon"], "n": 1, "lane": ln})
                n -= 1
            if n > 0:
                events.append({"i": i, "kind": "canceled", "icon": p["icon"], "n": n, "lane": ln})
            open_spans.pop(ln)["end"] = i
        for b, c in enumerate(cur):
            if now[b] is None:
                now[b] = next_lane
                next_lane += 1
                events.append({"i": i, "kind": "queued", "icon": c["icon"],
                               "n": 1 if c["icon"] in techs else c["count"] or 1, "lane": now[b]})
                s = {"lane": now[b], "icon": c["icon"], "start": i, "end": None, "waiting": []}
                spans.append(s)
                open_spans[now[b]] = s
            if c["state"] == "waiting":
                open_spans[now[b]]["waiting"].append(i)
        prev, lanes = cur, now
    for s in open_spans.values():
        s["end"] = last + 1
    return events, spans


def drop_blips(frames, max_len):
    """数コマだけ枠が全部消えて、同じ並びに戻る所は、吹き出しなどの隠れとみなして欠測にする。"""
    out = list(frames)
    i = 0
    n = len(out)
    while i < n:
        if out[i] == [] and i > 0 and out[i - 1]:
            j = i
            while j < n and out[j] == []:
                j += 1
            if j < n and j - i <= max_len and out[j]:
                a, b = out[i - 1], out[j]
                same = [x["icon"] for x in a] == [x["icon"] for x in b]
                if same and all(y["progress"] >= x["progress"] for x, y in zip(a, b)):
                    for k in range(i, j):
                        out[k] = None
            i = j
        else:
            i += 1
    return out


def drop_ghosts(frames):
    """右端に1コマだけ現れた枠を除く。枠の無い所の背景が、たまたま見本に似たもの。"""
    out = list(frames)
    for i in range(1, len(out) - 1):
        a, b, c = out[i - 1], frames[i], frames[i + 1]
        if a is None or b is None or c is None:
            continue
        k = len(a)
        if len(b) > k == len(c) and [t["icon"] for t in b[:k]] == [t["icon"] for t in a]:
            out[i] = b[:k]
    return out
