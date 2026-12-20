"""Joined analytical views: one decision, several complementary measures.

Legacy descriptive tables remain available for audit/export. The visible charts
use explicit cohorts instead of asking readers to join unrelated rankings.
"""

import math

import numpy as np
import pandas as pd

from backend.analytics.game_context import SCOPE_LABELS
from backend.visualization.charts import PALETTE, bar, concentration
from backend.visualization.insights import number

SIZE_LABELS = ["<1千", "1千–1万", "1万–10万", "10万–100万", "≥100万"]
DURATION_LABELS = ["<1分钟", "1–3分钟", "3–5分钟", "5–10分钟"]
SAMPLE_CONTEXT = "基于当前筛选的已采视频；入样包含高播放筛选，不代表平台全量内容。"


def safe(value):
    return None if pd.isna(value) or not np.isfinite(value) else float(value)


def size_band(v):
    return pd.cut(v.followers, [0, 1000, 10000, 100000, 1000000, np.inf], right=False, labels=SIZE_LABELS).astype("string")


def duration_band(v):
    return pd.cut(v.duration, [0, 60, 180, 300, 600], right=False, labels=DURATION_LABELS).astype("string")


def plot(title, subtitle, *, height=470):
    chart = bar(title, [], [], subtitle=subtitle)
    chart.update(wide=True, height=height)
    chart.pop("legend", None)
    chart["option"].update(
        series=[], dataZoom=[],
        legend={"show": True, "top": 52, "left": 15, "right": 65, "type": "scroll"},
        grid={"left": 70, "right": 45, "top": 100, "bottom": 65, "containLabel": True},
        tooltip={"trigger": "axis", "confine": True},
        xAxis=[{"type": "category", "axisLabel": {"hideOverlap": True, "color": "#647588"}}],
        yAxis=[{"type": "value", "name": "", "splitLine": {"lineStyle": {"color": "#edf1f5"}}}],
    )
    return chart


def note(chart, headline, meaning, action, metrics, *, facts=(), context=SAMPLE_CONTEXT, highlights=None):
    chart["insight"] = {
        "headline": headline, "meaning": meaning, "action": action,
        "metrics": [{"label": k, "value": str(v)} for k, v in metrics],
        "observations": list(facts), "context": context,
    }
    chart["highlights"] = [{"label": k, "value": str(v)} for k, v in (highlights or metrics[:3])]
    return chart


def joint_groups(frame, field, min_creators):
    """Reach and action use exactly the same videos on the opportunity map."""
    frame = frame[frame.views.gt(0) & frame.save_share_coin_per_1000.notna() & frame[field].notna()].copy()
    rows = []
    for label, group in frame.groupby(field, observed=True):
        if str(label) in {"未知", "nan", "<NA>"}:
            continue
        n, creators = len(group), group.creator_id.nunique()
        if n < 10 or creators < min_creators:
            continue
        rows.append({
            "分组": str(label), "典型播放": float(group.views.median()),
            "收藏分享投币/千播放": float(group.save_share_coin_per_1000.median()),
            "视频数": n, "账号数": int(creators),
            "典型视频年龄/天": safe(group.age_days.median()),
            "典型账号粉丝": safe(group.followers.median()),
            "参考强度": "较多样本" if n >= 30 and creators >= 5 else "小样本候选",
        })
    return rows


def opportunity(frame, field="game", min_creators=3):
    rows = joint_groups(frame, field, min_creators)
    if not rows:
        return None
    xmid = float(np.median([r["典型播放"] for r in rows]))
    ymid = float(np.median([r["收藏分享投币/千播放"] for r in rows]))
    c = plot("内容机会地图：覆盖与行动一起选", "横轴=典型播放（对数），纵轴=收藏+分享+投币/千播放；气泡大小=共同有效视频数；虚线=入图分组中间水平", height=510)
    opt = c["option"]
    opt["xAxis"] = [{"type": "log", "logBase": 10, "name": "典型播放 · 对数刻度", "scale": True, "min": 10 ** math.floor(math.log10(min(r["典型播放"] for r in rows))), "axisLabel": {"hideOverlap": True}}]
    opt["yAxis"] = [{"type": "value", "name": "收藏 + 分享 + 投币 / 千次播放", "scale": True, "splitLine": {"lineStyle": {"color": "#edf1f5"}}}]
    opt["tooltip"] = {"trigger": "item", "confine": True}
    quadrants = ["高覆盖 · 高行动", "高覆盖 · 低行动", "低覆盖 · 高行动", "低覆盖 · 低行动"]
    no_actions = max(r["收藏分享投币/千播放"] for r in rows) == 0
    if no_actions:
        quadrants = ["较高覆盖 · 暂无行动", "较高覆盖 · 暂无行动", "较低覆盖 · 暂无行动", "较低覆盖 · 暂无行动"]
    colors = [PALETTE[1], PALETTE[0], PALETTE[2], "#a5afb9"]
    broad = [r for r in rows if r["参考强度"] == "较多样本"]
    leaders = set()
    for metric in ["典型播放", "收藏分享投币/千播放"]:
        leaders.update(r["分组"] for r in sorted(broad or rows, key=lambda r: (-r[metric], r["分组"]))[:2])
    maxn = max(r["视频数"] for r in rows)
    for index, name in enumerate(quadrants):
        points = []
        for r in rows:
            quadrant = (0 if r["典型播放"] >= xmid else 2) + (0 if r["收藏分享投币/千播放"] >= ymid else 1)
            r["定位"] = quadrants[quadrant]
            if quadrant != index:
                continue
            points.append({"name": r["分组"], "value": [r["典型播放"], r["收藏分享投币/千播放"], r["视频数"], r["账号数"], r["典型视频年龄/天"], r["典型账号粉丝"]],
                "symbolSize": round(10 + 30 * math.sqrt(r["视频数"] / maxn), 1),
                "label": {"show": r["分组"] in leaders, "formatter": "{b}", "position": "top", "fontSize": 11},
                "itemStyle": {"opacity": .82, "borderWidth": 2 if r["参考强度"] == "较多样本" else 0, "borderColor": "white"}})
        opt["series"].append({"type": "scatter", "name": name, "data": points, "itemStyle": {"color": colors[index]}, "labelLayout": {"hideOverlap": True},
            "dimensions": ["典型播放", "收藏分享投币/千播放", "共同有效视频", "账号数", "典型视频年龄/天", "典型账号粉丝"], "encode": {"x": 0, "y": 1, "tooltip": [0, 1, 2, 3, 4, 5]}, "emphasis": {"focus": "self"}})
    opt["series"][0]["markLine"] = {"silent": True, "symbol": "none", "label": {"show": False}, "lineStyle": {"color": "#95a2ad", "type": "dashed"}, "data": [{"xAxis": xmid}, {"yAxis": ymid}]}
    reach = max(broad or rows, key=lambda r: (r["典型播放"], r["分组"]))
    actions = max(broad or rows, key=lambda r: (r["收藏分享投币/千播放"], r["分组"]))
    headline = f"扩大覆盖看 {reach['分组']}；促成收藏分享投币看 {actions['分组']}。" if reach != actions else f"{reach['分组']} 同时领先覆盖与收藏分享投币，值得优先复测。"
    if not broad:
        headline = "先把这些方向作为小样本候选，补足作品后再分配资源。"
    if len(rows) == 1:
        headline = f"当前仅 {rows[0]['分组']} 达到共同指标门槛，先拆分内容形式再比较。"
    if no_actions:
        headline = "当前收藏分享投币均为零，先核对行动指标再选择方向。"
    c["data"] = rows
    if no_actions:
        return note(c, headline, "覆盖表现仍可对照，但当前各方向都没有已记录的收藏、分享或投币事件，不能区分谁更能带来这些行动。", "先核对字段与采集范围，再补充有目标行为的作品；不按零值强行选出行动优胜方向。", [("可比较方向", len(rows)), ("行动信号", "全部为零")])
    same_actions = len({r["收藏分享投币/千播放"] for r in rows}) == 1
    if len(rows) > 1 and same_actions:
        headline = f"扩大覆盖可先复盘 {reach['分组']}；行动密度尚未拉开差距。"
        if len({r["典型播放"] for r in rows}) == 1:
            headline = "当前各方向的典型覆盖与行动密度相同，先补充内容形式对照。"
    return note(c, headline,
        f"{reach['分组']} 的典型播放为 {number(reach['典型播放'], True)}；{actions['分组']} 每千次播放对应 {actions['收藏分享投币/千播放']:.1f} 次收藏、分享或投币。高覆盖与行动密度是两种目标，播放排名不能替代行动表现。",
        "覆盖任务先测试右侧方向；需要内容被保存、传播或支持时先测试上方方向。进一步检查账号体量和视频年龄，再决定加码。",
        [("可比较方向", len(rows)), ("较多样本方向", len(broad)), ("行动参考 · 视频 / 账号", f"{actions['视频数']} / {actions['账号数']}")],
        facts=[f"分界：典型播放 {xmid:,.0f}；收藏分享投币每千播放 {ymid:.2f}。", "每个点至少10条共同有效视频；游戏至少3个账号。较多样本候选≥30条、≥5账号，标注优先从这些方向中选择。"],
        context=SAMPLE_CONTEXT + " 两个坐标来自相同视频。收藏分享投币是事件数，可能由同一人重复产生；不代表付费转化。坐标为各视频指标的组内中位数。",
        highlights=[("覆盖参考", reach["分组"]), ("行动参考", "暂无可区分信号" if no_actions else actions["分组"]), ("一起看", f"{len(rows)} 个方向")])


