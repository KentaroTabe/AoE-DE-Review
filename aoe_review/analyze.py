"""録画1本を解析して、閲覧画面が読む data.json と画像を作る。

    python3 -m aoe_review.analyze 録画.mp4            解析し、終わったら録画を消す
    python3 -m aoe_review.analyze 録画.mp4 --keep     解析し、録画を残す
    python3 -m aoe_review.analyze 録画.mp4 --reuse    保存済みの読みから計算だけやり直す
    python3 -m aoe_review.analyze 試合の番号 --reuse  同じ。録画を消したあとはこちら(番号は matches/ のフォルダ名)
"""
import argparse
import difflib
import hashlib
import io
import json
import re
import sys
import time
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from PIL import Image

from . import discard, extract, media, minimap, people, popgraph, postgame, pregame, production
from .icons import Library


def say(text):
    print(text, flush=True)


ROOT = Path(__file__).resolve().parent.parent
CONFIG = Path(__file__).with_name("config.json")
SAMPLE_AT = 0.48            # ffmpeg の fps は間隔の中ほどのコマを選ぶ。i 番目の読みは、動画の (i + 0.48) / fps 秒の画面
RESOURCES = ("wood", "food", "gold", "stone")
VERSION = 2                 # data.json の形。変えたら、古い結果は解析し直しになる


def match_id(path):
    """ファイルの大きさと先頭部分から決める試合の番号。名前を変えても同じ試合と分かる。"""
    p = Path(path)
    with open(p, "rb") as f:
        head = f.read(1 << 20)
    return hashlib.sha1(head + str(p.stat().st_size).encode()).hexdigest()[:10]


def up_to_date(folder):
    """今の形の解析結果があるか。"""
    f = Path(folder) / "data.json"
    return f.exists() and json.loads(f.read_text(encoding="utf-8")).get("version") == VERSION


def to_int(v):
    return int(v) if v is not None and v.isdigit() else None


def start_values(numbers, first):
    """資源と人口の開始時の値。時計が動き出す前から表示されているので、読める所までさかのぼる。"""
    i = first
    while i > 0 and all(v[i - 1] is not None for v in numbers.values()):
        i -= 1
    return {k: numbers[k][i] for k in ("food", "wood", "gold", "stone", "pop")}


def split_pop(v):
    a, _, b = (v or "").partition("/")
    return (int(a), int(b)) if a.isdigit() and b.isdigit() else (None, None)


def game_clock(clock, fps):
    """1秒きざみの時計を、動画の時刻に対する滑らかなゲーム内時刻に直す。(時刻の列, 最初のコマ, 最後のコマ)"""
    seen = [i for i, c in enumerate(clock) if c is not None]
    first, last = seen[0], seen[-1]
    x, y = [], []
    for i in seen:
        if not y or clock[i] > y[-1]:
            x.append(i)
            y.append(clock[i])
    n = np.arange(first, last + 1)
    return np.interp(n, x, y), first, last


def teams_of(scores, players):
    """チーム平均が常に等しい組を同じチームとみなす。"""
    same = Counter()
    both = Counter()
    for s in scores:
        if len({v[1] for v in s.values()}) < 2:
            continue
        for a in s:
            for b in s:
                if a < b:
                    both[a, b] += 1
                    same[a, b] += s[a][1] == s[b][1]
    team = {}
    for p in players:
        mate = next((q for q in team if both[min(p, q), max(p, q)] and
                     same[min(p, q), max(p, q)] / both[min(p, q), max(p, q)] > 0.9), None)
        team[p] = team[mate] if mate else len(set(team.values())) + 1
    # 平均が自分の点と違うのに相手が見つからない人が居て、点の読めなかった人が1人だけなら、その2人は味方
    unread = [p for p in players if not any(p in s for s in scores)]
    alone = [p for p in players if p not in unread and sum(t == team[p] for t in team.values()) == 1
             and np.mean([s[p][0] != s[p][1] for s in scores if p in s]) > 0.9]
    if len(unread) == len(alone) == 1:
        team[unread[0]] = team[alone[0]]
    order = sorted(set(team.values()))
    return {p: order.index(t) + 1 for p, t in team.items()}


