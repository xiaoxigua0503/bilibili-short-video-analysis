from typing import Literal
from pydantic import BaseModel, Field, field_validator
from backend.config import settings

DEFAULT_KEYWORDS = [
    "原神",
    "英雄联盟",
    "王者荣耀",
    "黑神话悟空",
    "崩坏星穹铁道",
    "绝区零",
    "三角洲行动",
    "无畏契约",
    "CS2",
    "我的世界",
    "明日方舟",
    "鸣潮",
    "第五人格",
    "和平精英",
    "永劫无间",
    "炉石传说",
    "阴阳师",
    "植物大战僵尸",
    "艾尔登法环",
    "怪物猎人",
    "星露谷物语",
    "泰拉瑞亚",
    "饥荒",
    "塞尔达传说",
    "宝可梦",
    "DOTA2",
    "守望先锋",
    "APEX",
    "空洞骑士",
    "独立游戏",
    "游戏评测",
    "游戏攻略",
]


class JobConfig(BaseModel):
    keywords: list[str] = Field(
        default_factory=lambda: DEFAULT_KEYWORDS.copy(), min_length=1, max_length=100
    )
    pages_per_keyword: int = Field(10, ge=1, le=50)
    target_accounts: Literal[500] = 500
    target_videos: Literal[5000] = 5000
    interval: float = Field(
        default_factory=lambda: settings.crawler_interval, ge=3, le=120, validate_default=True
    )
    mode: str = Field("discover", pattern="^(discover|enrich|texts)$")
    headless: bool = False
    max_items: int = Field(5000, ge=1, le=20000)
    collect_comments: bool = False
    collect_danmaku: bool = False

    @field_validator("keywords")
    @classmethod
    def clean_keywords(cls, value):
        cleaned = list(dict.fromkeys(x.strip() for x in value if x.strip()))
        if not cleaned or any(len(x) > 60 for x in cleaned):
            raise ValueError("请输入 1–100 个关键词，每个不超过 60 字")
        return cleaned