def matched_reach(frame, field="game"):
    """Leave the target group out of every reference pool; no missing-value bins.

    Matching is descriptive standardization, not a causal adjustment. Ratios
    compare each video's views with the median of other groups in its stratum.
    """
    f = frame[frame.views.ge(0) & frame[field].notna()].copy()
    f["粉丝档"] = size_band(f)
    f["年龄档"] = pd.cut(f.age_days, [0, 90, 365, np.inf], labels=["<90天", "90–365天", "≥365天"], right=False).astype("string")
    keys = ["粉丝档", "年龄档"]
    if field in {"creator_size", "creator", "duration_group"}:
        f["同游戏"] = f.game.where(f.game.notna() & ~f.game.isin(SCOPE_LABELS))
        keys = ["同游戏", "年龄档"] + ([] if field == "creator_size" else ["粉丝档"])
    f = f.dropna(subset=keys)
    f = f[~f[field].astype(str).isin(["未知", "nan", "<NA>"])]
    chunks = []
    for _, stratum in f.groupby(keys, observed=True):
        for label, target in stratum.groupby(field, observed=True):
            peers = stratum[stratum[field] != label]
            if len(peers) < 10 or peers.creator_id.nunique() < 3 or peers.views.median() <= 0:
                continue
            target = target.copy()
            target["相对同条件播放"] = target.views / peers.views.median()
            target["参照播放"] = peers.views.median()
            chunks.append(target)
    rows = []
    eligible = frame[frame.views.ge(0) & frame[field].notna()]
    if chunks:
        matched = pd.concat(chunks)
        for label, group in matched.groupby(field, observed=True):
            original = eligible[eligible[field] == label]
            n, creators = len(group), group.creator_id.nunique()
            rows.append({"分组": str(label), "可匹配视频": n, "账号数": int(creators), "原有有效视频": len(original), "匹配覆盖 %": n / len(original) * 100,
                "同条件播放倍数": float(group["相对同条件播放"].median()), "偏弱作品倍数": float(group["相对同条件播放"].quantile(.25)),
                "较好作品倍数": float(group["相对同条件播放"].quantile(.75)),
                "高于参照作品 %": float(group["相对同条件播放"].gt(1).mean() * 100),
                "可展示": n >= 10 and creators >= (3 if field == "game" else 1) and n / len(original) >= .5})
    return rows, keys


