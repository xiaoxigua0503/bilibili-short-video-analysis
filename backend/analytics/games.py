"""Conservative, versioned game identification from public video evidence.

Discovery keywords, creator identity and descriptions are deliberately excluded:
these often contain unrelated promotion, contact details or a channel's usual game.
"""

import re
import unicodedata
from functools import lru_cache

from backend.schemas import DEFAULT_KEYWORDS

VERSION = "2026-12-08.2"
ALIASES = {
    name: [name]
    for name in DEFAULT_KEYWORDS
    if name not in {"独立游戏", "游戏评测", "游戏攻略"}
}
ALIASES.update(
    {
        "CSGO": ["CSGO", "CS:GO", "Counter Strike Global Offensive"],
        "CS2": ["CS2", "反恐精英2", "Counter Strike 2"],
        "崩坏星穹铁道": [
            "崩坏星穹铁道",
            "星穹铁道",
            "星铁",
            "崩铁",
            "Honkai Star Rail",
        ],
        "黑神话悟空": ["黑神话悟空", "黑神话", "Black Myth Wukong"],
        "英雄联盟": ["英雄联盟", "LOL", "League of Legends", "LPL", "LCK"],
        "无畏契约": ["无畏契约", "VALORANT", "瓦罗兰特", "VCT", "VCTCN"],
        "我的世界": ["我的世界", "Minecraft", "MC", "Cobblemon", "Pixelmon"],
        "宝可梦": ["宝可梦", "神奇宝贝", "口袋妖怪", "Pokemon"],
        "APEX": ["APEX", "Apex Legends"],
        "DOTA2": ["DOTA2", "刀塔2"],
        "崩坏3": ["崩坏3", "崩坏三", "Honkai Impact 3"],
        "绝地求生": ["绝地求生", "PUBG"],
        "逆水寒": ["逆水寒"],
        "暗区突围": ["暗区突围"],
        "使命召唤手游": ["使命召唤手游", "CODM"],
        "使命召唤": ["使命召唤", "Call of Duty"],
        "猛鬼宿舍": ["猛鬼宿舍", "躺平发育"],
        "火影忍者手游": ["火影忍者手游"],
        "哈利波特魔法觉醒": ["哈利波特魔法觉醒", "哈利波特手游"],
        "明日方舟终末地": ["明日方舟终末地", "终末地", "Arknights Endfield"],
        "重返未来1999": ["重返未来1999", "重返未来"],
        "FGO": ["FGO", "Fate Grand Order", "命运冠位指定"],
        "流放之路2": ["流放之路2", "流放2", "POE2"],
        "流放之路": ["流放之路", "Path of Exile"],
        "暗黑破坏神2": ["暗黑破坏神2", "暗黑2", "Diablo 2"],
        "Friday Night Funkin": ["Friday Night Funkin", "FNF"],
        "蔚蓝": ["Celeste", "蔚蓝"],
        "传说之下": ["Undertale", "传说之下"],
        "热血传奇": ["热血传奇", "盛大传奇"],
        "锈湖": ["锈湖", "绣湖", "Rusty Lake", "Cube Escape", "方块逃脱"],
    }
)
for name in [
    "幻塔",
    "快来当领主",
    "多洛可小镇",
    "战双帕弥什",
    "合金装备崛起复仇",
    "鬼泣5",
    "黎明杀机",
    "苍翼默示录",
    "保卫萝卜",
    "茶杯头",
    "糖豆人",
    "洛克王国世界",
    "洛克王国",
    "第七史诗",
    "死亡细胞",
    "明日之后",
    "火炬之光无限",
    "战争雷霆",
    "幻兽帕鲁",
    "只狼",
    "樱花校园模拟器",
    "完美世界",
    "江湖如梦",
    "后宫秘史",
    "后宫宛如传",
    "爱江山更爱美人",
    "我在大清玩暖暖",
    "崩坏因缘精灵",
    "背包乱斗",
    "绝地鸭卫",
    "奇迹世界起源",
    "天火行动",
    "生化危机",
    "逃离塔科夫",
    "三国杀",
    "云顶之弈",
    "金铲铲之战",
    "穿越火线",
    "地下城与勇士",
    "剑网3",
    "星际争霸2",
    "燕云十六声",
    "鹅鸭杀",
    "蛋仔派对",
    "光遇",
    "碧蓝航线",
    "碧蓝档案",
    "赛马娘",
    "雀魂",
    "第五人格",
    "双人成行",
    "杀戮尖塔",
    "挺进地牢",
    "以撒的结合",
    "雨中冒险2",
    "潜水员戴夫",
]:
    ALIASES.setdefault(name, [name])
