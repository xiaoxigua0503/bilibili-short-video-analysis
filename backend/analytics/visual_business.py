"""Translate each visual into a business decision, keeping statistics as evidence."""

import math

import numpy as np
import pandas as pd

from backend.analytics.game_context import SCOPE_LABELS
from backend.visualization.insights import number


def reading(chart, title, meaning, action, *, facts=None, metrics=None, context=None):
    note = chart["insight"]
    note.update(headline=title, meaning=meaning, action=action)
    if facts is not None:
        note["observations"] = list(facts)
    if metrics is not None:
        note["metrics"] = [{"label": label, "value": str(value)} for label, value in metrics]
    if context is not None:
        note["context"] = context


def shown_groups(chart, rows, field):
    matched = []
    for row in rows:
        label = str(row[field])
        for point in chart.get("data", []):
            key = str(point.get("分组", ""))
            if key == label or key.startswith(label + " · "):
                matched.append(row)
                point.update({
                    "视频数": row["videos"], "账号数": row["creators"],
                    "典型播放": row["median_views"], "典型互动率 %": row["median_engagement"],
                    "收藏分享投币/千次播放": row["median_save_share_coin"],
                    "典型作品年龄/天": row["median_age_days"],
                })
                break
    return matched


def candidate(rows, metric, n_field="views_n", creators_field="views_creators", min_creators=1):
    valid = [r for r in rows if r[n_field] >= 10 and r[creators_field] >= min_creators
             and r[metric] is not None and math.isfinite(r[metric])]
    broad = [r for r in valid if r[n_field] >= 30 and r[creators_field] >= 5]
    return max(broad or valid, key=lambda r: r[metric], default=None)


def cohort_fields(chart, frame, groups):
    """Bring outcome and coverage next to a distribution that otherwise only counts."""
    from backend.analytics.service import grouped

    copy = frame.copy()
    copy["business_group"] = groups
    aggregate = grouped(copy, "business_group")
    if aggregate.empty:
        return []
    lookup = {str(row["business_group"]): row for row in aggregate.to_dict("records")}
    for point in chart.get("data", []):
        row = lookup.get(str(point.get("分组")))
        if row:
            point.update({"视频数": row["videos"], "账号数": row["creators"],
                "典型播放": row["median_views"] if row["views_n"] >= 10 else None,
                "典型互动率 %": row["median_engagement"] if row["engagement_n"] >= 10 else None})
    return list(lookup.values())