def peer_view(frame, field="game"):
    rows, keys = matched_reach(frame, field)
    valid = sorted([r for r in rows if r["可展示"]], key=lambda r: (-r["同条件播放倍数"], r["分组"]))[:15]
    if not valid:
        return None, rows
    c = plot("再看同条件：领先是否仍然存在？", "排除本组后，与同粉丝档/视频年龄的其他内容比较；点=典型作品，横线=中间一半作品；1倍=参照水平", height=max(450, 180 + len(valid) * 31))
    opt = c["option"]
    opt["xAxis"] = [{"type": "value", "name": "相对同条件作品的播放倍数", "min": 0}]
    opt["yAxis"] = [{"type": "category", "inverse": True, "data": [r["分组"] for r in valid], "axisLabel": {"width": 135, "overflow": "truncate"}}]
    # Stacked transparent offset + interval, with median point over the interval.
    opt["series"] = [
        {"type": "bar", "name": "区间起点", "stack": "range", "data": [r["偏弱作品倍数"] for r in valid], "itemStyle": {"color": "transparent"}, "tooltip": {"show": False}, "silent": True},
        {"type": "bar", "name": "中间一半作品", "stack": "range", "barWidth": 7, "data": [r["较好作品倍数"] - r["偏弱作品倍数"] for r in valid], "itemStyle": {"color": "#b8cadb"}, "tooltip": {"show": False}, "silent": True},
        {"type": "scatter", "name": "典型作品", "symbolSize": 13, "data": [{"name": r["分组"], "value": [r["同条件播放倍数"], r["分组"], r["偏弱作品倍数"], r["较好作品倍数"], r["可匹配视频"], r["账号数"], round(r["匹配覆盖 %"], 1)], "itemStyle": {"color": PALETTE[1] if r["偏弱作品倍数"] > 1 else PALETTE[0]}} for r in valid],
            "dimensions": ["典型播放倍数", "分组", "偏弱作品倍数", "较好作品倍数", "可匹配视频", "账号数", "匹配覆盖 %"], "encode": {"x": 0, "y": 1, "tooltip": [0, 2, 3, 4, 5, 6]},
            "markLine": {"silent": True, "symbol": "none", "data": [{"xAxis": 1}], "label": {"formatter": "同条件 1倍"}, "lineStyle": {"color": "#9a764d", "type": "dashed"}}},
    ]
    opt["legend"]["data"] = ["中间一半作品", "典型作品"]
    opt["tooltip"]["trigger"] = "item"
    c["data"] = rows
    best = valid[0]
    steadier = [r for r in valid if r["偏弱作品倍数"] > 1 and r["可匹配视频"] >= 30 and r["账号数"] >= 5]
    pick = steadier[0] if steadier else best
    wording = "连表现偏弱的四分之一边界也高于同条件参照" if steadier else "典型播放表现可以进入复测，但尚不能当作稳定优势"
    actual_keys = "、".join(keys)
    original = joint_groups(frame, field, 3 if field == "game" else 1)
    original = [r for r in original if r["参考强度"] == "较多样本"] or original
    raw_leader = max(original, key=lambda r: (r["典型播放"], r["分组"]), default=None)
    raw_reference = next((r for r in rows if raw_leader and r["分组"] == raw_leader["分组"] and r["可展示"]), None)
    contrast = f"原始覆盖领先的 {raw_reference['分组']}，同条件典型播放为参照的 {raw_reference['同条件播放倍数']:.2f} 倍。" if raw_reference and raw_reference['分组'] != pick['分组'] else ""
    opt["title"][0]["subtext"] = f"按{actual_keys}配对；排除本组，参照池≥10条/3账号；点=典型值，横线=中间一半；最多展示15组"
    return note(c, f"{pick['分组']} 更值得测试可重复的覆盖优势。" if steadier else f"{pick['分组']} 可以复测，持续优势还需更多作品验证。",
        contrast + f"{pick['分组']} 则有 {pick['高于参照作品 %']:.0f}% 的可匹配作品高于各自参照，典型播放为参照的 {pick['同条件播放倍数']:.2f} 倍。该组匹配覆盖 {pick['匹配覆盖 %']:.0f}%，仅对这部分作品成立。",
        "把机会地图中符合业务目标、这里又有较稳定优势的方向放进下一轮内容测试；补看相同题材和包装，避免直接把全量预算给原始播放最高的组。",
        [("典型相对播放", f"{pick['同条件播放倍数']:.2f} 倍"), ("偏弱作品边界", f"{pick['偏弱作品倍数']:.2f} 倍"), ("匹配覆盖", f"{pick['匹配覆盖 %']:.0f}%")],
        facts=[f"匹配维度：{actual_keys}。每条视频除以所在参照池播放中位数，再对组内取中位数。", f"候选依据：{wording}。", "至少10条匹配视频，覆盖原组有效视频≥50%；游戏组≥3账号。未匹配作品保留明细，不填零。"],
        highlights=[("优先复测方向", pick["分组"]), ("高于参照的作品", f"{pick['高于参照作品 %']:.0f}%"), ("匹配覆盖", f"{pick['匹配覆盖 %']:.0f}%")],
        context=SAMPLE_CONTEXT + " 粉丝数为当前快照，年龄分档较粗，内容与采集选择仍可能不同；这是描述性参照，不能解释为题材带来的净增量。"), rows