ALIASES["地下城与勇士"].append("DNF")
ALIASES["碧蓝档案"].append("蔚蓝档案")
ALIASES["新天龙八部"] = ["新天龙八部", "天龙八部"]
# Suppress parent names only for explicit child titles, never across unrelated games.
PARENTS = {
    "明日方舟终末地": "明日方舟",
    "使命召唤手游": "使命召唤",
    "流放之路2": "流放之路",
    "洛克王国世界": "洛克王国",
}
for name in [
    "暖雪",
    "黑色沙漠",
    "舞立方",
    "异世界慢生活",
    "拳魂觉醒",
    "修仙家族模拟器2",
    "冒险岛",
    "王国保卫战",
    "千棋百计",
    "恐鬼症",
    "全明星街球派对",
    "星海乐章",
    "武侠乂",
    "魔法工艺",
    "全面战争模拟器",
    "月圆之夜",
    "孤山独影",
    "角斗士公会经理",
    "明末渊虚之羽",
    "千禧梦",
    "龙胤立志传",
    "剑灵",
    "海底大猎杀",
    "云上城之歌",
    "少年游",
    "赛博朋克2077",
    "元气骑士",
    "星球重启",
    "魔兽争霸3",
    "魔兽世界",
    "隔离区",
    "王牌战士2",
    "荣耀大天使",
    "汉字魔法",
    "物华弥新",
    "幸存之地",
    "漫威争锋",
    "怪物远征",
    "女神异闻录4",
    "天谕",
    "南宁online",
    "小丑牌",
    "非生物因素",
    "时光之缕",
    "无主之地3",
    "大侠立志传",
    "铁锈战争",
    "诛仙世界",
    "最强蜗牛",
    "疾风骑士",
    "博德之门3",
    "超越善恶2",
    "海洋之剑",
    "咒术师学院",
    "看门狗2",
    "镇魂街天生为王",
    "新天龙八部",
    "甜瓜游乐场",
    "不小心远征队",
    "非匿名指令",
    "现代战舰",
    "星陨计划",
    "孤岛惊魂5",
    "极限国度",
    "天涯明月刀",
    "火炬之光3",
    "纸嫁衣4",
    "迷雾大陆",
    "致命解药",
    "七大罪起源",
    "方程式传奇",
    "宗门志",
    "我们仨",
    "沙漠清洁工",
    "环形战争",
    "古墓丽影9",
    "游荡者弗兰肯斯坦的怪物",
    "冰汽时代",
    "长安幻想",
    "公主连结",
    "绯红结系",
    "咩咩启示录",
    "哥布林维克窃贼大亨",
    "梦幻西游",
    "百面千相",
    "梦幻魔法公主",
    "最后纪元",
    "汉字大冒险",
    "泰坦陨落2",
    "卡拉彼丘",
    "小小英雄",
    "封神幻想世界",
    "龙之谷",
    "动物森友会",
    "克鲁赛德战记",
    "奇怪的RPG",
    "人生重开模拟器",
    "落叶拾取模拟器",
    "模拟城市我是市长",
    "换影循迹",
    "霰弹国王",
    "王朝将军觐见",
    "神将三国",
    "勇敢的哈克",
]:
    ALIASES.setdefault(name, [name])
ALIASES.update(
    {
        "暗黑破坏神4": ["暗黑破坏神4", "暗黑破坏神IV", "暗黑4", "暗黑四", "Diablo IV"],
        "仁王2": ["仁王2", "Nioh2"],
        "师父": ["Sifu"],
        "最后生还者": ["最后生还者", "最后的生还者", "The Last of Us"],
        "彩虹六号围攻": ["彩虹六号围攻", "彩虹6号围攻"],
        "彩虹六号异种": ["彩虹六号异种"],
        "极限竞速地平线5": ["极限竞速地平线5", "Forza Horizon 5"],
        "世界计划": ["世界计划", "PJSK"],
        "邦多利": ["邦多利", "BanG Dream"],
        "小小梦魇": ["小小梦魇", "小小噩梦", "Little Nightmares"],
        "生灵重塑": ["生灵重塑", "Reanimal"],
        "禁闭求生": ["Grounded", "禁闭求生"],
        "绿色地狱": ["Green Hell", "绿色地狱"],
        "Phigros": ["Phigros"],
        "街头霸王6": ["街霸6", "街头霸王6", "Street Fighter 6"],
        "三国谋定天下": ["三国谋定天下"],
        "游戏王大师决斗": ["游戏王MD", "大师决斗", "Master Duel"],
        "Look Outside": ["Look Outside"],
        "Dread Hunger": ["Dread Hunger"],
        "如影随形": ["Loopush"],
        "安全屋": ["Save Room"],
        "RGB冲刺": ["RGB Rush", "RGB冲刺"],
        "不同的笔触": ["Different Strokes", "不同的笔触"],
        "物理排球": ["CrazyVolleyball"],
        "Skul": ["Skul"],
        "Forgive Me Father 2": ["Forgive Me Father 2"],
        "魔法少女小圆Magia Exedra": ["MagiaExedra", "魔圆手游"],
    }
)
ALIASES["王者荣耀"].append("KPL")
ALIASES["和平精英"].append("PEL")
ALIASES["永劫无间"].append("NBPL")
ALIASES["塞尔达传说"].extend(["塞尔达", "王国之泪", "Zelda"])
ALIASES["三角洲行动"].append("三角洲")
ALIASES["DOTA2"].extend(["DOTA", "刀塔"])
ALIASES["黎明觉醒"] = ["黎明觉醒", "黎明觉醒生机"]
ALIASES["小小英雄快递员"] = ["小小英雄快递员"]
PARENTS["小小英雄快递员"] = "小小英雄"
PARENTS["碧蓝档案"] = "蔚蓝"