def add_business_reading(result, accounts, videos, module, scope):
    if videos.empty:
        return
    v = videos
    for chart in result["charts"]:
        title = chart["title"]
        kind = chart["option"].get("series", [{}])[0].get("type")
        if "集中度" in title:
            values = v.views.dropna().sort_values(ascending=False)
            head = max(1, math.ceil(len(values) * .1))
            share = float(values.iloc[:head].sum() / values.sum() * 100)
            concentrated = share - head / len(values) * 100 >= 20
            reading(chart,
                "日常作品和爆款分开复盘，分别安排制作目标。" if concentrated else "先把稳定产出做好，再单独验证高播放内容。",
                f"头部少数作品拿走约 {share:.0f}% 的样本播放，平均成绩容易掩盖大多数作品的真实水平。" if concentrated else "当前样本的播放较少依赖极少数作品，适合先找可以重复交付的内容形式。",
                "日常复盘跟踪典型作品与表现偏弱作品；把高播放作品单独归档，拆解选题、包装和发布背景，再用相近内容复测。",
                context="入样视频经过高播放筛选；这里评估当前样本的依赖程度，不等于账号日常全部投稿的预期表现。")
        elif title == "游戏视频数量分布":
            single = v[v.game.notna() & ~v.game.isin(SCOPE_LABELS)]
            counts = single.game.value_counts()
            if not len(counts):
                continue
            top_names = counts.head(10).index
            groups = single.game.where(single.game.isin(top_names), "其他游戏")
            rows = cohort_fields(chart, single, groups)
            actual = [r for r in rows if r["business_group"] != "其他游戏"]
            best = candidate(actual, "median_views", min_creators=3)
            largest = str(counts.index[0])
            if len(counts) == 1:
                reading(chart, f"这次复盘聚焦 {largest}，下一步要拆内容形式。",
                    "只有一个游戏方向时，视频数量无法告诉我们该做哪类内容；同一游戏内部的表现差异更值得追踪。",
                    "继续按时长、创作者和互动方式拆分，优先找多条作品反复出现的优势。")
            else:
                reading(chart, "选题先区分覆盖与互动目标，再选择赛道。",
                    f"{largest}在样本里覆盖最多" + (f"，但图示游戏中 {best['business_group']} 的典型播放更值得作为覆盖测试的参考。" if best and best['business_group'] != largest else "，这说明样本覆盖较多，尚不能直接推出内容更容易成功。"),
                    "按目标分开筛选：想扩大覆盖就看典型播放，想促成收藏和转发就看对应事件率，再选择相近账号做小批量试验。")
        elif title == "播放量分布：观察长尾":
            values = v.views.dropna()
            skewed = values.median() > 0 and values.mean() / values.median() >= 1.5
            reading(chart, "用多数作品的实际表现安排日常目标，爆款另设突破目标。" if skewed else "用多数作品能达到的水平设定复盘基线。",
                "高播放作品把平均值抬高；如果只汇报平均播放，团队容易高估内容表现的可复制性。" if skewed else "把典型表现与上下波动一起看，比仅看最好的一条更有利于判断制作方案能否复用。",
                "分别记录日常作品的典型播放、偏弱表现和高播放个案；先复测可重复的选题与包装，再提高目标。")
        elif title == "视频时长分布":
            bins = pd.cut(v.duration, [0, 60, 180, 300, 600], right=False,
                labels=["0–60 秒", "60–180 秒", "180–300 秒", "300–600 秒"]).astype("string")
            rows = cohort_fields(chart, v, bins)
            best = candidate(rows, "median_views")
            counts = [(p["分组"], p.get("视频数", 0)) for p in chart["data"]]
            common = max(counts, key=lambda item: item[1])[0]
            reading(chart, "把主流时长做成制作模板，再测试内容节奏。",
                f"样本最常见的是 {common}" + (f"；结合播放表现，{best['business_group']} 可进入同题材的剪辑测试。" if best else "；仅凭数量分布还不足以选出效果更好的时长。"),
                "保持题材和创作者相近，测试不同开场和信息节奏；同时看典型播放与收藏、评论，不以剪短本身作为验收结果。")
        elif title == "创作者粉丝规模":
            bins = pd.cut(v.followers, [0, 1000, 10000, 100000, 1000000, np.inf], right=False,
                labels=["<1千", "1千–1万", "1万–10万", "10万–100万", "≥100万"]).astype("string")
            rows = cohort_fields(chart, v, bins)
            best = candidate(rows, "median_views", min_creators=3)
            reading(chart, "按账号规模建立合作基准，再讨论报价。",
                (f"粉丝 {best['business_group']} 组在图示范围内的典型覆盖较高。" if best else "当前分层的覆盖还不足以比较合作方向。") + "粉丝量和一次爆款都不能代替多条作品的稳定表现。",
                "同一游戏内比较创作者多条作品的典型播放、收藏与分享；拿到报价后，再判断单位覆盖成本是否合适。",
                context="粉丝为当前快照；未纳入合作报价，不能据此认定哪个规模最具性价比。")
        elif title == "视频播放规模分布":
            known = v.views.dropna()
            if len(known):
                million = int(known.ge(1000000).sum())
                share = million / len(known) * 100
                reading(chart, "把百万播放作为单独的突破目标，不与日常产出混在一起。" if share < 50 else "高播放作品较多，更要检查优势能否跨作品复现。",
                    f"当前样本约 {share:.0f}% 的视频达到百万播放；用同一个目标验收所有内容，容易忽略作品所处的不同表现层级。",
                    "按当前账号规模和内容形式分层，分别复盘普通作品与高播放作品；只有重复出现的优势才进入下一轮制作方案。")
        elif title == "账号等级分布":
            levels = accounts.set_index("id").level
            mapped = v.creator_id.map(levels)
            groups = mapped.map(lambda value: str(int(value)) if pd.notna(value) else None).astype("string")
            rows = cohort_fields(chart, v, groups)
            known_levels = accounts.level.dropna()
            common = known_levels.value_counts().index[0] if len(known_levels) else None
            peers = v.loc[v.creator_id.isin(accounts.loc[accounts.level == common, "id"])]
            typical = peers.groupby("creator_id").views.median().dropna()
            spread = len(typical) >= 10 and typical.quantile(.75) > max(typical.quantile(.25), 1) * 2
            reading(chart, "合作筛选以多条作品表现为主，账号等级作为背景。",
                f"同为 {int(common)} 级的账号，多条作品的典型播放仍明显分化；仅凭相同等级，无法为合作方设定相同的覆盖预期。" if spread else "平台等级反映的是账号属性；这张数量分布没有直接证明内容更有传播力或更能促成互动。",
                "先用等级核对样本构成，真正筛选合作方时，改看相同游戏下的多条作品表现、粉丝规模与具体互动行为。",
                metrics=[("有等级信息账号", number(accounts.level.count())), ("可见等级", number(accounts.level.nunique())), ("有作品覆盖的等级", number(len(rows)))])
            if spread:
                chart["insight"]["observations"].append(f"同为 {int(common)} 级的 {len(typical):,} 个账号，先按账号计算典型播放，中间50%账号落在 {number(typical.quantile(.25), True)}–{number(typical.quantile(.75), True)}。")
        elif title == "账号注册年份分布":
            reading(chart, "账号资历是背景信息，不能代替内容经营能力。",
                "注册年份只能说明账号建立时间，无法说明持续活跃程度，也不能还原粉丝或播放的成长过程。",
                "筛选合作方时，结合近期发布、典型播放和收藏分享表现；需要判断成长时，再补连续的账号快照。")
        elif "相关系数矩阵" in title:
            pairs = [row for row in chart["data"] if row["X指标"] != row["Y指标"]]
            strongest = max(pairs, key=lambda row: abs(row["相关系数"]), default=None)
            if strongest and abs(strongest["相关系数"]) >= .4:
                reading(chart, "先把观看规模与目标行为拆开，再找值得复用的内容。",
                    f"{strongest['X指标']}与{strongest['Y指标']}较同步，但高播放或大账号本来就可能带来更多累计事件，单看总量容易高估内容能力。",
                    "先换成每千播放的收藏、分享、投币等指标，再在相近账号规模和作品年龄内比较；从具体行为寻找可复测的内容方向。")
            else:
                reading(chart, "暂时没有一个指标可以替代其他经营目标。",
                    "这些指标之间尚未出现足以支持统一评分的清晰联动；只追一个数字，可能遗漏其他内容价值。",
                    "保留播放、收藏、分享等独立目标，按内容用途分别验收，再用同条件测试验证它们是否能同时改善。")
        elif module == "correlation" and kind == "scatter":
            test = result["test"]
            value = test["coefficient"]
            if value is None or test["n"] < 30:
                reading(chart, "先补齐对照，再决定是否调整内容策略。",
                    "当前可比较的作品或账号较少，还不能凭这张散点图判断一项调整能否稳定改善另一项表现。",
                    "扩大相同题材与相近账号的观察，先复看个案；保留当前方向，待样本更充分后再做小批量对照。")
            elif abs(value) < .4:
                duration_pair = "时长（秒）" in (test["x"], test["y"])
                reading(chart, "优化开场与信息节奏，时长只作为测试变量。" if duration_pair else "两个目标要分开验收，别指望一个数字自动带动另一个。",
                    f"在当前样本里，{test['x']}与{test['y']}没有明显同步变化。" + ("缩短或拉长视频，都不应单独被当作互动增长方案。" if duration_pair else "提高前者是否改善后者，仍需要匹配条件后的内容测试。"),
                    "保持主题和创作者相近，优先测试信息节奏、开场与价值交付；同时跟踪播放和目标互动，分别判断是否改善。")
            else:
                reading(chart, "这组联动可以形成测试假设，暂不能直接变成增长承诺。",
                    f"{test['x']}较高时，{test['y']}通常也{'较高' if value > 0 else '较低'}；但账号规模、作品年龄和题材仍可能共同影响结果。",
                    "先在相同游戏、相近账号规模内复看这组关系，再只改变一个制作因素做小批量测试；不要把总量联动直接归为内容效果。")
        elif module == "comparison":
            compare_reading(chart, result, v)
        elif title in {"视频年龄与累计播放中位数", "视频年龄与互动率中位数"}:
            if "累计播放" in title:
                reading(chart, "新作品验收短期表现，老作品单独复盘长期传播。",
                    "图中比较的是采集时的累计表现，不同年龄的作品经历了不同长度的传播窗口。直接排在一起，可能把等待时间当成制作效果。",
                    "把新发布内容放进相同的发布后观察窗口，再与相近游戏和账号比较；老作品则单独复盘长期传播的选题。")
            else:
                reading(chart, "判断互动是否衰减，需要同一批作品持续跟踪。",
                    "不同年龄组由不同视频组成；当前差异可能来自题材或创作者构成，不能直接解释为同一视频的互动在增长或下滑。",
                    "对新发布内容固定观察窗口，持续记录收藏、分享与评论；先区分内容差异，再决定是否改变互动设计。")
        elif title in {"样本发布时间分布", "每月发布样本量", "每月发布样本的账号数", "发布月份与当前播放量"}:
            month_reading(chart, result, v, accounts)
        elif title in {"投稿时段（北京时间）", "星期 × 时段：样本投稿集中在哪里？"}:
            timing_reading(chart, v)
        elif title == "创作者样本累计播放 TOP 10":
            rows = result["tables"].get("创作者表现", [])[:10]
            shares = []
            for point, creator in zip(chart["data"], rows):
                sample = v.loc[v.creator_id == creator["creator_id"], "views"].dropna()
                weight = float(sample.max() / sample.sum() * 100) if len(sample) and sample.sum() > 0 else None
                point.update({"账号ID": str(creator["creator_id"]), "样本视频": creator["videos"],
                    "单条典型播放": creator["median_views"], "最高单条播放贡献 %": weight})
                if weight is not None:
                    shares.append(weight)
            reliant = sum(weight >= 50 for weight in shares)
            reading(chart, "选合作方前，先分清持续产出与单条爆款。",
                f"榜单里有 {reliant} 个账号的过半播放来自单条作品，累计播放领先未必代表每条都能复现。" if reliant else "累计播放同时受作品数量和高播放个案影响；选合作方时还要看多条作品能否重复达到相近水平。",
                "先核对单条典型播放、最高一条的贡献和作品题材，再挑相同目标的合作方；按当前数据只能评估入样作品表现。")
        elif title == "平均互动率的六项构成":
            complete = v[v.engagement_rate.notna()]
            rates = complete[["likes", "favorites", "shares", "comments", "danmaku", "coins"]].div(complete.views, axis=0).mean()
            total = rates.sum()
            primary = rates.idxmax() if total > 0 else None
            labels = {"likes": "点赞", "favorites": "收藏", "shares": "分享", "comments": "评论", "danmaku": "弹幕", "coins": "投币"}
            reading(chart, "把点赞、愿意保存和愿意转发分开验收。" if primary else "先核对互动字段与播放口径，再比较效果。",
                f"{labels[primary]}是当前最主要的互动贡献，但合并成一个互动率会掩盖具体行为。高点赞不自动意味着高收藏或高转发。" if primary else "当前没有可区分的互动贡献，尚不能据此决定该强化哪类互动。",
                "按内容用途保留独立指标：有用的内容看收藏，传播型内容看分享，社区参与看评论与投币；在同类内容内分别复盘。")
        elif title == "播放与互动率":
            pair = v[["views", "engagement_rate", "save_share_coin_per_1000"]].dropna()
            high = pair[pair.views >= pair.views.quantile(.75)] if len(pair) else pair
            others = pair[pair.views < pair.views.quantile(.75)] if len(pair) else pair
            facts = list(chart["insight"]["observations"])
            if len(high) >= 10 and len(others) >= 10:
                facts.append(f"高播放四分位组的收藏/分享/投币典型事件率为每千播放 {high.save_share_coin_per_1000.median():.2f} 次，其余作品为 {others.save_share_coin_per_1000.median():.2f} 次；每条先合计三项再比较。")
            reading(chart, "传播规模与互动质量，需要两套验收标准。",
                "播放高说明观看规模较大；互动率衡量每次播放对应多少事件。只看其中一个数字，可能漏掉覆盖好但行动弱，或规模小但观众回应更积极的内容。",
                "先按覆盖和目标互动把作品分组：覆盖型内容看典型播放，实用或传播型内容再分别看收藏、分享和投币；从同条件下的优势作品复用做法。",
                facts=facts)
        elif title in {"中文高频词云", "高频词 TOP 20"}:
            words = result["tables"].get("高频词", [])
            expression = "、".join(f"“{word['词语']}”" for word in words[:3])
            counts = result["text_counts"]
            total = sum(counts.values())
            dominant = max(counts, key=counts.get) if total else None
            source = "弹幕" if dominant == "danmaku" else "评论"
            share = counts[dominant] / total * 100 if dominant else 0
            if title == "中文高频词云":
                reading(chart, "把观众熟悉的表达放进创意，但先确认使用场景。",
                    f"{expression}是当前常见表达，可以作为标题和开场语言的复看入口。它们说明有人这样说，不直接证明好评、需求或购买意向。",
                    "回看这些词对应的游戏和原文，区分梗、愿望与具体反馈；确认语境后，再形成两版选题或开场话术做小范围测试。")
            else:
                reading(chart, "先分清是谁在说，再决定把哪种反馈变成选题。",
                    f"当前文本中约 {share:.0f}% 来自{source}，合并词榜更容易受这一类语料影响。出现次数多，不等于更多独立观众提出同一个诉求。",
                    "分别切换评论与弹幕，抽看靠前表达的原文和视频；优先提炼可落到内容上的具体问题，再决定是否写进选题清单。",
                    metrics=[("评论/回复", number(counts['comments'])), ("弹幕", number(counts['danmaku'])), (f"{source}记录占比", f"{share:.1f}%")])
        elif title == "弹幕相对时间轴":
            reading(chart, "先校准视频长度，再判断哪个时段值得加强互动设计。",
                "开头的弹幕总量高，部分原因可能是更多视频都覆盖开头；后半段的总量少，也可能只是较短的视频已经结束。",
                "结合“可覆盖该时段的已采视频数”和下方进度分布再挑片段，优先回看具体互动触发点，不直接把秒数曲线当成观看流失。",
                context="分母只包含有时长内弹幕、且时长可覆盖该分箱起点的视频；末尾不足10秒的区间也包含在内，不是曝光率或留存率。")
        elif title == "弹幕在视频进度中的分布":
            rows = result["tables"].get("弹幕标准化播放位置", [])
            peak = max(rows, key=lambda row: row['danmaku'])
            contributing = peak["有该段弹幕的视频数"]
            broad = contributing / peak["videos"] >= .25
            for point, row in zip(chart["data"], rows):
                point["有该段弹幕的视频数"] = row["有该段弹幕的视频数"]
            reading(chart, f"优先回看 {peak['position']} 的互动触发点，再考虑复用。" if broad else "先拆开造成互动高点的个案，再决定是否复用。",
                f"按视频长度对齐后，这段聚集了更多表达，有 {contributing:,} 条视频在这一段出现弹幕。可从中寻找反复出现的笑点、信息揭示或共同话题。" if broad else f"这个高点只来自 {contributing:,}/{peak['videos']:,} 条有有效弹幕的视频，少量作品可能放大总量；优先研究具体个案更有帮助。",
                "抽查高点片段，记录触发互动的台词、画面或信息交付；在相近题材中只复用一种做法，再看整条视频的播放与目标互动。")
        elif title in {"视频字段缺失率", "账号字段缺失率"}:
            quality_reading(chart, accounts, v)
        else:
            reading(chart, "先核对这张图能回答的业务问题，再决定是否采取行动。",
                "当前图展示的是一个局部切面，尚不足以直接推导稳定的经营方向。",
                "结合相同范围的播放、目标互动与账号覆盖做对照；只有反复出现的差异，才进入下一轮内容测试。")


        if len(videos) < 10 and module != "quality":
            reading(chart, "先做个案复盘，暂不据此调整整体内容策略。",
                f"当前范围只有 {len(videos):,} 条视频，适合回看具体作品；这还不足以判断一种做法能否在更多内容中反复奏效。",
                "先记录个案里的题材、包装和互动触发点，再扩大相同条件下的作品观察；保留假设，暂不扩大投入。")