def profile(frame, groups, labels, title, question):
    f = frame.copy()
    f["分档"] = groups
    reference = f[f.views.gt(0) & f.save_share_coin_per_1000.notna() & f["分档"].notna()]
    if reference.empty:
        return None
    rows = []
    for label, g in reference.groupby("分档", observed=True):
        rows.append({"分组": str(label), "典型播放": float(g.views.median()), "收藏分享投币/千播放": float(g.save_share_coin_per_1000.median()), "视频数": len(g), "账号数": int(g.creator_id.nunique())})
    order = {s: i for i, s in enumerate(labels)}
    rows.sort(key=lambda r: order.get(r["分组"], 99))
    reach, action = reference.views.median(), reference.save_share_coin_per_1000.median()
    for row in rows:
        row["播放相对样本"] = row["典型播放"] / reach if reach > 0 and row["视频数"] >= 10 else None
        row["行动相对样本"] = row["收藏分享投币/千播放"] / action if action > 0 and row["视频数"] >= 10 else None
    c = plot(title, "两幅对齐看同一档位：播放用对数刻度展开差距，行动用实际每千播放次数；虚线=当前样本基线；每档两项共用有效视频，不足10条留空", height=430)
    c["mobileHeight"] = 550
    opt = c["option"]
    opt["grid"] = [{"left": 18, "right": "54%", "top": 100, "bottom": 60, "containLabel": True}, {"left": "53%", "right": 45, "top": 100, "bottom": 60, "containLabel": True}]
    opt["xAxis"] = [{"type": "log", "name": "典型播放 · 对数刻度", "nameLocation": "middle", "nameGap": 32, "gridIndex": 0}, {"type": "value", "name": "收藏分享投币 / 千播放", "nameLocation": "middle", "nameGap": 32, "gridIndex": 1}]
    opt["yAxis"] = [{"type": "category", "inverse": True, "gridIndex": i, "data": [f"{r['分组']}\n{r['视频数']}条 / {r['账号数']}账号" if i == 0 else r['分组'] for r in rows], "axisLabel": {"fontSize": 11}} for i in range(2)]
    opt["series"] = [{"type": "bar", "name": name, "xAxisIndex": i, "yAxisIndex": i,
        "data": [{"value": r[key] if r["视频数"] >= 10 else None, "label": {"show": True, "position": "right", "fontSize": 10, "formatter": number(r[key], True) if i == 0 else f"{r[key]:.1f}"}} for r in rows],
        "itemStyle": {"color": color}, "barMaxWidth": 25,
        "markLine": {"symbol": "none", "silent": True, "label": {"show": False}, "data": [{"xAxis": baseline}] if baseline > 0 else []}}
        for i, (name, key, color, baseline) in enumerate([("典型播放", "典型播放", PALETTE[0], reach), ("收藏分享投币密度", "收藏分享投币/千播放", PALETTE[1], action)])]
    spread = max(r["典型播放"] for r in rows) / min(r["典型播放"] for r in rows)
    if spread > 20:
        # Points, rather than bar lengths, avoid suggesting a linear magnitude
        # comparison on a logarithmic axis.
        opt["xAxis"][0]["min"] = 10 ** math.floor(math.log10(min(r["典型播放"] for r in rows)))
        series = opt["series"][0]
        series.update(type="scatter", symbolSize=15, dimensions=["典型播放", "分档"], encode={"x": 0, "y": 1, "tooltip": [0]})
        for index, point in enumerate(series["data"]):
            point["value"] = [point["value"], opt["yAxis"][0]["data"][index]]
    else:
        opt["xAxis"][0].update(type="value", name="典型播放")
        opt["title"][0]["subtext"] = "两幅对齐看同一档位：左为典型播放，右为收藏分享投币/千播放；虚线=当前样本基线；每档两项共用有效视频，不足10条留空"
    opt["media"] = [{"query": {"maxWidth": 500}, "option": {
        "grid": [{"left": 8, "right": 48, "top": 65, "height": "34%", "containLabel": True}, {"left": 8, "right": 48, "top": "58%", "bottom": 55, "containLabel": True}],
        "xAxis": [{"name": opt["xAxis"][0]["name"], "axisLabel": {"fontSize": 9, "hideOverlap": True}}, {"name": "收藏分享投币 / 千播放", "axisLabel": {"fontSize": 9}}],
        "yAxis": [{"axisLabel": {"fontSize": 9}}, {"axisLabel": {"fontSize": 9}}],
    }}]
    c["data"] = rows
    valid = [r for r in rows if r["播放相对样本"] is not None]
    if not valid:
        return note(c, "仅供个案复盘，当前不足以选定制作策略。", f"{question}需要同档至少10条有效视频；当前只保留档位与数据明细。", "补齐相近题材和账号的作品后，再比较覆盖与行动表现。", [("有效视频", len(reference)), ("可比较档位", 0)])
    r = max(valid, key=lambda r: r["播放相对样本"])
    a = max(valid, key=lambda r: r["行动相对样本"] if r["行动相对样本"] is not None else -1)
    if action == 0:
        return note(c, "能比较覆盖，但行动基线为零，暂不使用相对倍数选方向。", f"{r['分组']} 的播放相对样本为 {r['播放相对样本']:.2f} 倍；收藏分享投币保留右图实际次数，不生成相对零基线的倍数。", "先核对互动字段与内容场景，再用非零有效数据检验行动目标。", [("覆盖参考", r["分组"]), ("行动基线", "0 次 / 千播放"), ("有效视频", len(reference))])
    if len(valid) == 1:
        return note(c, "当前只有一个档位达到门槛，先补充可比内容。", f"{r['分组']} 有 {r['视频数']} 条共同有效视频，典型播放 {number(r['典型播放'], True)}，收藏分享投币每千播放 {r['收藏分享投币/千播放']:.1f} 次。其他档位尚不足以支撑优劣比较。", "先保留该档位的制作经验，同时补充相近游戏与账号的其他档位作品，再判断是否需要调整策略。", [("可比较档位", 1), ("共同有效视频", len(reference))])
    headline = f"{r['分组']} 更偏覆盖；行动表现要同时对照 {a['分组']}。"
    if r == a:
        headline = f"{r['分组']} 同时具备覆盖与行动优势，值得同条件复测。"
        if r["行动相对样本"] is not None and r["播放相对样本"] > r["行动相对样本"] * 2:
            headline = f"{r['分组']} 的覆盖优势远大于行动密度优势，两个目标分开验收。"
    return note(c, headline,
        f"{r['分组']} 的典型播放为样本基线 {r['播放相对样本']:.2f} 倍；{a['分组']} 的收藏分享投币密度为 " + (f"{a['行动相对样本']:.2f} 倍。" if a['行动相对样本'] is not None else "零基线，无法计算倍数。") + "把同一档位的两项表现对照，区分覆盖优势是否也伴随更密集的行动。",
        "用相近游戏和账号的多条作品复测，同时验收播放和收藏分享投币；分档差异用于提出测试方向，不能直接认定是" + question.replace("选择", "").replace("比较", "") + "造成的。",
        [("覆盖候选", r["分组"]), ("行动候选", a["分组"]), ("共同有效视频", len(reference))],
        facts=[f"播放基线 {reach:,.0f}；收藏分享投币密度基线 {action:.2f}/千播放。未分档或指标缺失作品不参与基线。"],
        context=SAMPLE_CONTEXT + " 同档两项表现共用视频；各指标先按视频计算，再取中位数。")


def creator_consistency(frame):
    rows = []
    for creator, g in frame[frame.views.ge(0)].groupby("creator_id"):
        if len(g) < 5 or g.views.sum() <= 0:
            continue
        rows.append({"账号ID": str(creator), "账号": str(g.name.iloc[0]) if pd.notna(g.name.iloc[0]) else str(creator),
            "典型播放": float(g.views.median()), "最高单条播放贡献 %": float(g.views.max() / g.views.sum() * 100),
            "视频数": len(g), "样本累计播放": float(g.views.sum()), "偏弱作品播放": float(g.views.quantile(.25))})
    if not rows:
        return None
    c = plot("创作者筛选：典型覆盖 × 单条依赖", "横轴=典型播放（对数），纵轴=最高单条占样本播放%；右下方兼顾覆盖与较低单条依赖；气泡大小=有效视频数；每账号≥5条", height=510)
    opt = c["option"]
    positive = [r for r in rows if r["典型播放"] > 0]
    # Zero-median creators remain in data, not silently moved onto a log axis.
    if not positive:
        return None
    split = float(np.median([r["最高单条播放贡献 %"] for r in positive]))
    xmid = float(np.median([r["典型播放"] for r in positive]))
    candidates = [r for r in positive if r["最高单条播放贡献 %"] <= split and r["视频数"] >= 10]
    picks = sorted(candidates, key=lambda r: (-r["典型播放"], r["账号ID"]))[:3]
    named = {r["账号ID"] for r in picks}
    opt["xAxis"] = [{"type": "log", "name": "典型播放 · 对数刻度", "scale": True}]
    opt["yAxis"] = [{"type": "value", "name": "最高单条占样本播放 / %", "min": 0, "max": 100}]
    opt["tooltip"]["trigger"] = "item"
    opt["series"] = [{"type": "scatter", "name": "创作者样本", "labelLayout": {"hideOverlap": True},
        "dimensions": ["典型播放", "最高单条贡献 %", "有效视频数", "偏弱作品播放", "账号ID"], "encode": {"x": 0, "y": 1, "tooltip": [0, 1, 2, 3, 4]},
        "data": [{"name": r["账号"], "value": [r["典型播放"], r["最高单条播放贡献 %"], r["视频数"], r["偏弱作品播放"], r["账号ID"]],
            "symbolSize": 5 + 9 * math.sqrt(r["视频数"] / max(s["视频数"] for s in positive)),
            "label": {"show": r["账号ID"] in named, "formatter": "{b}", "position": "top", "fontSize": 11},
            "itemStyle": {"color": PALETTE[1] if r["最高单条播放贡献 %"] <= split else PALETTE[2], "opacity": .55}} for r in positive],
        "markLine": {"symbol": "none", "silent": True, "label": {"show": False}, "data": [{"xAxis": xmid}, {"yAxis": split}], "lineStyle": {"type": "dashed", "color": "#99a8b6"}}}]
    base = opt["series"][0]
    opt["series"] = [
        {**base, "name": "较低单条依赖", "itemStyle": {"color": PALETTE[1]}, "data": [p for p in base["data"] if p["value"][1] <= split]},
        {**{k: value for k, value in base.items() if k != "markLine"}, "name": "较高单条依赖", "itemStyle": {"color": PALETTE[2]}, "data": [p for p in base["data"] if p["value"][1] > split]},
    ]
    c["data"] = rows
    best = picks[0] if picks else max(positive, key=lambda r: r["典型播放"])
    return note(c, f"寻找可重复的覆盖，先复盘 {best['账号']} 的多条作品。" if picks else "现有账号样本尚不足以筛选持续覆盖的参考对象。",
        f"{best['账号']} 在 {best['视频数']} 条已采作品中的典型播放为 {number(best['典型播放'], True)}，最高一条贡献 {best['最高单条播放贡献 %']:.1f}% 的样本播放。右下方账号同时兼顾典型覆盖与较低的单条依赖。",
        "从右下方挑选样本数相近的账号，复盘多条作品的选题与执行；高覆盖但单条依赖较高的账号，先复盘爆款个案。需要合作时，再核对账号定位、受众与合作条件。",
        [("候选账号", best["账号"]), ("典型覆盖", number(best["典型播放"], True)), ("最高单条贡献", f"{best['最高单条播放贡献 %']:.1f}%")],
        facts=[f"图中 {len(positive)} 个账号；低依赖分界为账号样本中间水平 {split:.1f}%。", "优先标注至少10条且单条占比不高于分界的账号；样本条数不同会影响单条占比。零播放中位数保留明细，不放入对数坐标。"],
        context=SAMPLE_CONTEXT + " 单条依赖低不等于所有作品稳定，也不代表商业履约。比较样本数接近的账号，并查阅偏弱作品表现。")


