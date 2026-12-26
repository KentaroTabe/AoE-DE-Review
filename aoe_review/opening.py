"""試合の、開始から青銅か鉄の時代に入るまでの要約。保存した結果 data.json だけから求める。"""

AGES = {"tool": 2, "bronze": 3, "iron": 4}          # スコア欄の時代の番号。石の時代が 1
GOALS = ("bronze", "iron")
RESOURCES = ("food", "wood", "gold", "stone")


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


def gathered(game, stock, conf):
    """各コマまでに採った量の推定。最初のコマからの、残りが増えた分の合計。

    使ったのと同じコマに入った分は残りに出ないので、減ったコマには前後の採取の速さで補う。修理のように少しずつ減る
    コマ(gather_drip まで)は、採っていれば残りが増えるので補わない。一度に大きく増えたコマ(gather_refund から)は
    建設などの取り消しで戻った分とみて、同じように前後の速さに置き換える。
    """
    known = [i for i, v in enumerate(stock) if v is not None]
    steps = [(game[a], game[b] - game[a], stock[b] - stock[a]) for a, b in zip(known, known[1:])]
    plain = [-conf["gather_drip"] <= d < conf["gather_refund"] for _, _, d in steps]

    def speed(n):
        """n 番目の区間の前後で、そのまま数えられる区間だけの1秒あたりの量。"""
        gain = seconds = 0
        for side in (range(n - 1, -1, -1), range(n + 1, len(steps))):
            for k in side:
                if abs(steps[k][0] - steps[n][0]) > conf["gather_window_seconds"]:
                    break
                if plain[k]:
                    gain, seconds = gain + max(0, steps[k][2]), seconds + steps[k][1]
        return gain / seconds if seconds else 0

    out, total, n = [], 0, 0
    for i in range(len(game)):
        if n < len(steps) and i == known[n + 1]:
            total += max(0, steps[n][2]) if plain[n] else speed(n) * steps[n][1]
            n += 1
        out.append(round(total))
    return out


def worked(game, workers):
    """各コマまでの、担当の人数×秒の合計。読めなかったコマは、直前の人数が続いたとみる。"""
    out, total, now = [], 0, 0
    for i, n in enumerate(workers):
        if i:
            total += now * (game[i] - game[i - 1])
        now = now if n is None else n
        out.append(round(total))
    return out


def summary(data, kinds, conf, goal="bronze"):
    """自分の、開始から goal の時代に入るまで。kinds: {アイコンの鍵: 種類}"""
    own, game = data["meta"]["own"], data["game"]
    ages = list(AGES)[:list(AGES).index(goal) + 1]
    when = {p: {a: reached(game, b["age"], AGES[a]) for a in ages} for p, b in data["board"].items()}
    # スコア欄で読めなかった分は、生産欄で時代の進化が終わった時刻で補う
    grown = [e["t"] for e in data["production"]["events"] if e["kind"] == "done" and kinds.get(e["icon"]) == "age"]
    into = {a: when[own][a] if when[own][a] is not None else next(iter(grown[n:]), None) for n, a in enumerate(ages)}
    until = into[goal] if into[goal] is not None else data["meta"]["game_end"]
    spans = [dict(s, kind=kinds.get(s["icon"])) for s in data["production"]["spans"] if s["start"] < until]

    def begun(t):
        """t に入った時代の研究を始めた時刻。"""
        for s in spans:
            if t is not None and s["kind"] == "age" and abs(s["end"] - t) <= conf["age_slack_seconds"]:
                return next((a for a, _ in cut([[s["start"], s["end"]]], s["waiting"])), None)
        return None

    readable = [p for p, b in data["board"].items() if any(v is not None for v in b["age"])]

    def rank(k):
        """[何番目, 時代を読めた人数, 読めなかった人数]。自分の時刻をスコア欄で読めないときは、ほかの人も読めていないことがあるので出さない。"""
        mine = when[own][k]
        times = [when[p][k] for p in readable if when[p][k] is not None]
        return None if mine is None else [1 + sum(t < mine for t in times), len(readable), len(when) - len(readable)]

    marks = {}
    for a in ages:
        marks[a + "_start"], marks[a] = begun(into[a]), into[a]
    series = dict({k: data["series"][k] for k in ("pop", "cap", "food", "wood", "gold", "stone", "w_food", "w_wood", "w_gold", "w_stone", "idle")},
                  villagers=data["people"]["fixed"])
    end = at(game, until) + 1
    series.update({"got_" + r: gathered(game[:end], data["series"][r][:end], conf) for r in RESOURCES})
    series.update({"sum_" + r: worked(game[:end], data["series"]["w_" + r][:end]) for r in RESOURCES})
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
        "id": data["id"], "until": until, "marks": marks, "rank": {a: rank(a) for a in ages},
        "at": {k: row(at(game, t)) for k, t in marks.items() if t is not None},
        # 前の時代に入ってから、次の時代の研究を始めるまで
        "idle": {a: idle(busy, into[ages[n - 1]] if n else game[0], marks[a + "_start"]) for n, a in enumerate(ages)},
        "capped": round(capped, 1),
        "spans": [{"icon": s["icon"], "start": s["start"], "end": min(s["end"], until), "waiting": s["waiting"]} for s in spans],
        "done": [{"icon": e["icon"], "t": e["t"], "n": e["n"]} for e in data["production"]["events"] if e["kind"] == "done" and e["t"] <= until],
        "series": dict({k: [v[i] for i in picks] for k, v in series.items()}, t=[game[i] for i in picks]),
    }