PATTERNS = {}
for game, aliases in ALIASES.items():
    PATTERNS[game] = []
    for alias in aliases:
        token = re.sub(r"[^\w]", "", unicodedata.normalize("NFKC", alias).casefold())
        pattern = (
            re.compile(
                r"(?<![a-z0-9])"
                + r"[\W_]*".join(map(re.escape, token))
                + r"(?![a-z0-9])"
            )
            if re.fullmatch(r"[a-z0-9]+", token)
            else None
        )
        if token in {"lpl", "lck", "vct", "vctcn", "kpl", "pel", "nbpl"}:
            pattern = re.compile(r"(?<![a-z])" + re.escape(token) + r"(?![a-z])")
        PATTERNS[game].append((alias, token, pattern))

STATUS_LABELS = {
    "identified": "已识别单一游戏",
    "multiple": "标题涉及多个游戏",
    "ambiguous": "标签或上下文冲突待复核",
    "insufficient": "证据不足待复核",
    "inferred": "已按上下文推定主要游戏",
    "multi_game": "多游戏综合内容",
    "non_game": "行业工具或非游戏内容",
}


def normalized(text):
    text = unicodedata.normalize("NFKC", text or "").casefold()
    return re.sub(r"[^\w]", "", text)


# These can also be ordinary words or personal handles. Require an exact tag,
# a quoted title or an unambiguous English alias before using them as game names.
CONTEXTUAL_NAMES = {"蔚蓝", "少年游", "我们仨", "安全屋", "光遇"}
COMPARISON = re.compile(
    r"对比|相比|区别|劲敌|联动|跨界|串台|(?<![a-z])vs(?![a-z])", re.IGNORECASE
)


@lru_cache(maxsize=30000)
def matches(text):
    raw = unicodedata.normalize("NFKC", text or "").casefold()
    compact = normalized(raw)
    found, spans = {}, {}
    for game, patterns in PATTERNS.items():
        game_spans = []
        for alias, token, pattern in patterns:
            if pattern:
                hit = pattern.search(raw)
                # A Latin x connecting a known game to a Chinese title is a
                # collaboration separator, rather than part of a username.
                if not hit and len(token) >= 4:
                    hit = re.search(
                        r"(?<![a-z0-9])" + re.escape(token) + r"(?=x[\u4e00-\u9fff])",
                        raw,
                    )
            else:
                hit = token in compact
            if hit:
                found.setdefault(game, alias)
                game_spans.extend(
                    m.span() for m in re.finditer(re.escape(token), compact)
                )
        if game_spans:
            spans[game] = game_spans
    # Only suppress parent occurrences physically inside a child name. A title
    # comparing the original game with its sequel must keep both candidates.
    for child, parent in PARENTS.items():
        if (
            child in found
            and parent in found
            and all(
                any(cstart <= start and end <= cend for cstart, cend in spans[child])
                for start, end in spans[parent]
            )
        ):
            found.pop(parent)
    return found