def reach_action_mix(frame):
    from backend.analytics.service import INTERACTIONS, METRICS

    f = frame[frame.views.gt(0) & frame[INTERACTIONS].notna().all(axis=1)].copy()
    if f.empty:
        return None
    # Cut by actual quantile values; tied values never get arbitrarily separated.
    bounds = sorted(set([float(f.views.quantile(q)) for q in [.25, .5, .75]]))
    f["覆盖档"] = pd.cut(f.views, [-np.inf, *bounds, np.inf], include_lowest=True)
    rows = []
    for _, g in f.groupby("覆盖档", observed=True):
        rates = {METRICS[k]: float(g[f"{k}_per_1000"].mean()) for k in INTERACTIONS}
        rows.append({"覆盖档": f"{g.views.min():,.0f}–{g.views.max():,.0f}", "视频数": len(g), "账号数": int(g.creator_id.nunique()),
            "典型播放": float(g.views.median()), "收藏分享投币/千播放": sum(rates[METRICS[k]] for k in ["favorites", "shares", "coins"]), **rates})
    c = plot("更大覆盖，有没有带来更密集的行动？", "按播放四分位分档；柱高=每千播放事件次数的每视频平均值；同一批完整指标视频；不足10条的档位留空")
    opt = c["option"]
    opt["xAxis"][0]["data"] = [f"{i+1}档 · {number(r['典型播放'], True)}播放\n{r['视频数']}条 / {r['账号数']}账号" for i, r in enumerate(rows)]
    opt["yAxis"][0]["name"] = "各项事件 / 千次播放"
    opt["series"] = [{"type": "bar", "stack": "events", "barMaxWidth": 65, "name": METRICS[k], "data": [r[METRICS[k]] if r["视频数"] >= 10 else None for r in rows], "itemStyle": {"color": PALETTE[i]}} for i, k in enumerate(INTERACTIONS)]
    c["data"] = rows
    eligible = [r for r in rows if r["视频数"] >= 10]
    c["dataScope"] = f"来源：视频详情中的平台累计互动计数，{len(f):,} / {len(frame):,}条视频六项完整。纵轴为各视频每千播放事件数的平均值，不是已存评论/弹幕文本条数，也不是汇总事件数。"
    c["dataScope"] += f" 本组平台累计：评论{int(f.comments.sum()):,}次、弹幕{int(f.danmaku.sum()):,}次；全组逐视频平均密度分别为{f.comments_per_1000.mean():.2f}、{f.danmaku_per_1000.mean():.2f}次/千播放。总量更多不要求逐视频平均密度也更高。"
    if len(eligible) < 2:
        return note(c, "仅供个案复盘，尚不能判断覆盖扩大后的行动表现。", "需要至少两个覆盖档位各有10条完整互动指标视频，才能比较行动构成。", "补齐各覆盖档的作品，再检查播放增长是否伴随收藏、分享和投币。", [("完整指标视频", len(f)), ("可比较覆盖档", len(eligible))])
    low, high = eligible[0], eligible[-1]
    a, b = low["收藏分享投币/千播放"], high["收藏分享投币/千播放"]
    change = (b / a - 1) * 100 if a > 0 else None
    conclusion = "高覆盖作品的收藏分享投币密度更强，可同时验收传播与行动。" if b > a else "扩大播放覆盖后，收藏分享投币密度没有同步提高。"
    return note(c, conclusion,
        f"最低可比覆盖档每千播放约 {a:.1f} 次收藏分享投币，最高档约 {b:.1f} 次。" + (f"两者相差 {abs(change):.0f}%。" if change is not None else "低档为零，无法计算相对增幅。") + "柱内颜色进一步区分点赞、评论弹幕与收藏分享投币，避免把所有互动当作同一种收益。",
        "为覆盖任务和行动任务分别设置验收项；复盘高覆盖且行动密度也高的作品，确认是内容价值、传播机制还是题材差异后再复用。",
        [("低覆盖档 · 行动/千播放", f"{a:.1f}"), ("高覆盖档 · 行动/千播放", f"{b:.1f}"), ("共同完整指标视频", len(f))],
        context=SAMPLE_CONTEXT + " 这里使用组内每视频事件率的平均值，以便六项相加；不把组内中位数相加。不是独立观众比例或观看转化率。")