def eliminated_at(scores, pid, hold):
    """取り消し線が付いたままになった最初のコマ。"""
    marks = [(i, s[pid][4]) for i, s in enumerate(scores) if pid in s]
    for k, (i, m) in enumerate(marks):
        rest = [x for _, x in marks[k:k + hold]]
        if m and sum(rest) >= 0.8 * len(rest):
            return i
    return None


def count_techs(events, kinds, start):
    """終えた研究と時代の進化の数。戦績表と同じく、開始時に持っている分(石の時代)を start として足す。"""
    return start + sum(e["kind"] == "done" and kinds.get(e["icon"]) in ("tech", "age") for e in events)


def table_techs(shots, pid):
    """試合後の「テクノロジー」の画面に出ている、その人の技術数。画面が無いか読めなければ None。"""
    for s in shots:
        if s["table"] and "テクノロジー" in (s["title"] or "") and "テクノロジー" in s["table"]["columns"]:
            row = s["table"]["rows"].get(pid)
            value = row[s["table"]["columns"].index("テクノロジー")] if row else None
            return int(value) if value and value.isdigit() else None
    return None


def score_seen(scores, pid, gone):
    """スコア欄が出ているコマのうち、その人の点を読めた割合。脱落したあとは線で読みにくく、点も動かないので数えない。"""
    shown = [s for s in scores[:gone] if s]
    return round(sum(pid in s for s in shown) / max(1, len(shown)), 2)


def hold(values):
    """欠測を直前の値で埋める（スコア欄が吹き出しに隠れた所など）。"""
    out, last = [], None
    for v in values:
        last = v if v is not None else last
        out.append(last)
    return out


def steps_only(values):
    """時代のように増えるだけの値から、1コマだけの読み違いを除く。"""
    out, cur = [], None
    for i, v in enumerate(values):
        if v is not None and (cur is None or (v > cur and values[i:i + 4].count(v) >= 3)):
            cur = v
        out.append(cur)
    return out


def runs(flags):
    out, s = [], None
    for i, f in enumerate(list(flags) + [False]):
        if f and s is None:
            s = i
        elif not f and s is not None:
            out.append((s, i))
            s = None
    return out


def steady_players(scores):
    """スコア欄に続けて出ていたプレイヤーの番号。"""
    seen = Counter(p for s in scores for p in s)
    return sorted(p for p, c in seen.items() if c > len(scores) * 0.05)


def png(img):
    b = io.BytesIO()
    Image.fromarray(img).save(b, "PNG")
    return b.getvalue()