def _title_hits(title, exact_tag_games):
    hits = dict(matches(title))
    compact = normalized(title)
    if re.search(r"最新视频.*(?:上线|来袭|关注)|新作上线.*快来", title):
        return {}
    for game in list(hits):
        alias = hits[game]
        # Game words embedded in a Latin-suffixed handle are not title evidence.
        if not re.search(r"[a-z]", alias, re.IGNORECASE) and re.search(
            re.escape(normalized(alias)) + r"[a-z]+的", compact
        ):
            hits.pop(game)
            continue
        if game not in CONTEXTUAL_NAMES or game in exact_tag_games:
            continue
        aliases = ALIASES[game]
        quoted = any(
            re.search(
                r"[《【\[]\s*" + re.escape(alias) + r"\s*[》】\]]", title, re.IGNORECASE
            )
            for alias in aliases
        )
        english = any(
            re.search(r"[a-z]", alias, re.IGNORECASE) and normalized(alias) in compact
            for alias in aliases
        )
        game_context = any(
            re.search(
                r"(?:游戏评测|手游评测)\s*" + re.escape(alias) + r"(?:\s|$)", title
            )
            or re.search(re.escape(alias) + r"手游", title)
            for alias in aliases
        )
        if not quoted and not english and not game_context:
            hits.pop(game)
    return hits


def classify_game(title, tags=None):
    title = title if isinstance(title, str) else ""
    tags = [t for t in (tags or []) if isinstance(t, str)]
    tag_hits, campaign_hits, evidence = {}, {}, []
    exact_tag_games = set()
    for tag in tags:
        if unicodedata.normalize("NFKC", tag).lstrip().startswith("发现《"):
            continue
        hits = matches(tag)
        weak = any(
            s in tag.casefold()
            for s in ["激励", "创作", "应援", "gametips", "公测", "征稿"]
        )
        (campaign_hits if weak else tag_hits).update(hits)
        if not weak:
            exact_tag_games.update(
                game
                for game in hits
                if any(normalized(tag) == normalized(alias) for alias in ALIASES[game])
            )
        evidence.extend(
            {
                "source": "campaign_tag" if weak else "tag",
                "text": tag,
                "game": g,
                "alias": alias,
            }
            for g, alias in hits.items()
        )
    title_hits = _title_hits(title, exact_tag_games)
    evidence = [
        {"source": "title", "text": title, "game": g, "alias": alias}
        for g, alias in title_hits.items()
    ] + evidence
    chosen = dict(title_hits or tag_hits)
    basis = (
        "title"
        if title_hits
        else "tags"
        if tag_hits
        else "campaign_only"
        if campaign_hits
        else "none"
    )
    reason = "single_title_game" if title_hits else "single_tag_game"

    # Specific mod evidence identifies the host game even when the title only
    # mentions Pokémon. Generic Minecraft + Pokémon tags alone remain ambiguous.
    fragments = [normalized(text) for text in [title, *tags]]
    all_hits = {**tag_hits, **title_hits}
    pokemon_mod = (
        "我的世界" in all_hits
        and "宝可梦" in all_hits
        and any(
            marker in fragment
            for fragment in fragments
            for marker in [
                "cobblemon",
                "pixelmon",
                "方块宝可梦",
                "我的世界神奇宝贝",
                "我的世界宝可梦",
                "宝可梦整合包",
                "神奇宝贝整合包",
            ]
        )
        and not COMPARISON.search(title)
    )
    if pokemon_mod and set(chosen) <= {"我的世界", "宝可梦"}:
        chosen = {"我的世界": all_hits["我的世界"]}
        basis, reason = "mod_context", "minecraft_pokemon_mod"
    elif title_hits and COMPARISON.search(title) and set(tag_hits) - set(title_hits):
        # A rival mentioned in the title is not necessarily the video's subject.
        chosen.update(tag_hits)
        reason = "title_tag_context_conflict"
    elif set(chosen) == {"宝可梦"} and "我的世界" in tag_hits:
        chosen.update({"我的世界": tag_hits["我的世界"]})
        reason = "possible_minecraft_mod"

    if basis == "tags":
        # General franchise tags accompany specific child tags on the platform.
        for child, parent in PARENTS.items():
            if child in chosen:
                chosen.pop(parent, None)
    games = sorted(chosen)
    if len(games) == 1:
        status = "identified"
    elif len(games) > 1:
        status = (
            "multiple"
            if len(title_hits) > 1 and reason != "title_tag_context_conflict"
            else "ambiguous"
        )
        if reason in {"single_title_game", "single_tag_game"}:
            reason = (
                "multiple_title_games" if status == "multiple" else "conflicting_tags"
            )
    else:
        status = "insufficient"
        reason = "campaign_only" if campaign_hits else "no_game_evidence"
    return {
        "version": VERSION,
        "status": status,
        "game": games[0] if status == "identified" else None,
        "candidates": games,
        "basis": basis,
        "reason": reason,
        "evidence": evidence,
    }