def monthly_view(frame, result):
    rows = result["tables"].get("发布月份队列", [])
    if not rows:
        return None
    c = plot("发布队列复盘：表现变化还是样本变了？", "上下对齐同一发布月份：上方看当前典型播放，下方看作品数和账号数；样本不足的表现留空", height=570)
    opt = c["option"]
    labels = [r["month"] for r in rows]
    data = [{"发布月": r["month"], "视频数": r["videos"], "账号数": r["creators"], "播放有效n": r["views_n"], "播放中位数": r["median_views"] if r["views_n"] >= 10 else None} for r in rows]
    opt["grid"] = [{"left": 60, "right": 30, "top": 110, "height": "42%", "containLabel": True}, {"left": 60, "right": 30, "top": "69%", "bottom": 50, "containLabel": True}]
    opt["xAxis"] = [{"type": "category", "data": labels, "gridIndex": i, "axisLabel": {"show": i == 1, "hideOverlap": True, "fontSize": 10}} for i in range(2)]
    opt["yAxis"] = [{"type": "value", "gridIndex": 0, "name": "当前典型播放"}, {"type": "value", "gridIndex": 1, "name": "样本数量"}]
    opt["axisPointer"] = {"link": [{"xAxisIndex": "all"}]}
    opt["series"] = [
        {"type": "line", "name": "典型播放", "data": [r["播放中位数"] for r in data], "connectNulls": False, "showSymbol": False, "itemStyle": {"color": PALETTE[0]}},
        {"type": "bar", "name": "视频数", "data": [r["视频数"] for r in data], "xAxisIndex": 1, "yAxisIndex": 1, "itemStyle": {"color": "#b8cadb"}},
        {"type": "line", "name": "账号数", "data": [r["账号数"] for r in data], "xAxisIndex": 1, "yAxisIndex": 1, "showSymbol": False, "itemStyle": {"color": PALETTE[1]}},
    ]
    opt["media"] = [{"query": {"maxWidth": 500}, "option": {"grid": [{"left": 8, "right": 12, "top": 100, "height": "42%", "containLabel": True}, {"left": 8, "right": 12, "top": "69%", "bottom": 45, "containLabel": True}], "yAxis": [{"name": "播放"}, {"name": "数量"}]}}]
    c["data"] = data
    eligible = [r for r in data if r["播放中位数"] is not None]
    if not eligible:
        return note(c, "仅供个案复盘，当前月份还不足以比较内容表现。", "月份作品数与账号数可核对，但各月有效播放样本不足10条，表现线保留空白。", "先补齐月份覆盖，再在相近视频年龄和账号规模下复盘。", [("可比较月份", 0), ("发布月份", len(rows))])
    peak = max(eligible, key=lambda r: r["播放中位数"])
    return note(c, f"{peak['发布月']} 的高表现值得复盘，先核对当月内容与账号构成。",
        f"该月典型播放为 {number(peak['播放中位数'], True)}，来自 {peak['视频数']} 条视频、{peak['账号数']} 个账号。把表现线与下方样本量一起看，可以发现峰值是否同时伴随账号或作品覆盖变化。",
        "逐条复盘表现突出的月份，再与相近视频年龄、相近账号规模的内容对照；把可复用的选题做下一轮测试，不直接把月份峰值当作市场增长或最佳发布时间。",
        [("复盘月份", peak["发布月"]), ("典型覆盖", number(peak["播放中位数"], True)), ("当月作品 / 账号", f"{peak['视频数']} / {peak['账号数']}")],
        context=SAMPLE_CONTEXT + " 发布月份队列的当前累计播放，不是连续播放增长；不同月份的视频拥有不同累积时间。")


def text_views(result):
    views = []
    terms = result["tables"].get("分来源词频", [])
    if terms:
        labels = list(dict.fromkeys(r["词语"] for r in terms))
        normalized = result.get("text_metric") == "per_1000"
        metric = "每千条文本出现次数" if normalized else "频次"
        unit = "每千条已采文本的词语出现次数" if normalized else "词语实际出现次数 / 次"
        c = plot("观众在说什么：评论与弹幕分开对照", ("当前显示每千条文本出现次数，各来源使用自己的文本数作分母；不是总条数" if normalized else "当前显示原始词语出现次数，不除以文本数；可切换到每千条文本比较密度") + "；每个来源取前6词后合并去重", height=max(440, 180 + len(labels) * 29))
        opt = c["option"]
        opt["xAxis"] = [{"type": "value", "name": unit}]
        opt["yAxis"] = [{"type": "category", "inverse": True, "data": labels}]
        sources = list(dict.fromkeys(r["来源"] for r in terms))
        if len(sources) == 1:
            c["title"] = f"观众在说什么：{sources[0]}的话题线索"
            opt["title"][0]["text"] = c["title"]
        for i, source in enumerate(sources):
            lookup = {r["词语"]: r for r in terms if r["来源"] == source}
            opt["series"].append({"type": "bar", "name": source,
                "data": [[lookup[word][metric], word, lookup[word]["频次"], lookup[word]["来源文本数"], lookup[word]["每千条文本出现次数"]] for word in labels],
                "dimensions": ["当前坐标", "词语", "原始出现次数", "来源全部文本数", "每千条文本出现次数"],
                "encode": {"x": 0, "y": 1, "tooltip": [2, 3, 4]}, "itemStyle": {"color": PALETTE[i]}, "barMaxWidth": 14})
        c["data"] = terms
        leaders = []
        for source in sources:
            top = max([r for r in terms if r["来源"] == source], key=lambda r: r["每千条文本出现次数"])
            leaders.append(f"{source}更突出的是“{top['词语']}”（原始 {top['频次']:,} 次 / 每千条约 {top['每千条文本出现次数']:.1f} 次）")
        note(c, "评论与弹幕承担不同表达场景，选题线索要分来源验证。" if len(sources) > 1 else f"从{sources[0]}中找选题线索，先回到原文核对具体需求。",
            "；".join(leaders) + ("。同一词两根柱子的差距提示表达场景不同；只看合并词云，会优先放大体量更多的弹幕表达。" if len(sources) > 1 else "。高频词帮助定位值得阅读的原文，仍需核对它是在提问、讨论还是重复表达。"),
            "把评论中的高频线索用于查找具体问题、攻略或后续选题；把弹幕词放回对应视频片段核对语境，再人工归纳需求。不要仅凭词频给观众贴情绪或购买意愿标签。",
            [(r["来源"] + "已采文本", r["来源文本数"]) for r in terms if r["词语"] == labels[0]],
            facts=["每个来源选出现密度最高的6词，合并去重后对照；界面词“回复”不进入选题线索，原词频表保留。每个词均使用该来源全部已采文本作分母，词可在一条文本中重复出现。"],
            context="全部选中语料进入分词与计数；单字、纯数字与停用词按规则过滤。这里只展示部分词，未截取语料。评论为热门采样，标准化无法消除采样偏差；词语次数不是人数或独立文本条数。")
        c["dataScope"] = "来源：已存原始文本；" + " / ".join(f"{s['covered_videos']:,}条视频的{s['stored_records']:,}条{'评论/回复' if s['source'] == 'comments' else '弹幕'}" for s in result.get("text_sources", [])) + "。当前单位：" + unit + "。相同词在单条文本内可重复出现。"
        views.append(c)
    rows = result["tables"].get("弹幕标准化播放位置", [])
    if rows:
        c = plot("内容节奏复盘：弹幕峰值有多少作品共同支撑？", "柱=每条有有效弹幕视频的平均条数；线=该进度有弹幕的视频覆盖；先找共同节点，再排查单片刷屏")
        opt = c["option"]
        opt["xAxis"][0]["data"] = [r["position"] for r in rows]
        opt["xAxis"][0]["axisLabel"]["rotate"] = 25
        opt["yAxis"] = [{"type": "value", "name": "每视频已采弹幕 / 条"}, {"type": "value", "name": "视频覆盖 / %", "min": 0, "max": 100, "splitLine": {"show": False}}]
        opt["series"] = [
            {"type": "bar", "name": "弹幕密度", "data": [r["mean_per_video"] for r in rows], "itemStyle": {"color": PALETTE[0]}, "barMaxWidth": 45},
            {"type": "line", "name": "该段有弹幕的视频占比", "yAxisIndex": 1, "data": [r["有该段弹幕的视频数"] / r["videos"] * 100 for r in rows], "itemStyle": {"color": PALETTE[1]}},
        ]
        c["data"] = [{**r, "视频覆盖 %": r["有该段弹幕的视频数"] / r["videos"] * 100} for r in rows]
        total = sum(r["danmaku"] for r in rows)
        stored = result["text_counts"]["danmaku"]
        c["dataScope"] = f"来源：已存弹幕；{total:,} / {stored:,}条进入进度分析，排除{stored-total:,}条。平均值分母固定为{rows[0]['videos']:,}条有有效弹幕的视频，不是弹幕总条数。"
        peak = max(c["data"], key=lambda r: r["mean_per_video"])
        widest = max(c["data"], key=lambda r: r["视频覆盖 %"])
        note(c, f"先复盘 {peak['position']} 的触发点，同时核对它是否跨作品出现。",
            f"{peak['position']} 弹幕最密集，但只有 {peak['视频覆盖 %']:.1f}% 的有有效弹幕视频在该段出现弹幕；覆盖最广的节点是 {widest['position']}（{widest['视频覆盖 %']:.1f}%）。柱与线一起高更适合找共同内容机制，只有柱高时应先排查少数视频集中贡献。",
            "按进度定位原视频，标记开场、揭晓、冲突或互动提示；优先复测跨作品出现的触发点，再核对新作品的弹幕分布。",
            [("密度峰值", peak["position"]), ("峰值视频覆盖", f"{peak['视频覆盖 %']:.1f}%"), ("有效弹幕视频", peak["videos"])],
            context="分母固定为有至少一条时长内有效弹幕的视频；不同视频按进度对齐，包含零弹幕分箱与结尾端点。覆盖是视频覆盖，不是观看人数、留存率或退出率。")
        views.append(c)
    return views


