"""All analytical chart configurations originate in Pyecharts."""

import json
import math

from pyecharts import options as opts
from pyecharts.charts import Bar, HeatMap, Line, Scatter, WordCloud
from backend.visualization.insights import insight, number, series_insight

PALETTE = ["#3566a0", "#60846b", "#9a764d", "#7e7098", "#63747d", "#a06b68"]


def finish(chart, title, subtitle=None, kind="cartesian", extra=None):
    chart.set_colors(PALETTE)
    options = {
        "title_opts": opts.TitleOpts(
            title=title,
            subtitle=subtitle,
            title_textstyle_opts=opts.TextStyleOpts(font_size=14, color="#222222"),
            subtitle_textstyle_opts=opts.TextStyleOpts(font_size=11, color="#666666"),
        ),
        "tooltip_opts": opts.TooltipOpts(trigger="axis" if kind == "cartesian" else "item"),
        "legend_opts": opts.LegendOpts(pos_top=55, type_="scroll"),
        "toolbox_opts": opts.ToolboxOpts(
            is_show=True,
            pos_right="2%",
            feature=opts.ToolBoxFeatureOpts(
                save_as_image=opts.ToolBoxFeatureSaveAsImageOpts(title="保存图片"),
                restore=opts.ToolBoxFeatureRestoreOpts(title="还原"),
                data_view=opts.ToolBoxFeatureDataViewOpts(is_show=False),
                data_zoom=opts.ToolBoxFeatureDataZoomOpts(is_show=False),
                magic_type=opts.ToolBoxFeatureMagicTypeOpts(is_show=False),
            ),
        ),
    }
    if kind == "cartesian":
        options.update(
            xaxis_opts=opts.AxisOpts(
                axislabel_opts=opts.LabelOpts(rotate=15, color="#8390a5")
            ),
            yaxis_opts=opts.AxisOpts(
                splitline_opts=opts.SplitLineOpts(
                    is_show=True, linestyle_opts=opts.LineStyleOpts(color="#eef2f7")
                )
            ),
            datazoom_opts=[
                opts.DataZoomOpts(type_="inside", range_start=0, range_end=100)
            ],
        )
    options.update(extra or {})
    chart.set_global_opts(**options)
    chart.set_series_opts(label_opts=opts.LabelOpts(is_show=False))
    config = json.loads(chart.dump_options())
    config["grid"] = {
        "left": 55,
        "right": 25,
        "top": 100,
        "bottom": 65,
        "containLabel": True,
    }
    config["animationDuration"] = 400
    config["textStyle"] = {"fontFamily": "system-ui, Microsoft YaHei, sans-serif"}
    for axis in config.get("xAxis", []) + config.get("yAxis", []):
        axis.setdefault("axisLabel", {}).update(color="#647588", hideOverlap=True)
        axis.update(nameTextStyle={"color": "#647588"}, nameGap=28)
    return {"title": title, "option": config}


def bar(title, labels, values, series="视频数", subtitle=None):
    c = (
        Bar()
        .add_xaxis([str(x) for x in labels])
        .add_yaxis(series, list(values), category_gap="55%")
    )
    result = finish(c, title, subtitle)
    decorate_bar(result, labels, values, series)
    return result


def line(title, labels, series, subtitle=None):
    c = Line().add_xaxis([str(x) for x in labels])
    for name, values in series.items():
        c.add_yaxis(name, list(values), is_smooth=False, symbol="circle", symbol_size=5)
    result = finish(c, title, subtitle)
    result["data"] = [{"时点": str(label), **{key: values[i] for key, values in series.items()}} for i, label in enumerate(labels)]
    first = next(iter(series))
    result["insight"] = series_insight(labels, series[first], first, timeline=True)
    for item in result["option"]["series"]:
        item.update(connectNulls=False, showSymbol=len(labels) <= 30)
        item["emphasis"] = {"focus": "series"}
        peak = max((value for value in series[item['name']] if value is not None and math.isfinite(value)), default=None)
        if peak is not None:
            item["markPoint"] = {"data": [{"type": "max", "name": "最高值"}], "symbol": "pin", "symbolSize": 42, "label": {"fontSize": 9, "formatter": number(peak, True)}}
    result["option"]["yAxis"][0]["name"] = first
    return result