def compare_reading(chart, result, videos):
    field = result["group"]
    rows = shown_groups(chart, result["tables"].get("分组对比", []), field)
    minimum = 3 if field == "game" else 1
    coverage = candidate(rows, "median_views", min_creators=minimum)
    reaction = candidate(rows, "median_engagement", "engagement_n", "engagement_creators", minimum)
    behavior = candidate(rows, "median_save_share_coin", "save_share_coin_n", "save_share_coin_creators", minimum)
    title = chart["title"]
    if title == "各组播放中位数":
        if not coverage or coverage["median_views"] <= 0:
            reading(chart, "目前还没有足够的传播差异来决定内容优先级。",
                "当前达标组尚未形成可区分的典型播放表现，暂时不宜用这张榜扩大某一方向的投入。",
                "先核对播放字段与作品观察时长，再用同题材的小批量测试建立可比较的基线。")
            return
        key = str(coverage[field])
        metric = number(coverage["median_views"], True)
        highest = max((r for r in rows if r['median_views'] is not None), key=lambda r: r['median_views'], default=coverage)
        smaller = highest[field] != coverage[field] and highest['median_views'] > coverage['median_views']
        reading(chart, f"把 {key} 放入覆盖目标的试验池，先验证能否复制。",
            f"优先看作品与账号覆盖较充分的组，这个方向的典型播放达到 {metric}。" + (f"数值更高的 {highest[field]} 来自较小样本，先列入观察名单。" if smaller else "它适合产生覆盖候选，仍需拆开看组内题材与创作者。"),
            f"先复看 {key} 内多条高表现作品，找反复出现的题材和包装；与相近账号、相近作品年龄的内容做对照，再决定是否扩大。",
            context="候选限于图示组；优先比较至少30条视频、5个账号的组，不足时只作小范围观察。")
    elif title == "各组互动率中位数":
        if not reaction or reaction["median_engagement"] <= 0:
            reading(chart, "当前总互动还不足以区分优先方向。", "有数据并不代表各组已经形成可复现的互动差异。", "先保留具体互动类型，在相近题材中复测；不要用并列或接近零的结果排经营优先级。")
            return
        key = str(reaction[field])
        different = coverage and coverage[field] != reaction[field]
        reading(chart, "总互动领先的方向，未必就是传播领先的方向。" if different else "覆盖和总互动同时较好，仍要核对互动来自哪种行为。",
            f"{key}在样本较充分的图示组里总互动较突出。" + (f"覆盖候选则是 {coverage[field]}；同一个排名无法同时回答两类目标。" if different else "总互动把多种行为合在一起，仍可能主要由点赞贡献。"),
            f"先将 {key} 作为互动目标的候选，再拆收藏、分享与投币；用相同内容目的验收，避免将高点赞自动理解为高传播或高实用价值。")
    elif title == "各组收藏、分享与投币表现":
        if not behavior or behavior["median_save_share_coin"] <= 0:
            reading(chart, "这些组尚未形成可区分的保存、转发与投币表现。", "当前记录不足以指出哪种内容更能促成这三类行为，不能由播放或点赞排名代替判断。", "先确认三项记录完整，再对相同用途的作品做对照，逐项检验是否出现稳定差异。")
            return
        key = str(behavior[field])
        reading(chart, f"想促进保存、转发与投币，可优先复看 {key} 的内容做法。",
            f"这个方向在图示、样本较充分的组里，三类事件的典型合计为每千播放 {behavior['median_save_share_coin']:.1f} 次。" + (f"它与总互动候选 {reaction[field]} 不同，说明只看合并互动榜会漏掉目标行为的差异。" if reaction and reaction[field] != behavior[field] else "这更适合筛选具体行为的候选，仍需回看内容实际提供的价值。"),
            f"从 {key} 抽查多条作品，确认哪些内容值得观众保存或转发；只提炼一种可复用做法，在相同题材内分别验证三项行为。",
            metrics=[("三类事件/千次播放", number(behavior["median_save_share_coin"])), ("有效视频 / 账号", f"{behavior['save_share_coin_n']:,} / {behavior['save_share_coin_creators']:,}")],
            context="每条视频先合计收藏、分享、投币再除以播放，最后取组内中位数；三项均有记录且播放>0才参与，不是人数比例。")
    elif title == "各组播放分布与四分位距":
        valid = [row for row in rows if row["median_views"] is not None and row["median_views"] > 0]
        widest = max(valid, key=lambda row: (row["q75_views"] - row["q25_views"]) / row["median_views"], default=None)
        reading(chart, "播放领先不等于稳定产出，先找组内能重复的内容。",
            f"{widest[field]}组内的作品表现相对分散；同一方向里，选题、包装或账号差异可能比组名本身更值得研究。" if widest and len(valid) > 1 else "同一组仍有表现偏弱、典型和高播放的作品；只拿最好的一条代表全组，容易高估可复制性。",
            "在候选方向内继续按题材、创作者和作品年龄拆分；先找多条作品都能达到的水平，再决定制作规模。")
    elif title == "各组样本量":
        thin = [row for row in rows if row["views_creators"] < 3]
        reading(chart, "比较账号前，先对齐作品数量和观察窗口。" if field == "creator" else "先看证据覆盖，再决定把哪种差异当作经营方向。",
            "同一账号的多条作品适合检验它自己的稳定性，但不能当成多个独立创作者的成功案例。" if field == "creator" else f"图示有 {len(thin)} 组的有效播放来自不足3个账号；这类差异更适合作为个案线索，复制到更多账号前仍需验证。" if thin else "视频量和创作者覆盖共同决定这次观察涵盖了哪些内容；证据较多也不代表可以跳过题材与作品年龄的对照。",
            "先用相近数量、相同发布时间窗口的作品比较；把单一账号的优势与多账号反复出现的优势分开记录。")
    elif title == "各组每千播放互动中位数":
        leaders = []
        for metric in ("收藏", "分享", "投币"):
            cells = [row for row in chart["data"] if row["互动类型"] == metric]
            if cells:
                top = max(cells, key=lambda row: row["每千播放中位数"])
                if top["每千播放中位数"] > 0:
                    leaders.append(f"{metric}可先复看 {top['分组']}")
        reading(chart, "按目标行为挑选内容做法，不用一个总分替代所有目的。",
            "；".join(leaders[:3]) + "。不同互动回答的是不同问题，颜色深也可能只是这种事件本身量级更大。" if leaders else "当前有效格子还没有形成可区分的目标行为优势；留空格子更不应当作互动为零。",
            "把实用型、可分享型和社区参与型内容分别归档；先在同一列、同一内容用途内寻找多条作品共同的做法，再做对照测试。")