def quality_view(accounts, videos, text_quality=None):
    if videos.empty:
        return None
    purposes = [
        ("播放表现复盘", videos.views.notna()),
        ("完整互动构成", videos[["likes", "favorites", "shares", "comments", "danmaku", "coins"]].notna().all(axis=1) & videos.views.gt(0)),
        ("收藏分享投币分析", videos.save_share_coin_per_1000.notna()),
        ("明确游戏归属", videos.game.notna() & ~videos.game.isin(SCOPE_LABELS)),
        ("同粉丝档/年龄参照", videos.followers.ge(0) & videos.age_days.ge(0) & videos.views.notna()),
        ("发布月份复盘", videos.published_at.notna()),
    ]
    c = plot("数据能支持哪些经营判断？", "按分析任务检查同一条视频所需字段是否齐全；较高覆盖表示可分析，不表示样本代表平台全量")
    opt = c["option"]
    opt["xAxis"] = [{"type": "value", "name": "当前视频可用比例 / %", "min": 0, "max": 100}]
    opt["yAxis"] = [{"type": "category", "inverse": True, "data": [label for label, _ in purposes], "axisLabel": {"width": 130, "overflow": "truncate"}}]
    opt["legend"]["show"] = False
    opt["series"] = [{"type": "bar", "name": "可用视频 %", "data": [float(mask.mean() * 100) for _, mask in purposes], "barMaxWidth": 23, "label": {"show": True, "position": "right", "formatter": "{c}%"}, "itemStyle": {"color": PALETTE[1]}}]
    # Rounded display only; raw numerator and denominator retained in data.
    opt["series"][0]["data"] = [round(x, 1) for x in opt["series"][0]["data"]]
    c["data"] = [{"分析任务": label, "可用视频": int(mask.sum()), "当前视频": len(videos), "可用 %": float(mask.mean() * 100)} for label, mask in purposes]
    for source, label in [("comments", "评论文本复盘"), ("danmaku", "弹幕文本复盘")]:
        if text_quality and source in text_quality:
            count = text_quality[source]["covered_videos"]
            c["data"].append({"分析任务": label, "可用视频": count, "当前视频": len(videos), "可用 %": count / len(videos) * 100})
    opt["yAxis"][0]["data"] = [r["分析任务"] for r in c["data"]]
    opt["series"][0]["data"] = [round(r["可用 %"], 1) for r in c["data"]]
    if text_quality:
        c["dataScope"] = "效果指标完整与文本采集完整是两个维度。" + "；".join(f"{'评论' if source == 'comments' else '弹幕'}平台计数>0但未存文本：{row['platform_positive_without_text']:,}条视频" for source,row in text_quality.items()) + "。没有已存文本不自动代表零互动。"
    weakest = min(c["data"], key=lambda r: r["可用 %"])
    strongest = max(c["data"], key=lambda r: r["可用 %"])
    return note(c, f"优先用现有数据做{strongest['分析任务']}；{weakest['分析任务']}要核对缺口。",
        f"{strongest['分析任务']}所需字段在 {strongest['可用 %']:.1f}% 的视频上可用；{weakest['分析任务']}为 {weakest['可用 %']:.1f}%。把缺失与具体分析任务挂钩，可以区分需要补采的数据与暂不影响当前决策的字段。",
        "按下一步要验证的内容问题安排补采；先补齐该任务必须的字段，再扩充游戏与账号覆盖。历史粉丝/播放增长、观看留存和商业收益需要额外数据采集。",
        [("当前视频", len(videos)), ("最完整任务", strongest["分析任务"]), ("相对薄弱任务", weakest["分析任务"])],
        context="字段任务检查所需字段；文本任务检查有已存文本的视频覆盖度。没有文本不自动视为平台零互动。不将缺失互动填零，原始检查保留在明细中。")