def scatter(title, pairs, xname, yname):
    c = (
        Scatter()
        .add_xaxis([float(x) for x, _ in pairs])
        .add_yaxis(yname, [float(y) for _, y in pairs], symbol_size=7)
    )
    result = finish(c, title, f"每点代表一个观测 · 展示 {len(pairs):,} 个点")
    result["option"]["tooltip"]["trigger"] = "item"
    result["option"]["series"][0].update(itemStyle={"opacity": 0.45}, symbolSize=6)
    result["data"] = [{xname: x, yname: y} for x, y in pairs]
    result["option"]["xAxis"][0].update({"type": "value", "name": xname, "scale": True})
    result["option"]["yAxis"][0].update({"type": "value", "name": yname, "scale": True})
    # Preserve raw tooltip values while opening up highly skewed point clouds.
    import numpy as np
    axes = []
    for index, name in enumerate((xname, yname)):
        values = np.asarray([p[index] for p in pairs], dtype=float)
        median = float(np.median(values)) if len(values) else 0
        axes.append(bool(len(values) and values.min() >= 0 and values.max() > max(median, 1) * 20))
        if axes[-1]:
            result["option"]["xAxis" if index == 0 else "yAxis"][0]["name"] = f"log10({name}+1)"
    if any(axes):
        result["option"]["series"][0].update(
            data=[[math.log10(x + 1) if axes[0] else x, math.log10(y + 1) if axes[1] else y, x, y] for x, y in pairs],
            dimensions=["X坐标", "Y坐标", xname, yname],
            encode={"x": 0, "y": 1, "tooltip": [2, 3]},
        )
        transformed = "、".join(name for index, name in enumerate((xname, yname)) if axes[index])
        result["option"]["title"][0]["subtext"] += f" · 对数轴：{transformed} log10(x+1)；提示显示原值"
    return result


def heatmap(title, names, triples):
    c = HeatMap().add_xaxis(names).add_yaxis("相关系数", names, triples)
    r = finish(
        c,
        title,
        "空白表示样本不足或变量恒定",
        extra={
            "visualmap_opts": opts.VisualMapOpts(
                min_=-1,
                max_=1,
                is_calculable=True,
                orient="horizontal",
                pos_bottom="0%",
                range_color=["#69bee2", "#f6f8fc", "#fb7299"],
            )
        },
    )
    r["option"]["xAxis"][0]["axisLabel"]["rotate"] = 35
    r["option"]["yAxis"][0]["inverse"] = True
    r["option"]["tooltip"]["trigger"] = "item"
    r["option"]["series"][0]["label"] = {"show": True, "fontSize": 11, "formatter": "{@[2]}"}
    r["option"]["visualMap"].update(dimension=2, text=["正相关 +1", "负相关 −1"])
    r["option"]["dataZoom"] = []
    if triples and len(triples[0]) > 3:
        r["option"]["series"][0].update(dimensions=["X指标", "Y指标", "相关系数", "共同有效样本"], encode={"x": 0, "y": 1, "value": 2, "tooltip": [2, 3]})
    r.update(wide=True, height=520)
    off_diagonal = [p for p in triples if p[0] < p[1]]
    strongest = max(off_diagonal, key=lambda p: abs(p[2]), default=None)
    r["insight"] = insight(
        f"{names[strongest[0]]}与{names[strongest[1]]}的关联最强（r={strongest[2]:.3f}）。" if strongest else "只有对角线或单个变量可用，暂不能比较变量间关联。",
        ["颜色表示方向，格内数字表示强度；接近 0 的配对关联较弱。"],
        [("可比较变量对", len(off_diagonal))],
        "同一账号的视频可能相关；该矩阵用于筛选值得进一步分组观察的变量。",
    )
    r["data"] = [{"X指标": names[x], "Y指标": names[y], "相关系数": value, **({"共同有效样本": rest[0]} if rest else {})} for x, y, value, *rest in triples]
    return r


def wordcloud(pairs, subtitle="Jieba 分词 · 评论与弹幕合并语料"):
    c = WordCloud().add("词频", pairs, word_size_range=[14, 65], shape="circle")
    result = finish(c, "中文高频词云", subtitle, kind="wordcloud")
    result["insight"] = series_insight([p[0] for p in pairs], [p[1] for p in pairs], "词频")
    result["insight"]["context"] = "字号表示出现次数；词频不能代表情绪或独立观众人数。"
    result["data"] = [{"词语": word, "频次": count} for word, count in pairs]
    result["option"]["series"][0].update(rotationRange=[0, 0], layoutAnimation=False)
    return result


