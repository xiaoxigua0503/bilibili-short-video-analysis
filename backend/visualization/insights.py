"""Chart-local evidence; all summaries use the same values as their visual."""

import math


def number(value, compact=False):
    if value is None or not math.isfinite(float(value)):
        return "—"
    value = float(value)
    if compact and abs(value) >= 100000000:
        return f"{value / 100000000:,.2f}亿"
    if compact and abs(value) >= 10000:
        return f"{value / 10000:,.2f}万"
    return f"{value:,.0f}" if value.is_integer() else f"{value:,.2f}"


def insight(headline, observations=(), metrics=(), context=None):
    return {
        "headline": headline,
        "observations": list(observations),
        "metrics": [{"label": label, "value": str(value)} for label, value in metrics],
        "context": context,
    }


def series_insight(labels, values, measure, timeline=False):
    valid = [(str(k), float(v)) for k, v in zip(labels, values)
             if v is not None and math.isfinite(float(v))]
    if not valid:
        return insight("当前没有达到展示门槛的有效数值。", metrics=[("有效分组", "0")])
    highest = max(v for _, v in valid)
    peaks = [k for k, v in valid if v == highest]
    low = min(valid, key=lambda row: row[1])
    peak_label = peaks[0] + (f"等{len(peaks)}组" if len(peaks) > 1 else "")
    observations = []
    metrics = [("最高值", number(highest, True)), ("有效分组" if not timeline else "有效时点", str(len(valid)))]
    additive = measure in {"视频数", "账号数", "词频", "弹幕条数", "每视频平均已采弹幕", "平均贡献 / 百分点", "累计播放"}
    total = sum(v for _, v in valid)
    if highest == 0 and low[1] == 0:
        headline = f"图中所有分组的{measure}均为 0。"
    else:
        headline = f"图示组中，{peak_label}的{measure}最高，为 {number(highest, True)}。"
        if additive and total > 0:
            observations.append(f"最高单组占图中{measure}合计的 {highest / total * 100:.1f}%。")
            metrics.append(("最高单组占比", f"{highest / total * 100:.1f}%"))
        elif low[1] > 0 and highest > low[1]:
            observations.append(f"最高值为最低组（{low[0]}，{number(low[1], True)}）的 {highest / low[1]:.2f} 倍。")
    if timeline:
        nonzero = sum(v != 0 for _, v in valid)
        observations.append(f"覆盖 {valid[0][0]} 至 {valid[-1][0]}；{len(valid) - nonzero} 个时点为零，缺失指标保留断点。")
    return insight(headline, observations, metrics)