def take_stills(raw, conf, video, out):
    """録画を消したあとも計算をやり直せるように、文字認識に使う画面を残す。

    names はスコア欄の切り抜き、setup は試合前の設定画面、post は試合後の統計画面。
    """
    _, first, last = game_clock(raw["clock"], raw["fps"])
    players = steady_players(raw["scores"][first:last + 1])
    size = (raw["info"]["width"], raw["info"]["height"])
    for f in (*out.glob("post*.jpg"), *out.glob("setup*.jpg")):         # 前の解析の残り
        f.unlink()

    def keep(name, img):
        Image.fromarray(img).save(out / name, quality=conf["postgame"]["quality"])
        return name

    most = max(map(len, raw["scores"]))
    seen = [i for i, s in enumerate(raw["scores"]) if s and len(s) == most]
    names = []
    for i in sorted({seen[len(seen) * k // 6] for k in range(1, 6)}) if seen else []:
        frame = next(media.stream(video, conf, i / raw["fps"], 1, 1, {"score": conf["regions"]["score"]}, size))
        names.append((i, png(frame["score"][:, :conf["score"]["x"][1]])))
    setup = [(tab, t, keep(f"setup{k}.jpg", img)) for k, (tab, t, img) in enumerate(pregame.screens(video, conf, first / raw["fps"], size))]
    # グラフは色の境目を画素単位で読むので、その部分だけ劣化なしでも残す
    post = []
    for k, (t, img) in enumerate(postgame.screens(video, conf, (last + 2) / raw["fps"], raw["info"]["duration"], size)):
        plot = postgame.plot_area(img, conf)
        graph = postgame.read_graph(plot, conf, {p: conf["player_colors"][p] for p in players})
        post.append((t, keep(f"post{k}.jpg", img), png(plot) if graph else None))
    return {"names": names, "setup": setup, "post": post}


def read_names(raw, conf, exe, folder, players):
    """スコア欄の名前と文明名。複数の時刻で読み、多数決を採る。({番号: (名前, 文明)}, 読めなかった枚数)"""
    votes = {p: Counter() for p in players}
    paths = []
    for k, (i, png) in enumerate(raw["stills"]["names"], 1):
        im = Image.open(io.BytesIO(png))
        p = folder / f"names{k}.png"
        im.resize((im.width * 3, im.height * 3), Image.BICUBIC).save(p)
        paths.append((p, i))
    result, unread = media.ocr(exe, [p for p, _ in paths], folder / "ocr.json", conf["ocr"]["timeout_seconds"])
    for p, i in paths:
        for pid, v in raw["scores"][i].items():
            if pid not in votes:
                continue
            line = [w for w in sorted(result[str(p)]) if abs(w[1] / 3 - (v[3] + 5)) < 8]
            text = " ".join(w[3] for w in line)
            m = re.match(r"\s*(.+?)\s*[\(（]\s*(.+?)\s*[\)）]", text)
            if m:
                votes[pid][m.group(1), m.group(2)] += 1
        p.unlink()
    return {p: v.most_common(1)[0][0] for p, v in votes.items() if v}, unread


def civilization(text, conf):
    """文明名は決まっているので、文字認識の小さな読み違いを最も近い名前に寄せる。"""
    return next(iter(difflib.get_close_matches(text, conf["civilizations"], 1, conf["civilization_match"])), text)


def read_timeline_names(raw, conf, exe, folder):
    """試合後のタイムラインにある名前と文明。({番号: (名前, 文明)}, 読めなかった枚数)

    全員が載るので、スコア欄で読めなかった人を補える。
    """
    c = conf["postgame"]
    name = next((n for _, n, plot in raw["stills"]["post"] if plot and (folder / n).exists()), None)
    if name is None:
        return {}, 0
    x, y, w, h = c["names"]
    im = Image.open(folder / name).convert("RGB").crop((x, y, x + w, y + h))
    p = folder / "timeline_names.png"
    im.resize((w * c["names_scale"], h * c["names_scale"]), Image.BICUBIC).save(p)
    words, unread = media.ocr(exe, [p], folder / "ocr.json", conf["ocr"]["timeout_seconds"])
    p.unlink()
    return postgame.timeline_names(np.asarray(im), words[str(p)], conf["player_colors"], c["names_scale"], c["color_distance"], c["names_pixels"]), unread


def read_setup(raw, conf, exe, folder):
    """試合前の設定画面の [{タブ, 画像, 項目}]。(一覧, 読めなかった枚数)"""
    shots = [s for s in raw["stills"]["setup"] if (folder / s[2]).exists()]
    paths = []
    for _, _, name in shots:
        p = folder / f"panel_{Path(name).stem}.png"
        pregame.panel(np.asarray(Image.open(folder / name).convert("RGB")), conf["setup"]).save(p)
        paths.append(p)
    words, unread = media.ocr(exe, paths, folder / "ocr.json", conf["ocr"]["timeout_seconds"])
    for p in paths:
        p.unlink()
    return [{"tab": tab, "file": name, "fields": pregame.fields(words[str(p)], conf["setup"])}
            for (tab, _, name), p in zip(shots, paths)], unread


def place_name(x, y, homes, names, reach=45):
    if homes:
        pid, d = min(((p, ((x - h[0]) ** 2 + ((y - h[1]) * 2) ** 2) ** 0.5) for p, h in homes.items()), key=lambda t: t[1])
        if d < reach:
            return f"{names[pid]}の拠点付近"
    v = "上" if y < 75 else "下" if y > 131 else ""
    h = "左" if x < 150 else "右" if x > 260 else ""
    return f"地図の{h}{v}寄り" if h or v else "地図の中央"


def build(raw, conf, library, out, log=say):
    fps = raw["fps"]
    game, first, last = game_clock(raw["clock"], fps)
    n = last - first + 1
    cut = slice(first, last + 1)
    at = lambda i: round(float(game[max(0, min(n - 1, i))]), 1)
    scores = raw["scores"][cut]
    exe = media.ocr_tool(ROOT / ".cache")
    listed, unread = read_timeline_names(raw, conf, exe, out)
    steady = steady_players(scores)
    players = sorted({*steady, *listed})
    scores = [{p: v for p, v in s.items() if p in steady} for s in scores]
    log("  名前と試合後の画面を読んでいます…" if exe else "  文字認識が使えないため、名前と戦績表は画像だけ残します")
    named, more = read_names(raw, conf, exe, out, players)
    named = {p: (n, civilization(c, conf)) for p, (n, c) in {**listed, **named}.items()}
    setup, more2 = read_setup(raw, conf, exe, out)
    unread += more + more2
    own = next((p for p, v in named.items() if v[0] == "あなた"), players[0])
    names = {p: named.get(p, (f"プレイヤー{p}", ""))[0] for p in players}
    team = teams_of(scores, players)

    # 数列
    num = {k: [to_int(v) for v in raw["numbers"][k][cut]] for k in conf["numbers"] if k != "pop"}
    pops = [split_pop(v) for v in raw["numbers"]["pop"][cut]]
    num["pop"], num["cap"] = [p[0] for p in pops], [p[1] for p in pops]
    zero = conf["people"]["dropped_zero"]
    for k in RESOURCES:
        num[k], _ = people.restore_dropped_zero(num[k], zero["from"], zero["jump"])
    quality = {"missing": {k: sum(x is None for x in v) for k, v in num.items()}, "samples": n}
    for k in num:
        num[k], fixed = people.fill_gaps(num[k])
        quality.setdefault("filled", {})[k] = len(fixed)

    # 生産
    techs = {i["key"] for i in library.items if i["kind"] in ("tech", "age", "building")}
    villager = {i["key"] for i in library.items if i["kind"] == "villager"}
    c = conf["production"]
    same = library.canonical()
    frames = [[dict(t, icon=same.get(t["icon"], t["icon"])) for t in q] for q in raw["queue"][cut]]
    partial = {i: [t for t in q if t["icon"]] for i, q in enumerate(frames) if any(t["icon"] is None for t in q)}
    frames = [None if i in partial else q for i, q in enumerate(frames)]
    quality["queue_unreadable"] = sum(f is None for f in frames)
    frames = production.steady_counts(production.drop_blips(production.drop_ghosts(frames), c["blip_frames"]))
    events, spans = production.track(frames, c, techs, partial)
    # 試合が終わると生産欄も消える。これは取消ではない
    events = [e for e in events if not (e["kind"] == "canceled" and e["i"] >= n - 2 * c["blip_frames"])]
    for s in spans:
        waiting = set(s["waiting"])
        full = sum(num["cap"][i] is not None and num["pop"][i] is not None and num["pop"][i] >= num["cap"][i] for i in waiting)
        s["cap_wait"] = round(full / len(waiting), 2) if waiting and s["icon"] not in techs else 0
        a0 = s["start"]
        s["waiting"] = [[at(a0 + a), at(a0 + b)] for a, b in runs([i in waiting for i in range(a0, s["end"])])]
    made = [e for e in events if e["kind"] == "done" and e["icon"] not in techs]
    pop = [p for p in num["pop"] if p is not None]
    quality["check"] = {"produced": len(made), "pop_gain": sum(max(0, b - a) for a, b in zip(pop, pop[1:])),
                        "pop_loss": sum(max(0, a - b) for a, b in zip(pop, pop[1:]))}

    # 町の人
    parts = ["w_food", "w_wood", "w_gold", "w_stone", "idle"]
    shown = [None if any(num[k][i] is None for k in parts) else sum(num[k][i] for k in parts) for i in range(n)]
    born = [0] * n
    for e in events:
        if e["kind"] == "done" and e["icon"] in villager:
            born[e["i"]] += 1
    pc = conf["people"]
    fixed = people.corrected_civilians(shown, born, num["pop"], int(pc["window_seconds"] * fps), pc["slack_samples"])

    # 他プレイヤー
    board = {}
    for p in players:
        gone = eliminated_at(scores, p, conf["score"]["struck_hold"])
        board[p] = {
            "score": hold([s[p][0] if p in s else None for s in scores]),
            "team": hold([s[p][1] if p in s else None for s in scores]),
            "age": steps_only([s[p][2] if p in s else None for s in scores]),
            "gone": gone,
        }

    # ミニマップ
    log("  ミニマップから接触の候補を探しています…")
    every = int(fps / conf["minimap"]["fps"])
    labels = extract.unpack_labels(raw["labels"], conf["regions"]["minimap"][2])
    m0, m1 = (first + every - 1) // every, last // every
    labels = labels[m0:m1 + 1]
    mt = lambda k: at((m0 + k) * every - first)
    for p in players:               # 脱落した後に残る色は、似た色の地形や残骸なので数えない
        if board[p]["gone"] is not None:
            after = labels[max(0, (board[p]["gone"] + first) // every - m0):]
            after[after == int(p)] = 0
    homes = {str(p): v for p, v in minimap.homes(labels, [int(p) for p in players], conf["minimap"]["home"], conf["minimap"]["fps"]).items()}
    skip = conf["minimap"]["contact"]["every"]
    with Pool(conf["segments"]) as pool:
        contact = minimap.contacts(labels[::skip], {int(p): t for p, t in team.items()}, conf["minimap"]["contact"], pool.imap)
    for c in contact:
        c["start"], c["end"] = c["start"] * skip, c["end"] * skip

    # 試合後
    graph = None
    shots = [{"file": name, "video": round(t, 1), "title": None, "table": None} for t, name, _ in raw["stills"]["post"] if (out / name).exists()]
    plots = {name: p for _, name, p in raw["stills"]["post"] if p}
    words, more = media.ocr(exe, [out / s["file"] for s in shots], out / "ocr.json", conf["ocr"]["timeout_seconds"])
    unread += more
    # HUD の人口をグラフの換算に使う
    own_pop = {}
    for i in range(n):
        if num["pop"][i] is not None:
            own_pop[int(game[i])] = num["pop"][i]
    palette = {p: conf["player_colors"][p] for p in players}
    for s in shots:
        img = np.asarray(Image.open(out / s["file"]).convert("RGB"))
        w = words[str(out / s["file"])]
        s["title"] = next((t for x, y, _, t in w if y < 110), None)
        plot = plots.get(s["file"])
        g = postgame.read_graph(np.asarray(Image.open(io.BytesIO(plot))), conf, palette) if plot else None
        if g and own in g[0] and len(g[0]) == len(players):
            order, share = g
            rows = popgraph.populations(share, game[-1], order.index(own), own_pop, conf["postgame"]["step_seconds"])
            graph = {"t": [r[0] for r in rows], "total": [r[1] for r in rows],
                     "pop": {p: [r[2][j] for r in rows] for j, p in enumerate(order)}, "file": s["file"]}
            s["title"] = "統計 タイムライン"
        else:
            table = postgame.read_table(img, w, conf, palette)
            if table:
                s["table"] = {"columns": table[1], "rows": table[2]}

    # 同じ画面を何度も開いていたら、最後に見た1枚だけを残す
    last_of = {s["title"]: s for s in shots if s["title"]}
    for s in shots:
        if s["title"] and last_of[s["title"]] is not s:
            (out / s["file"]).unlink()
    shots = [s for s in shots if not s["title"] or last_of[s["title"]] is s]
    quality["check"]["techs"] = count_techs(events, {i["key"]: i["kind"] for i in library.items}, conf["production"]["start_techs"])
    quality["check"]["techs_table"] = table_techs(shots, own)

    ev = make_events(conf, at, mt, n, fps, num, events, spans, board, contact, graph, homes, names, players, own, team, techs,
                     villager, library, shown, game)
    keys = {t["icon"] for f in frames if f for t in f} | {e["icon"] for e in events}
    data = {
        "version": VERSION, "id": out.name,
        "meta": {"title": raw["info"]["tags"].get("title", ""), "recorded": raw["info"]["tags"].get("creation_time"),
                 "file": raw["file"], "duration": raw["info"]["duration"], "game_end": at(n - 1), "own": own,
                 "first_video": (first + SAMPLE_AT) / fps, "sample_fps": fps},
        "players": [{"id": p, "name": names[p], "civ": named.get(p, ("", ""))[1], "team": team[p], "own": p == own,
                     "home": homes.get(p), "gone": at(board[p]["gone"]) if board[p]["gone"] is not None else None} for p in players],
        "game": [round(float(g), 2) for g in game],
        "series": num,
        "people": {"shown": shown, "fixed": [a for a, _ in fixed], "basis": [b for _, b in fixed]},
        "board": {p: {k: board[p][k] for k in ("score", "team", "age")} for p in players},
        "production": {"events": [dict(e, t=at(e["i"])) for e in events], "spans": [dict(s, start=at(s["start"]), end=at(s["end"])) for s in spans]},
        "graph": graph, "events": ev, "post": shots,
        "setup": setup, "start": start_values(raw["numbers"], first),
        "minimap": {"bytes": (out / "map.mp4").stat().st_size, "audio": media.has_audio(out / "map.mp4"), "size": conf["regions"]["minimap"][2:],
                    "crop": conf["regions"]["minimap"], "colors": conf["minimap"]["colors"], "corners": conf["minimap"]["corners"], "label": conf["minimap"]["home"]["label"]},
        "icons": sorted(k for k in keys if k), "quality": quality,
        "settings": conf["events"],
    }
    quality["ocr_unread"] = unread
    quality["score_seen"] = {p: score_seen(scores, p, board[p]["gone"]) for p in players}
    quality["unnamed"] = [p for p in players if p not in named]
    told = next((v for s in setup for k, v in s["fields"] if k == "プレイヤー" and v.isdigit()), None)
    quality["players"] = [len(players), int(told) if told else None]
    (out / "data.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return data


def make_events(conf, at, mt, n, fps, num, events, spans, board, contact, graph, homes, names, players, own, team, techs,
                villager, library, shown, game):
    """年表に並べる出来事。読み取った事実だけを書き、原因や評価は書かない。"""
    label = {i["key"]: i["name"] for i in library.items}
    ec = conf["events"]
    ages = {2: "道具の時代", 3: "青銅の時代", 4: "鉄の時代"}
    out = []
    add = lambda t, kind, text, **k: out.append(dict({"t": round(t, 1), "kind": kind, "text": text}, **k))
    for p in players:
        a = board[p]["age"]
        for i in range(1, n):
            if a[i] and a[i - 1] and a[i] > a[i - 1]:
                add(at(i), "age", f"{names[p]}が{ages.get(a[i], '次の時代')}に入った", player=p)
        if board[p]["gone"] is not None:
            add(at(board[p]["gone"]), "gone", f"{names[p]}が脱落した", player=p)
    for e in events:
        if e["icon"] in techs and e["kind"] == "done" and not any(
                i["key"] == e["icon"] and i["kind"] == "age" for i in library.items):
            add(at(e["i"]), "tech", f"研究が完了した", icon=e["icon"], player=own)
    for a, b, d in people.drops(list(zip([at(i) for i in range(n)], num["pop"])), ec["own_drop_window"], ec["own_drop_min"]):
        add(a, "loss", f"自分の人口が{d}減った", end=b, amount=d, player=own)
    if graph:
        for p in players:
            if p == own:
                continue
            for a, b, d in people.drops(list(zip(graph["t"], graph["pop"][p])), ec["other_drop_window"], ec["other_drop_min"]):
                add(a, "loss", f"{names[p]}の人口が約{d:.0f}減った", end=b, amount=round(d), player=p)
    for c in contact:
        who = [str(p) for p in sorted(c["players"], key=lambda p: -c["players"][p])]
        a = [names[p] for p in who if team[p] == team[own]]
        b = [names[p] for p in who if team[p] != team[own]]
        text = f"{'・'.join(a)} と {'・'.join(b)} が接触" if a and b else f"{'・'.join(a + b)} が接触"
        add(mt(c["start"]), "contact", f"{text}({place_name(c['x'], c['y'], homes, names)})", end=mt(c["end"]),
            x=c["x"], y=c["y"], players=who, amount=c["strength"], own=own in who,
            minor=c["strength"] < ec["contact_major"])
    capped = [num["pop"][i] is not None and num["cap"][i] is not None and num["pop"][i] >= num["cap"][i] for i in range(n)]
    for a, b in runs(capped):
        if at(b) - at(a) >= ec["villager_gap_seconds"]:
            add(at(a), "cap", f"人口が家の上限に達していた({at(b) - at(a):.0f}秒)", end=at(b), player=own)
    busy = [False] * n
    for s in spans:
        if s["icon"] in villager:
            for i in range(s["start"], min(n, s["end"])):
                busy[i] = True
    last_v = max([i for i in range(n) if busy[i]], default=0)
    for a, b in runs([not x for x in busy[:last_v]]):
        if at(b) - at(a) >= ec["villager_gap_seconds"]:
            add(at(a), "gap", f"町の人の生産が止まっていた({at(b) - at(a):.0f}秒)", end=at(b), player=own)
    return sorted(out, key=lambda e: e["t"])


def main(argv=None):
    ap = argparse.ArgumentParser(description="AoE DE の録画を解析する")
    ap.add_argument("video", help="録画のファイル。--reuse のときは試合の番号でもよい")
    ap.add_argument("--reuse", action="store_true", help="保存済みの読みを使い、動画の読み出しを省く")
    ap.add_argument("--remap", nargs="+", type=int, metavar="番号", help="--reuse のとき、この番号のプレイヤーの点をミニマップの動画から読み直す")
    ap.add_argument("--keep", action="store_true", help="解析が終わっても録画を消さない")
    ap.add_argument("--out", default=str(ROOT / "matches"))
    a = ap.parse_args(argv)
    conf = json.loads(CONFIG.read_text(encoding="utf-8"))
    saved = Path(a.out) / a.video if re.fullmatch(r"[0-9a-f]{10}", a.video) else None
    video = None if saved else Path(a.video).resolve()
    if saved and not (a.reuse and (saved / "readings.pkl.gz").exists()):
        ap.error("試合の番号を使えるのは、解析済みの試合に --reuse を付けたときだけです")
    out = saved or Path(a.out) / match_id(video)
    out.mkdir(parents=True, exist_ok=True)
    library = Library()
    cache = out / "readings.pkl.gz"
    t = time.time()
    say(f"解析: {video.name if video else a.video}")
    before = None
    held = discard.held(out)
    if a.reuse and cache.exists():
        if held and Path(held["video"]).is_file():      # 残してあった録画も、うまくいけば消す
            video, before = Path(held["video"]), tuple(held["stamp"])
        raw = extract.load(cache)
        if a.remap:
            say("  ミニマップの動画から点を読み直しています…")
            raw["labels"] = extract.relabel(raw, out / "map.mp4", conf, a.remap)
            extract.save(raw, cache)
    else:
        before = discard.stamp(video)
        raw = extract.run(video, conf, library, out, say)
        say("  設定画面と試合後の画面を集めています…")
        raw["stills"] = take_stills(raw, conf, video, out)
        library.save()
        extract.save(raw, cache)
    data = build(raw, conf, library, out)
    if video:
        (out / "source.json").write_text(json.dumps({"video": str(video)}, ensure_ascii=False), encoding="utf-8")
    c = data["quality"]["check"]
    print(f"完了({time.time() - t:.0f}秒)  出来事 {len(data['events'])}件  "
          f"生産の検算: 完成 {c['produced']} / 人口の増加 {c['pop_gain']}")
    if data["quality"]["ocr_unread"]:
        print("  文字認識を使えなかったため、名前や戦績表の一部が空いています。"
              "Mac が空いているときに --reuse を付けて解析し直すと埋まります。")
    fresh = [i for i in library.items if i["key"] in raw["new_icons"] and not i["verified"]]
    if fresh:
        nameless = sum(i["name"].startswith("未登録") for i in fresh)
        print(f"  初めて見る生産アイコンが {len(fresh)} 種ありました(うち名前の分からないもの {nameless} 種)。閲覧画面の「アイコン」で確かめて、直せます。")
    if a.keep:
        discard.release(out)
    elif before and conf["recording"]["delete_after_analysis"]:
        gone = discard.discard(video, before, out, conf["recording"], say, again=a.reuse)
        if not gone and data["quality"]["ocr_unread"]:
            say("  文字認識をやり直しています…")
            build(raw, conf, library, out)
            discard.discard(video, before, out, conf["recording"], say, again=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