def month_reading(chart, result, videos, accounts):
    title = chart["title"]
    rows = result["tables"].get("发布月份队列", [])
    if title == "发布月份与当前播放量":
        eligible = [row for row in rows if row["views_n"] >= 10 and row["median_views"] is not None]
        best = max(eligible, key=lambda row: row["median_views"], default=None)
        reading(chart, "从表现较好的发布批次提炼选题，再用近期内容验证。",
            f"{best['month']}批次的典型播放较高，适合回看当时的题材与账号组合；不同月份的作品又经历了不同的累计曝光时间。" if best else "当前月份的作品还不足以形成稳定的批次对照，暂时不能判断哪种选题值得延续。",
            "从表现较好的批次抽查内容，判断优势来自题材、账号还是时间积累；下一轮用相同发布后窗口测试，确认后再复用。")
    elif title == "每月发布样本的账号数":
        reading(chart, "先判断某月表现来自更多账号，还是少数账号集中投稿。",
            "覆盖的账号多，代表观察来源更分散；但同一账号会跨月出现，这条线也没有包含他们的全部投稿。",
            "把账号数与当月作品数量、典型播放放在一起复盘；只有多个账号都重复出现的内容优势，才作为更广泛的选题候选。")
    else:
        reading(chart, "按发布批次建立复盘清单，优先拆清内容与账号构成。",
            "样本按作品发布时间排列，较新月份出现得更多，可能反映入样结构；不能由数量变化直接推导平台需求或账号经营增长。",
            "先用最近题材和较老题材做分批复盘，核对各月覆盖的账号和内容类型；讨论增长时，再补同一批账号的持续记录。")
    lookup = {row["month"]: row for row in rows}
    for point in chart.get("data", []):
        row = lookup.get(point.get("时点"))
        if row:
            point["每账号入样视频"] = row["videos"] / row["creators"] if row["creators"] else None
            point["占当前账号 %"] = row["creators"] / len(accounts) * 100 if len(accounts) else None


