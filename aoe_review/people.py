"""町の人の人数の補正と、数列の後始末（純粋な計算）。"""


def fill_gaps(values):
    """前後が同じ値に挟まれた1コマの欠測を埋める。(埋めた列, 埋めた位置)

    1コマだけ違う値は直さない。倒された直後に1体完成したときなど、実際に起きるため。
    """
    out = list(values)
    filled = []
    for i in range(1, len(out) - 1):
        if out[i] is None and out[i - 1] is not None and out[i - 1] == out[i + 1]:
            out[i] = out[i - 1]
            filled.append(i)
    return out, filled


def restore_dropped_zero(values, least, jump):
    """末尾の 0 が落ちた5桁以上の値を戻す。(直した列, 直した位置)

    以前は数字の切り出しが狭く、10190 が 1019 と読まれていた。10倍すると直前の値とつながるものだけを直す。
    """
    out, fixed, last = list(values), [], None
    for i, v in enumerate(out):
        if v is None:
            continue
        if last is not None and v * 10 >= least and abs(v * 10 - last) <= jump:
            out[i] = v * 10
            fixed.append(i)
        last = out[i]
    return out, fixed


def corrected_civilians(shown, born, population, window, slack=2):
    """表示人数の合計から、表示に出ない町の人を補った人数を求める。

    あとの時刻 s に shown[s] 人が見えていて、その間に born 人しか生まれていないなら、
    時刻 t には少なくとも shown[s] - born 人がいたはず。この下限のうち最大のものを採る。
    戻った人数までしか補わず、同じ復帰を二重に数えることもない。

    shown: コマごとの表示人数の合計（None は欠測） born: コマごとの町の人の完成数
    slack: 完成と表示の更新のずれを見込むコマ数
    戻り値: [(補正後の人数, 根拠にしたコマ)]。補っていないコマの根拠は None。
    """
    n = len(shown)
    total = [0] * (n + 1)
    for i in range(n):
        total[i + 1] = total[i] + born[i]
    out = []
    for t in range(n):
        if shown[t] is None:
            out.append((None, None))
            continue
        best, src = shown[t], None
        start = total[max(0, t - slack + 1)]
        for s in range(t + 1, min(n, t + window + 1)):
            if shown[s] is None:
                continue
            v = shown[s] - (total[min(n, s + slack + 1)] - start)
            if v > best:
                best, src = v, s
        if src is not None and population[t] is not None:
            best = max(shown[t], min(best, population[t]))
            if best == shown[t]:
                src = None
        out.append((best, src))
    return out


def drops(series, window, minimum):
    """人口が短い間に大きく減った所。[(始まり, 終わり, 減った数)] を時刻順に返す。

    series: [(時刻, 値)]。window 以内に minimum 以上減った区間をつなげて1件にする。
    """
    pts = [(t, v) for t, v in series if v is not None]
    out = []
    i = 0
    while i < len(pts):
        t0, v0 = pts[i]
        low = None
        j = i + 1
        while j < len(pts) and pts[j][0] - t0 <= window:
            if v0 - pts[j][1] >= minimum and (low is None or pts[j][1] < pts[low][1]):
                low = j
            j += 1
        if low is None:
            i += 1
            continue
        # 減り始めの直前（最後に v0 以上だった所）から数える
        s = max(k for k in range(i, low) if pts[k][1] >= v0)
        while low + 1 < len(pts) and pts[low + 1][0] - pts[s][0] <= window and pts[low + 1][1] <= pts[low][1]:
            low += 1
        while pts[low - 1][1] == pts[low][1]:
            low -= 1
        if out and pts[s][0] - out[-1][1] <= window / 2:
            a, _, d = out[-1]
            out[-1] = (a, pts[low][0], d + pts[s][1] - pts[low][1])
        else:
            out.append((pts[s][0], pts[low][0], pts[s][1] - pts[low][1]))
        i = low
    return out