def distribution(title, groups, logarithmic=False):
    """Five-number summaries; endpoints are observed min/max, not Tukey whiskers."""
    import numpy as np
    from pyecharts.charts import Boxplot

    labels, summaries, raw_summaries, counts = [], [], [], []
    for label, values in groups.items():
        values = np.asarray(values, dtype=float)
        values = values[np.isfinite(values) & (values >= 0)]
        if not len(values):
            continue
        labels.append(str(label))
        points = np.quantile(values, [0, 0.25, 0.5, 0.75, 1])
        raw_summaries.append(points.tolist())
        counts.append(len(values))
        summaries.append(
            np.log10(points + 1).tolist() if logarithmic else points.tolist()
        )
    chart = Boxplot().add_xaxis(labels).add_yaxis("分布", summaries)
    if len(labels) > 1:
        chart.reversal_axis()
    result = finish(
        chart,
        title,
        "端点=最小/最大；箱体=P25–P75，中线=中位数"
        + ("；数值轴 log10(播放+1)" if logarithmic else ""),
    )
    axis = "xAxis" if len(labels) > 1 else "yAxis"
    result["option"][axis][0]["name"] = "log10(播放+1)" if logarithmic else "数值"
    if len(labels) > 1:
        result.update(wide=True, height=max(420, len(labels) * 28 + 150))
        result["option"]["dataZoom"] = []
        result["option"]["yAxis"][0].setdefault("axisLabel", {})["rotate"] = 0
        result["option"]["yAxis"][0]["inverse"] = True
        result["option"]["yAxis"][0].setdefault("axisLabel", {}).update(
            width=140, overflow="truncate", fontSize=11
        )
        result["option"]["xAxis"][0].update(splitNumber=4)
        result["option"]["xAxis"][0].setdefault("axisLabel", {})["hideOverlap"] = True
        result["option"]["grid"]["left"] = 12
    if logarithmic:
        result["option"]["series"][0]["name"] = "log10(播放+1)：最小/P25/中位/P75/最大"
    result["option"]["tooltip"]["trigger"] = "item"
    result["data"] = [{"分组": label, "有效n": count, **dict(zip(["最小值", "P25", "中位数", "P75", "最大值"], points))} for label, count, points in zip(labels, counts, raw_summaries)]
    if raw_summaries:
        best = max(range(len(labels)), key=lambda i: raw_summaries[i][2])
        lo, q1, median, q3, hi = raw_summaries[best]
        result["insight"] = insight(
            f"{labels[best]}的中间 50% 视频播放落在 {number(q1, True)}–{number(q3, True)}。",
            [f"播放中位数 {number(median, True)}；最高值 {number(hi, True)}。"],
            [("有效视频", number(counts[best])), ("播放中位数", number(median, True)), ("P25–P75", f"{number(q1, True)}–{number(q3, True)}")],
            "对数轴压缩了极高播放值；数据明细保留原始播放量。箱体跨度越大，组内表现差异越大。",
        )
    return result