def timing_reading(chart, videos):
    frame = videos.copy()
    local = frame.published_at.dt.tz_convert("Asia/Shanghai")
    frame["hour"] = local.dt.hour
    frame["weekday"] = local.dt.day_of_week
    scope = frame[frame.hour.notna()]
    aggregate = scope.groupby(["weekday", "hour"]).agg(
        videos=("id", "size"), creators=("creator_id", "nunique"),
        views_n=("views", "count"), median_views=("views", "median"),
    )
    if "星期 ×" in chart["title"]:
        lookup = aggregate.to_dict("index")
        days = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        for point in chart["data"]:
            row = lookup.get((days.index(point["星期"]), point["小时"]))
            point["账号数"] = row["creators"] if row else 0
            point["播放有效视频"] = row["views_n"] if row else 0
            point["典型播放（参考）"] = row["median_views"] if row and row["views_n"] >= 10 and row["creators"] >= 3 else None
        reading(chart, "把投稿高峰纳入排期测试，按实际效果决定是否沿用。",
            "视频在某个星期和时段发布得多，只说明样本投稿集中。结合新增的账号覆盖和典型播放参考，才能提出更具体的时段测试假设。",
            "选择一个高峰时段和另一个可执行时段，固定题材与创作者，比较相同发布后窗口的播放及目标互动；确认后再调整排期。")
    else:
        hourly = scope.groupby("hour").agg(videos=("id", "size"), creators=("creator_id", "nunique"), views_n=("views", "count"), median_views=("views", "median"))
        valid = hourly[(hourly.views_n >= 10) & (hourly.creators >= 3)]
        highest_volume = int(hourly.videos.idxmax()) if len(hourly) else None
        highest_views = int(valid.median_views.idxmax()) if len(valid) else None
        for point in chart["data"]:
            hour = int(point["分组"])
            row = hourly.loc[hour] if hour in hourly.index else None
            point["账号数"] = int(row.creators) if row is not None else 0
            point["典型播放（参考）"] = float(row.median_views) if row is not None and row.views_n >= 10 and row.creators >= 3 else None
        reading(chart, "按内容效果选择排期，投稿量只提供测试线索。",
            f"样本投稿更集中在 {highest_volume:02d} 时，而当前累计典型播放较高的时段是 {highest_views:02d} 时；两种信号需要分开看。" if highest_volume is not None and highest_views is not None and highest_volume != highest_views else "投稿数量帮助识别样本节奏，效果仍要结合账号、题材与作品年龄判断，不能由数量直接推出最佳发布时间。",
            "先把几个可执行时段放进小批量对照，固定内容条件和发布后观察时长，用目标表现而不是投稿量来确定后续排期。")


