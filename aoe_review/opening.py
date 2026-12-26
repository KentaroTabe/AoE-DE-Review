"""試合の序盤(開始から青銅の時代に入るまで)の要約。保存した結果 data.json だけから求める。"""

TOOL, BRONZE = 2, 3


def reached(game, ages, age):
    """その時代に入った時刻。入っていなければ None。"""
    return next((game[i] for i, v in enumerate(ages) if v is not None and v >= age), None)


def at(game, t):
    """時刻 t のコマ番号(t を過ぎない最後のコマ)。"""
    return max((i for i, g in enumerate(game) if g <= t), default=0)


def merge(intervals):
    out = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        elif b > a:
            out.append([a, b])
    return out


def cut(intervals, holes):
    """intervals から holes の時間を除く。"""
    out = []
    for a, b in intervals:
        for x, y in merge(holes):
            if y <= a or x >= b:
                continue
            if x > a:
                out.append([a, x])
            a = max(a, y)
        if a < b:
            out.append([a, b])
    return out


def idle(busy, start, end):
    """start から end までのうち、busy に入っていない秒数。"""
    if start is None or end is None or end <= start:
        return None
    return round(end - start - sum(max(0, min(b, end) - max(a, start)) for a, b in merge(busy)), 1)


def summary(data, kinds, conf):
    """自分の序盤。kinds: {アイコンの鍵: 種類}"""
    own, game = data["meta"]["own"], data["game"]
    when = {p: [reached(game, b["age"], a) for a in (TOOL, BRONZE)] for p, b in data["board"].items()}
    tool, bronze = when[own]
    until = bronze if bronze is not None else data["meta"]["game_end"]
    spans = [dict(s, kind=kinds.get(s["icon"])) for s in data["production"]["spans"] if s["start"] < until]

    def begun(t):
        """t に入った時代の研究を始めた時刻。"""
        for s in spans:
            if t is not None and s["kind"] == "age" and abs(s["end"] - t) <= conf["age_slack_seconds"]:
                return next((a for a, _ in cut([[s["start"], s["end"]]], s["waiting"])), None)
        return None

    readable = [p for p, b in data["board"].items() if any(v is not None for v in b["age"])]

    def rank(k):
        """[何番目, 時代を読めた人数, 読めなかった人数]"""
        mine = when[own][k]
        times = [when[p][k] for p in readable if when[p][k] is not None]
        return None if mine is None else [1 + sum(t < mine for t in times), len(readable), len(when) - len(readable)]

    marks = {"tool_start": begun(tool), "tool": tool, "bronze_start": begun(bronze), "bronze": bronze}
    series = dict({k: data["series"][k] for k in ("pop", "cap", "food", "wood", "gold", "stone", "w_food", "w_wood", "w_gold", "w_stone", "idle")},
                  villagers=data["people"]["fixed"])
    row = lambda i: {k: v[i] for k, v in series.items()}
    # 町の中心の仕事は町の人の生産と時代の進化。待機中(人口の上限か順番待ち)は進んでいないので除く
    busy = [x for s in spans if s["kind"] in ("villager", "age") for x in cut([[s["start"], s["end"]]], s["waiting"])]
    last = at(game, until)
    picks, t = [], game[0]
    while t < until:
        picks.append(at(game, t))
        t += conf["step_seconds"]
    picks.append(last)
    capped = sum(min(game[i + 1], until) - game[i] for i in range(last)
                 if series["pop"][i] is not None and series["cap"][i] is not None and series["pop"][i] >= series["cap"][i])
    return {
        "id": data["id"], "until": until, "marks": marks, "rank": {"tool": rank(0), "bronze": rank(1)},
        "at": {k: row(at(game, t)) for k, t in marks.items() if t is not None},
        "idle": {"tool": idle(busy, game[0], marks["tool_start"]), "bronze": idle(busy, tool, marks["bronze_start"])},
        "capped": round(capped, 1),
        "spans": [{"icon": s["icon"], "start": s["start"], "end": min(s["end"], until), "waiting": s["waiting"]} for s in spans],
        "done": [{"icon": e["icon"], "t": e["t"], "n": e["n"]} for e in data["production"]["events"] if e["kind"] == "done" and e["t"] <= until],
        "series": dict({k: [v[i] for i in picks] for k, v in series.items()}, t=[game[i] for i in picks]),
    }
