"""Interpret the population behind each visual, including its actual coverage."""

import math
import numpy as np
from scipy import stats

from backend.analytics.game_context import SCOPE_LABELS
from backend.visualization.insights import insight, number


def add_chart_insights(result, accounts, videos, module, scope):
    for chart in result["charts"]:
        title = chart["title"]
        note = chart.setdefault("insight", insight("当前有效样本不足，暂不能形成稳定比较。"))
        if "集中度" in title or "星期 ×" in title:
            continue  # These charts already carry exact population-level evidence.
        if title == "游戏视频数量分布":
            known = videos.game.notna() & ~videos.game.isin(SCOPE_LABELS)
            counts = videos.loc[known, "game"].value_counts()
            if len(counts):
                top = counts.iloc[:3]
                chart["insight"] = insight(
                    f"{counts.index[0]}占可归属单一游戏视频的 {counts.iloc[0] / counts.sum() * 100:.1f}%。",
                    [f"前三个游戏合计 {int(top.sum()):,} 条，占 {top.sum() / counts.sum() * 100:.1f}%；分布反映本次样本的内容重心。"],
                    [("单一游戏视频", number(counts.sum())), ("覆盖游戏", len(counts)), ("其他归类/无标签视频", number(len(videos) - counts.sum()))],
                    "视频量反映样本覆盖；游戏表现可在对比分析中结合中位播放和互动查看。",
                )
        elif title == "播放量分布：观察长尾":
            values = videos.views.dropna()
            if len(values):
                mean, median = float(values.mean()), float(values.median())
                ratio = mean / median if median > 0 else None
                note["headline"] = f"平均播放是中位数的 {ratio:.2f} 倍，头部视频抬高整体均值。" if ratio and ratio >= 1.5 else "均值与中位数较接近；结合箱体观察典型播放区间。" if ratio and ratio >= .8 else "均值与中位数存在差异，典型播放宜结合四分位区间判断。"
                note["metrics"] = [{"label": k, "value": v} for k, v in [("平均播放", number(mean, True)), ("播放中位数", number(median, True)), ("有效视频", number(len(values)))]]
                note["observations"].append("评估典型视频优先看中位数；集中度曲线进一步展示高播放视频贡献。")
        elif title in {"视频时长分布", "创作者粉丝规模", "视频播放规模分布"}:
            frame, field, unit = (accounts, "followers", "粉丝") if title == "创作者粉丝规模" else (videos, "duration", "秒") if title == "视频时长分布" else (videos, "views", "播放")
            values = frame[field].dropna()
            if len(values):
                note["metrics"].extend([{"label": "中位数", "value": f"{number(values.median(), True)} {unit}"}, {"label": "有效 / 总样本", "value": f"{len(values):,} / {len(frame):,}"}])
                if field == "duration":
                    note["observations"].append(f"中间 50% 视频时长为 {values.quantile(.25):.0f}–{values.quantile(.75):.0f} 秒；内容主要时长带应结合组内播放表现评估。")
                elif field == "followers":
                    note["observations"].append(f"粉丝均值为 {number(values.mean(), True)}，与中位数的差距反映账号规模分布是否集中于头部。")
        elif "相关系数矩阵" in title:
            frame = accounts if scope == "accounts" else videos
            note["context"] = f"按变量对统计有效样本；当前分析对象为 {len(frame):,} 个{'账号' if scope == 'accounts' else '视频'}。悬停查看每格共同有效 n。"
        elif module == "correlation" and any(s.get("type") == "scatter" for s in chart["option"]["series"]):
            test = result["test"]
            coefficient = test["coefficient"]
            if coefficient is not None:
                strength = "较强" if abs(coefficient) >= .7 else "中等" if abs(coefficient) >= .4 else "较弱"
                direction = "正向" if coefficient > 0 else "负向" if coefficient < 0 else "无单调方向的"
                chart["insight"] = insight(
                    f"{test['x']}与{test['y']}呈{strength}的{direction}关联（r={coefficient:.3f}）。",
                    ["关系强度应与散点的离散程度一起观察；少量极端值可能影响 Pearson 系数。" if test["method"] == "pearson" else "Spearman 按数值排序衡量关联；散点用于观察分层、离群值与非线性形态。"],
                    [(test["method"].title(), f"{coefficient:.3f}"), ("共同有效样本", number(test["n"])), ("展示点数", number(len(chart.get("data", []))))],
                    "系数使用全部有效观测；图中最多展示 2,000 点。",
                )
        elif module == "comparison":
            note["context"] = "当前展示达到样本门槛的前 20 组；各组视频年龄和账号构成可能不同。"
            grouped_rows = result["tables"].get("分组对比", [])
            field = result["group"]
            shown = [row for row in grouped_rows if any(str(point["分组"]).startswith(str(row[field]) + " · ") for point in chart.get("data", []) if "分组" in point)]
            if title == "各组播放分布与四分位距":
                rows = chart.get("data", [])
                eligible = [row for row in rows if row["中位数"] > 0]
                if len(eligible) > 1:
                    widest = max(eligible, key=lambda row: (row["P75"] - row["P25"]) / row["中位数"])
                    note["observations"].append(f"相对离散度最大的是 {widest['分组']}，四分位距为中位数的 {(widest['P75'] - widest['P25']) / widest['中位数']:.2f} 倍；同组视频表现分化较大。")
            elif title == "各组样本量":
                note["observations"].append("组内视频越多，估计通常越稳定；还需查看账号数，避免把同一账号的多条视频当作独立覆盖。")
            elif title == "各组每千播放互动中位数":
                note["context"] = "仅展示有效视频≥10且账号数达标的格子；各互动类型在同一列内比较，留空表示样本不足。"
            elif title == "各组播放中位数":
                if shown:
                    best = max(shown, key=lambda row: row["median_views"])
                    largest = max(shown, key=lambda row: row["videos"])
                    baseline = videos.views.median()
                    note["headline"] = f"图示组中，{best[field]}的典型播放最高（中位数 {number(best['median_views'], True)}）。"
                    note["metrics"] = [{"label": key, "value": value} for key, value in [("播放中位数", number(best["median_views"], True)), ("有效视频 / 账号", f"{best['views_n']:,} / {best['views_creators']:,}"), ("相对全样本中位数", f"{best['median_views'] / baseline:.2f}×" if baseline > 0 else "—")]]
                    note["observations"] = [f"样本量最多的是 {largest[field]}（{largest['videos']:,} 条）；视频覆盖最多与播放表现领先{'属于同一组' if largest[field] == best[field] else '属于不同组'}。", "结合箱体宽度和视频年龄，进一步判断组内表现是否一致。"]
                    if np.isfinite(baseline):
                        chart["option"]["series"][0]["markLine"] = {"symbol": "none", "lineStyle": {"type": "dashed", "color": "#9a764d"}, "label": {"show": False}, "data": [{"xAxis": float(baseline), "name": "全样本播放中位数"}]}
                        chart["legend"].append({"label": f"虚线：全样本中位数 {number(baseline, True)}", "color": "#9a764d"})
            elif title == "各组互动率中位数" and shown:
                best = max(shown, key=lambda row: row["median_engagement"])
                eligible_views = [row for row in grouped_rows if row.get("comparison_eligible") and row["median_views"] is not None]
                views_best = max(eligible_views, key=lambda row: row["median_views"], default=None)
                note["headline"] = f"图示组中，{best[field]}的互动密度最高（中位互动率 {best['median_engagement']:.2f}%）。"
                note["metrics"] = [{"label": "中位互动率", "value": f"{best['median_engagement']:.2f}%"}, {"label": "完整视频 / 账号", "value": f"{best['engagement_n']:,} / {best['engagement_creators']:,}"}]
                if views_best:
                    note["observations"] = [f"全部达标组中，播放中位数领先的是 {views_best[field]}；{'两项指标的领先组一致' if views_best[field] == best[field] else '互动密度与传播规模的领先组不同，可分别评估内容目标'}。"]
        elif title in {"视频年龄与累计播放中位数", "视频年龄与互动率中位数"}:
            rows = result["tables"].get("采集时视频年龄", [])
            metric = "views_n" if "播放" in title else "engagement_n"
            note["metrics"].append({"label": "达标组有效视频", "value": number(sum(r[metric] for r in rows if r[metric] >= 10))})
            note["observations"].append("有效n<10的年龄段不参与比较；旧视频有更长的累计曝光时间。")
        elif title in {"样本发布时间分布", "每月发布样本量", "每月发布样本的账号数", "发布月份与当前播放量"}:
            note["context"] = "按北京时间的发布月份分组，展示采集时的累计表现。"
            rows = result["tables"].get("发布月份队列", [])
            if rows and title == "发布月份与当前播放量":
                nonempty = [row for row in rows if row["median_views"] is not None and row["views_n"] >= 10]
                if nonempty:
                    best = max(nonempty, key=lambda row: row["median_views"])
                    note["observations"].append(f"最高月份包含 {best['videos']:,} 条视频、{best['creators']:,} 个账号；比较月份时同时查看样本量和视频年龄。")
                note["context"] = "按发布月份比较当前累计播放；只展示有效播放视频≥10的月份。"
            if rows and title == "每月发布样本的账号数":
                peak = max(rows, key=lambda row: row["creators"])
                share = peak['creators'] / len(accounts) * 100 if len(accounts) else 0
                note["observations"] = [f"峰值月份有样本投稿的 {peak['creators']:,} 个账号，占当前筛选账号的 {share:.1f}%；同一账号可出现在多个月份。"]
                note["metrics"] = [{"label": "峰值月账号", "value": number(peak['creators'])}, {"label": "占当前账号", "value": f"{share:.1f}%"}, {"label": "日历月份", "value": number(len(rows))}]
            if rows:
                month_rows = {row["month"]: row for row in rows}
                for row in chart.get("data", []):
                    source = month_rows.get(row["时点"])
                    if source:
                        row.update({"样本视频": source["videos"], "账号数": source["creators"], "播放有效n": source["views_n"]})
        elif title == "投稿时段（北京时间）":
            local = videos.published_at.dropna().dt.tz_convert("Asia/Shanghai")
            counts = local.dt.hour.value_counts()
            if len(counts):
                hour = int(counts.idxmax())
                note["headline"] = f"{hour:02d}:00–{hour:02d}:59 的样本投稿最多（{int(counts.max()):,} 条）。"
            note["context"] = "这是入样视频的发布时间；星期 × 时段热图可进一步区分工作日和周末。"
        elif title == "创作者样本累计播放 TOP 10":
            total = videos.views.sum(min_count=1)
            rows = chart.get("data", [])
            displayed = sum(r["累计播放"] for r in rows if r["累计播放"] is not None and math.isfinite(r["累计播放"]))
            if total > 0:
                note["observations"].append(f"图中账号合计贡献全部样本播放的 {displayed / total * 100:.1f}%；账号表现明细可对照中位播放，区分稳定产出与单条爆款。")
            note["context"] = "仅累计当前筛选中的视频，账号同名时需结合账号 ID 明细识别。"
        elif title == "平均互动率的六项构成":
            values = videos.engagement_rate.dropna()
            note["metrics"] = [{"label": k, "value": v} for k, v in [("平均互动率", f"{values.mean():.2f}%"), ("互动率中位数", f"{values.median():.2f}%"), ("完整样本", number(len(values)))]]
            note["observations"].append("六个柱的百分点相加等于整体平均互动率；单项贡献可帮助识别主要互动方式。")
            note["context"] = "同一批完整视频：每条先除以播放量，再取均值。"
        elif title == "播放与互动率":
            pairs = videos[["views", "engagement_rate"]].dropna()
            rate = pairs.engagement_rate
            coefficient = stats.spearmanr(pairs.views, rate).statistic if len(pairs) >= 3 and pairs.views.nunique() > 1 and rate.nunique() > 1 else None
            headline = f"播放与互动率的秩相关为 {coefficient:.3f}，高播放不一定伴随高互动密度。" if coefficient is not None and abs(coefficient) < .4 else f"播放与互动率呈{'正' if coefficient > 0 else '负'}向关联（Spearman={coefficient:.3f}）。" if coefficient is not None else "有效取值不足以比较播放量与互动率的关联。"
            chart["insight"] = insight(headline, [f"完整样本中，互动率中位数为 {rate.median():.2f}%，中间 50% 为 {rate.quantile(.25):.2f}%–{rate.quantile(.75):.2f}%。"], [("有效视频", number(len(pairs))), ("互动率中位数", f"{rate.median():.2f}%"), ("Spearman", f"{coefficient:.3f}" if coefficient is not None else "—")], "互动率按六类事件合计计算；同一观众可贡献多个事件。")
        elif title in {"中文高频词云", "高频词 TOP 20"}:
            words = result["tables"].get("高频词", [])
            if words:
                note["observations"].append("高频表达：" + "、".join(f"{row['词语']}（{row['频次']:,}）" for row in words[:5]) + "。可用于定位主题，情绪判断需要结合原文。")
            volumes = result["text_counts"]
            note["metrics"].append({"label": "本次文本记录", "value": number(sum(volumes.values()))})
            note["context"] = "词频统计出现次数；可切换评论与弹幕来源，判断表达是否受某一类语料主导。"
        elif title == "弹幕相对时间轴":
            rows = chart.get("data", [])
            if rows:
                peak = max(rows, key=lambda row: row["弹幕条数"])
                start = int(peak["分组"])
                note["headline"] = f"{start}–{start + 10} 秒的已采弹幕最集中（{peak['弹幕条数']:,} 条）。"
            note["context"] = "多视频按播放秒数对齐；靠后时段可参与的视频更少，可结合下方标准化进度图判断。"
        elif title == "弹幕在视频进度中的分布":
            rows = result["tables"].get("弹幕标准化播放位置", [])
            if rows:
                peak = max(rows, key=lambda row: row["danmaku"])
                total = sum(r["danmaku"] for r in rows)
                chart["insight"] = insight(f"{peak['position']} 进度段最活跃，占有效弹幕的 {peak['danmaku'] / total * 100:.1f}%。", [f"该进度段共 {peak['danmaku']:,} 条弹幕，按固定分母平均每视频 {peak['mean_per_video']:.2f} 条。可优先回看这一片段，确认互动触发内容。"], [("覆盖视频", number(peak["videos"])), ("时长内弹幕", number(total)), ("峰值段占比", f"{peak['danmaku'] / total * 100:.1f}%")], "按各视频时长对齐并保留零值区间；弹幕活跃度不能替代观看留存。")
        elif title in {"视频字段缺失率", "账号字段缺失率"}:
            rows = chart.get("data", [])
            positive = [row for row in rows if row["缺失率 %"] > 0]
            full = sum(row["缺失率 %"] == 0 for row in rows)
            if positive:
                worst = max(positive, key=lambda row: row["缺失率 %"])
                note["headline"] = f"{worst['分组']}缺失率最高（{worst['缺失率 %']:.1f}%），相关分析的有效覆盖较低。"
                note["observations"] = [f"{full}/{len(rows)} 个字段完整；优先补齐缺失较高且用于分组或指标计算的字段。"]
            else:
                note["headline"] = "本图检查的字段均无缺失，可直接用于对应指标分析。"
                note["observations"] = []
            note["metrics"] = [{"label": "完整字段", "value": f"{full} / {len(rows)}"}, {"label": "存在缺失的字段", "value": str(len(positive))}]
            note["context"] = "按 NULL / NaN 统计缺失，原始缺失保留为空；完整性不等同于内容准确性。"
            chart["option"]["yAxis"][0].update(min=0, max=100)
            maximum = max((row["缺失率 %"] for row in rows), default=0)
            for item in chart["option"]["series"][0]["data"]:
                item["itemStyle"]["color"] = "#b96155" if item["value"] == maximum and maximum > 0 else "#8da4ba"
            chart["legend"] = [{"label": "缺失率 %", "color": "#8da4ba"}, {"label": "最高缺失率（含并列）", "color": "#b96155"}]
        if "insight" in chart and not chart["insight"]["context"]:
            chart["insight"]["context"] = "结论随当前筛选范围实时更新；明细可展开查看。"