def quality_reading(chart, accounts, videos):
    if chart["title"] == "视频字段缺失率":
        core = ["views", "duration", "likes", "favorites", "shares", "comments", "danmaku", "coins"]
        complete = int(videos[core].notna().all(axis=1).sum())
        pct = complete / len(videos) * 100
        missing_category = int(videos.category.isna().sum())
        reading(chart, "核心效果指标可用，但赛道解释要选对字段。" if pct >= 90 else "先补齐影响效果验收的字段，再讨论内容优劣。",
            f"约 {pct:.0f}% 的视频具备完整的核心效果字段。" + ("分区名称仍有缺失，用它解释赛道差异可能失真；可先核对游戏标签与已有分区ID。" if missing_category else "是否能比较各类内容，还要看分组标签与作品时间信息。"),
            "补数先服务当前决策：优先确认播放与目标互动完整，再完善用于选题分组的标签；不要把缺失记成零来压低某个方向。",
            metrics=[("核心效果完整视频", f"{complete:,} / {len(videos):,}"), ("分区名称缺失", number(missing_category))])
    else:
        known_followers = int(accounts.followers.notna().sum())
        known_time = int(accounts.created_at.notna().sum())
        reading(chart, "可按当前账号规模做分层，但资历与成长判断还需时间证据。" if known_followers else "账号规模信息不足，合作分层先保留判断。",
            f"当前有粉丝规模信息的账号为 {known_followers:,} 个；注册时间可用 {known_time:,} 个。" + ("缺少注册时间时，不能把账号年龄或成长速度当作合作优势。" if known_time < len(accounts) else "注册时间可做背景，但不能替代持续表现。"),
            "先基于多条作品和当前粉丝规模筛选；需要判断成长或持续活跃时，再补连续快照与发布记录，不从一个当前值倒推历史。",
            metrics=[("粉丝规模可用账号", f"{known_followers:,} / {len(accounts):,}"), ("注册时间可用账号", f"{known_time:,} / {len(accounts):,}")])