def relationship_view(result, frame, metrics):
    test = result["test"]
    source = next((c for c in result["charts"] if c["option"]["series"][0]["type"] == "scatter"), None)
    if source is None:
        return None
    reverse = {label: key for key, label in metrics.items()}
    x, y = reverse[test["x"]], reverse[test["y"]]
    pairs = frame[[x, y]].dropna().copy()
    bounds = sorted(set(float(pairs[x].quantile(q)) for q in [.25, .5, .75]))
    pairs["档位"] = pd.cut(pairs[x], [-np.inf, *bounds, np.inf])
    rows = []
    for _, g in pairs.groupby("档位", observed=True):
        rows.append({"X变量": test["x"], "Y变量": test["y"], "X范围": f"{number(g[x].min(), True)}–{number(g[x].max(), True)}", "共同有效样本": len(g), "Y典型表现": float(g[y].median()), "可比较Y典型表现": float(g[y].median()) if len(g) >= 10 else None})
    c = plot("关系验证：个体分布与分档表现一起看", "上方保留个体差异，下方按X分档比较典型Y；同一批共同有效观测，分档不足10个留空", height=650)
    opt = c["option"]
    opt["grid"] = [{"left": 65, "right": 30, "top": 90, "height": "43%", "containLabel": True}, {"left": 65, "right": 30, "top": "71%", "bottom": 55, "containLabel": True}]
    opt["xAxis"] = [{**source["option"]["xAxis"][0], "gridIndex": 0}, {"type": "category", "data": [f"{r['X范围']}\nn={r['共同有效样本']}" for r in rows], "gridIndex": 1, "axisLabel": {"fontSize": 10, "hideOverlap": True}}]
    opt["yAxis"] = [{**source["option"]["yAxis"][0], "gridIndex": 0}, {"type": "value", "gridIndex": 1, "name": "典型" + test["y"]}]
    transform = str(opt["yAxis"][0].get("name", "")).startswith("log10(")
    if transform:
        opt["yAxis"][1]["name"] = "log10(典型" + test["y"] + "+1)"
    opt["series"] = [source["option"]["series"][0], {"type": "line", "name": "分档典型表现", "xAxisIndex": 1, "yAxisIndex": 1, "symbolSize": 10, "connectNulls": False,
        "data": [[i, math.log10(r["可比较Y典型表现"] + 1) if transform else r["可比较Y典型表现"], r["Y典型表现"], r["共同有效样本"]] if r["可比较Y典型表现"] is not None else [i, None, None, r["共同有效样本"]] for i, r in enumerate(rows)],
        "dimensions": ["档位", "坐标", "Y典型表现", "共同有效样本"], "encode": {"x": 0, "y": 1, "tooltip": [2, 3]}, "itemStyle": {"color": PALETTE[1]}}]
    opt["series"][0]["name"] = "个体观测"
    opt["legend"]["data"] = ["个体观测", "分档典型表现"]
    opt["tooltip"]["trigger"] = "item"
    opt["media"] = [{"query": {"maxWidth": 500}, "option": {"grid": [{"left": 8, "right": 18, "top": 75, "height": "43%", "containLabel": True}, {"left": 8, "right": 18, "top": "71%", "bottom": 55, "containLabel": True}], "xAxis": [{"name": "", "axisLabel": {"fontSize": 9}}, {"axisLabel": {"fontSize": 9}}], "yAxis": [{"name": "", "axisLabel": {"fontSize": 9}}, {"name": "", "axisLabel": {"fontSize": 9}}]}}]
    c["data"] = rows
    result["tables"]["关系分档明细"] = rows
    c["insight"] = source["insight"]
    c["insight"]["observations"].append("上下两图使用相同共同有效观测；散点最多展示2,000个，分档使用全部数据。同值X不会被强行拆档。")
    c["highlights"] = [{"label": "当前问题", "value": f"{test['x']} × {test['y']}"}, {"label": "共同有效观测", "value": number(test["n"])}, {"label": "联动信号", "value": "较弱" if abs(test["coefficient"]) < .4 else "值得分层复核"}]
    return c


def consolidate(result, accounts, videos, module, scope="videos"):
    """Replace count-only/repeated charts, retaining underlying analysis tables."""
    if videos.empty:
        result["charts"] = []
        return
    v = videos.copy()
    selected = []
    if module == "overview":
        existing = next((c for c in result["charts"] if "集中度" in c["title"]), None)
        if existing:
            existing.update(wide=True, height=430)
            values = v.views.dropna()
            existing["highlights"] = [{"label": "多数作品的典型播放", "value": number(values.median(), True)}, {"label": "平均播放", "value": number(values.mean(), True)}]
            selected.append(existing)
        selected.append(opportunity(v[v.game.notna() & ~v.game.isin(SCOPE_LABELS)]))
    elif module == "descriptive":
        selected = [profile(v, duration_band(v), DURATION_LABELS, "制作形式选择：时长的覆盖与行动取舍", "时长选择"), profile(v, size_band(v), SIZE_LABELS, "合作规模选择：覆盖优势是否伴随行动优势？", "账号规模选择")]
    elif module == "comparison":
        field = result["group"]
        if field == "game":
            v = v[v.game.notna() & ~v.game.isin(SCOPE_LABELS)].copy()
        selected.append(opportunity(v, field, 3 if field == "game" else 1))
        if selected[0] is None:
            coverage = next((c for c in result["charts"] if c["title"] == "各组播放中位数"), None)
            if coverage:
                coverage.update(wide=True)
                note(coverage, "覆盖可比较，行动指标还不足以决定内容投入。", "已有分组达到播放样本门槛，但没有分组具备至少10条同时有效的播放与收藏分享投币数据，因此不生成机会定位。", "先核对目标互动字段的完整性，再比较覆盖与行动；缺失指标保留空值。", [("播放可比较分组", len(coverage["data"]))])
                selected[0] = coverage
        peer, rows = peer_view(v, field)
        selected.append(peer)
        result["tables"]["同条件播放参照"] = rows
    elif module == "trends":
        labels = ["<7天", "7–30天", "30–90天", "90–365天", "1–3年", "≥3年"]
        selected = [monthly_view(v, result), profile(v, v.age_group, labels, "生命周期对照：老视频覆盖与行动是否同步？", "视频年龄比较")]
    elif module == "engagement":
        selected = [creator_consistency(v), reach_action_mix(v)]
        if not selected[0] and not selected[1]:
            selected = [concentration(v.views.dropna().tolist())]
            for c in selected:
                if c:
                    note(c, "仅供个案复盘，当前作品不足以比较创作者。", "至少5条有效视频才能观察账号的单条依赖；当前仅保留播放集中度作为个案背景。", "补齐每个账号的多条作品后，再筛选持续合作对象。", [("有效视频", int(v.views.count()))])
    elif module == "text":
        seconds = next((c for c in result["charts"] if c["title"] == "弹幕相对时间轴"), None)
        if seconds:
            result["tables"]["弹幕按秒明细"] = seconds["data"]
        selected = text_views(result)
    elif module == "quality":
        selected = [quality_view(accounts, v, result.get("text_quality"))]
    elif module == "correlation":
        from backend.analytics.service import ACCOUNT_METRICS, METRICS

        selected = [relationship_view(result, accounts if scope == "accounts" else v, ACCOUNT_METRICS if scope == "accounts" else METRICS)]
    else:
        return  # Correlation remains an optional exploratory diagnostic.
    result["charts"] = [c for c in selected if c is not None]