def rate_heatmap(title, groups, metrics, values, counts=None, creators=None):
    triples = [
        [x, y, round(float(value), 3)]
        for y, row in enumerate(values)
        for x, value in enumerate(row)
        if value is not None and math.isfinite(value)
    ]
    if counts is not None:
        for item in triples:
            x, y = item[:2]
            item.extend(
                [
                    int(counts[y][x]),
                    int(creators[y][x]) if creators is not None else None,
                ]
            )
    maximum = max((p[2] for p in triples), default=1)
    chart = (
        HeatMap().add_xaxis(metrics).add_yaxis("每千播放事件数中位数", groups, triples)
    )
    result = finish(
        chart,
        title,
        "每千播放事件中位数；有效n<10留空，非人数比例",
        extra={
            "visualmap_opts": opts.VisualMapOpts(
                min_=0,
                max_=maximum or 1,
                orient="horizontal",
                pos_bottom="0%",
                range_color=["#f6f8fc", "#3566a0"],
            )
        },
    )
    result["option"]["visualMap"].update(dimension=2, text=["高事件率", "低事件率"])
    result["option"]["tooltip"]["trigger"] = "item"
    result["option"]["series"][0]["label"] = {"show": True, "fontSize": 11, "formatter": "{@[2]}"}
    result["data"] = [{"分组": groups[p[1]], "互动类型": metrics[p[0]], "每千播放中位数": p[2], **({"有效视频": p[3], "有效账号": p[4]} if len(p) > 3 else {})} for p in triples]
    observations = []
    for x, metric in enumerate(metrics):
        cells = [p for p in triples if p[0] == x]
        if cells:
            peak = max(cells, key=lambda p: p[2])
            observations.append(f"{metric}事件率最高：{groups[peak[1]]}，每千播放 {number(peak[2])} 次。")
    result["insight"] = insight("按列寻找互动优势：同一互动类型内比较各组。", observations, [("有效单元格", len(triples)), ("留空单元格", len(groups) * len(metrics) - len(triples))], "颜色使用统一数值刻度，点赞量级可能更高；各项中位数不可相加。")
    if counts is not None:
        result["option"]["series"][0].update(
            dimensions=[
                "互动类型",
                "分组",
                "每千播放事件中位数",
                "有效视频数",
                "有效账号数",
            ],
            encode={"x": 0, "y": 1, "value": 2, "tooltip": [2, 3, 4]},
        )
    result["option"]["grid"].update(left=20, bottom=80)
    result["option"]["yAxis"][0].setdefault("axisLabel", {})["rotate"] = 0
    result["option"]["yAxis"][0]["inverse"] = True
    result["option"]["yAxis"][0].setdefault("axisLabel", {}).update(
        width=140, overflow="truncate", fontSize=11
    )
    result["option"]["dataZoom"] = []
    result.update(wide=True, height=max(420, len(groups) * 28 + 150))
    return result


def group_bar(title, labels, values, series="视频数", subtitle=None):
    chart = (
        Bar()
        .add_xaxis([str(x) for x in labels])
        .add_yaxis(series, list(values))
        .reversal_axis()
    )
    result = finish(chart, title, subtitle)
    result["option"]["xAxis"][0]["axisLabel"]["rotate"] = 0
    result["option"]["yAxis"][0]["inverse"] = True
    result["option"]["yAxis"][0].setdefault("axisLabel", {}).update(
        width=140, overflow="truncate", fontSize=11
    )
    result["option"]["dataZoom"] = []
    result["option"]["grid"]["left"] = 12
    result["option"]["xAxis"][0]["splitNumber"] = 3
    result["option"]["xAxis"][0]["axisLabel"]["hideOverlap"] = True
    result.update(height=max(420, len(labels) * 28 + 150))
    decorate_bar(result, labels, values, series, horizontal=True)
    return result


def decorate_bar(result, labels, values, series, horizontal=False):
    result["legend"] = [{"label": series, "color": PALETTE[0]}, {"label": "最高值（含并列）", "color": PALETTE[1]}]
    result["insight"] = series_insight(labels, values, series)
    result["data"] = [{"分组": str(label), series: value} for label, value in zip(labels, values)]
    config = result["option"]
    maximum = max((v for v in values if v is not None and math.isfinite(v)), default=None)
    config["series"][0]["data"] = [
        {"value": value, "label": {"formatter": number(value, True)},
         "itemStyle": {"color": PALETTE[1] if value == maximum else PALETTE[0], "borderRadius": [0, 3, 3, 0] if horizontal else [3, 3, 0, 0]}}
        for value in values
    ]
    config["series"][0]["label"] = {"show": len(values) <= 30, "position": "right" if horizontal else "top", "fontSize": 11, "color": "#45586a"}
    config["series"][0]["emphasis"] = {"focus": "series"}
    config["grid"]["right"] = 70 if horizontal else 30
    config["xAxis" if horizontal else "yAxis"][0]["name"] = series
    if not horizontal and len(labels) > 8:
        config["xAxis"][0]["axisLabel"].update(rotate=30, width=90, overflow="truncate")
        config["grid"]["bottom"] = 80


def concentration(values):
    """Exact empirical cumulative share using every valid, nonnegative video."""
    import numpy as np
    values = np.sort(np.asarray(values, dtype=float))[::-1]
    values = values[np.isfinite(values) & (values >= 0)]
    if not len(values) or values.sum() <= 0:
        return None
    cumulative = np.cumsum(values)
    n80 = int(np.searchsorted(cumulative, cumulative[-1] * .8)) + 1
    ranks = sorted({1, n80, len(values), *(max(1, math.ceil(len(values) * q / 100)) for q in range(1, 101))})
    shares = [float(cumulative[n - 1] / cumulative[-1] * 100) for n in ranks]
    labels = [f"前{n / len(values) * 100:.1f}%" for n in ranks]
    result = line("播放集中度：头部视频贡献了多少播放？", labels, {"实际累计播放占比 %": shares, "均匀分布基准 %": [n / len(values) * 100 for n in ranks]}, "横轴=头部视频占比 % · 纵轴=累计播放占比 % · 按播放降序")
    config = result["option"]
    config["yAxis"][0].update(min=0, max=100, name="累计播放占比 %")
    config["xAxis"][0].update(type="value", min=0, max=100, name="按播放降序的视频占比 %", nameLocation="middle", nameGap=32)
    for item in config["series"]:
        ys = shares if item["name"] == "实际累计播放占比 %" else [n / len(values) * 100 for n in ranks]
        item["data"] = [[0, 0]] + [[n / len(values) * 100, value] for n, value in zip(ranks, ys)]
    config["series"][0].update(areaStyle={"opacity": .12})
    config["series"][1].update(lineStyle={"type": "dashed"}, itemStyle={"color": "#94a3b8"})
    config["series"][1].pop("markPoint", None)
    top_n = max(1, math.ceil(len(values) * .1))
    top_share = cumulative[top_n - 1] / cumulative[-1] * 100
    actual_pct = top_n / len(values) * 100
    config["series"][0]["markPoint"] = {"data": [{"coord": [actual_pct, float(top_share)], "value": round(float(top_share), 1)}], "symbol": "pin", "symbolSize": 48, "label": {"formatter": "{c}%", "fontSize": 10}}
    result["insight"] = insight(
        f"前 {actual_pct:.1f}% 的视频贡献 {top_share:.1f}% 的样本播放。",
        [f"累计覆盖 80% 播放需要 {n80:,} 条视频（占有效样本 {n80 / len(values) * 100:.1f}%）。", "实际曲线与均匀基准的差距越大，播放越集中于少数视频。"],
        [("有效视频", number(len(values))), ("头部播放贡献", f"{top_share:.1f}%"), ("覆盖80%播放所需视频", number(n80))],
        "样本为每个账号筛选的高播放视频；这里衡量当前样本内部的集中度。",
    )
    result["data"] = [{"头部视频数": n, "视频占比 %": n / len(values) * 100, "累计播放占比 %": value} for n, value in zip(ranks, shares)]
    return result


def posting_heatmap(cells):
    days = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    chart = HeatMap().add_xaxis([f"{hour:02d}时" for hour in range(24)]).add_yaxis("发布视频数", days, cells)
    maximum = max((p[2] for p in cells), default=1)
    result = finish(chart, "星期 × 时段：样本投稿集中在哪里？", "北京时间 · 颜色与格内数值均为样本视频数", extra={"visualmap_opts": opts.VisualMapOpts(min_=0, max_=maximum or 1, orient="horizontal", pos_bottom=0, range_color=["#f2f6fa", "#3566a0"])})
    config = result["option"]
    config["tooltip"]["trigger"] = "item"
    config["series"][0]["label"] = {"show": True, "fontSize": 9, "formatter": "{@[2]}"}
    config["visualMap"].update(dimension=2, text=["投稿集中", "投稿较少"])
    config["dataZoom"] = []
    config["yAxis"][0].update(inverse=True)
    config["xAxis"][0]["axisLabel"].update(rotate=0)
    config["grid"].update(left=20, bottom=80)
    result.update(wide=True, height=390)
    peak = max(cells, key=lambda p: p[2])
    total = sum(p[2] for p in cells)
    result["insight"] = insight(f"{days[peak[1]]} {peak[0]:02d}:00–{peak[0]:02d}:59 的样本投稿最多（{peak[2]:,} 条）。", [f"该时段占已知发布时间视频的 {peak[2] / total * 100:.1f}%。可据此比较样本的投稿节奏，再结合播放表现评估内容。"], [("有效发布时间", number(total)), ("峰值时段视频", number(peak[2]))], "这是入样视频的发布时间分布，不能据此认定为最佳发布时间。")
    result["data"] = [{"星期": days[y], "小时": x, "视频数": value} for x, y, value in cells]
    return result
