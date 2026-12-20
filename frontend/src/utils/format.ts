export function number(value: unknown, compact = false): string {
  if (value === null || value === undefined || value === "") return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  if (compact && Math.abs(n) >= 1e8) return `${(n / 1e8).toFixed(2)}亿`;
  if (compact && Math.abs(n) >= 1e4) return `${(n / 1e4).toFixed(1)}万`;
  return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 }).format(n);
}
export function date(value: unknown): string {
  if (!value) return "—";
  const d = new Date(String(value));
  return Number.isNaN(d.getTime())
    ? "—"
    : d.toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });
}
export function shortDate(value: unknown): string {
  return value
    ? new Date(String(value)).toLocaleDateString("zh-CN", {
        timeZone: "Asia/Shanghai",
      })
    : "—";
}
export const labels: Record<string, string> = {
  avatar: "头像",
  profile_url: "主页链接",
  description: "简介",
  following: "关注数",
  total_likes: "账号总获赞",
  thumbnail: "封面",
  qualification: "资格证据",
  metadata_extra: "其他公开元数据",
  parent_id: "父评论 ID",
  root_id: "根评论 ID",
  reply_count: "回复数",
  dataset: "数据集",
  available: "可用数",
  percent: "完整率 %",
  completed: "完成数",
  id: "记录 ID",
  content: "内容",
  video_id: "关联视频 BV",
  video_title: "关联视频",
  comment_type: "评论类型",
  offset_seconds: "播放位置 / 秒",
  mode: "弹幕模式",
  color: "颜色 RGB",
  collected_comments: "已采评论（含回复）",
  collected_danmaku: "已采弹幕",
  aid: "AV ID",
  cid: "CID",
  creator_id: "账号 ID",
  title: "视频标题",
  name: "创作者",
  creator_name: "创作者",
  game: "游戏",
  category: "平台分区",
  views: "播放量",
  likes: "点赞",
  favorites: "收藏",
  shares: "分享",
  comments: "评论",
  danmaku: "弹幕",
  coins: "投币",
  duration: "时长 / 秒",
  published_at: "发布时间",
  followers: "粉丝数",
  video_count: "平台投稿数",
  collected_videos: "已采视频",
  verification: "认证信息",
  level: "等级",
  tags: "标签",
  created_at: "建立时间",
  collected_at: "采集时间",
  enriched_at: "补全时间",
  source: "来源",
  url: "链接",
  gaming_evidence: "游戏分区证据",
  views_creators: "播放有效账号数",
  engagement_creators: "互动有效账号数",
  candidates: "候选游戏",
  status: "状态",
  pct: "占比 %",
  comparison_eligible: "达到比较门槛",
  median_engagement: "互动率中位数 %",
  median_age_days: "视频年龄中位数 / 天",
  age_group: "采集时视频年龄",
  q25_views: "播放 P25",
  q75_views: "播放 P75",
  median_rate: "每千播放事件中位数",
  metric: "指标",
  n: "有效样本",
  missing: "缺失数",
  mean: "均值",
  median: "中位数",
  std: "标准差",
  min: "最小值",
  q25: "25% 分位",
  q75: "75% 分位",
  max: "最大值",
  videos: "视频数",
  creators: "账号数",
  creator: "账号",
  views_n: "播放有效数",
  mean_rate: "平均贡献 / 百分点",
  mean_views: "平均播放",
  median_views: "播放中位数",
  mean_engagement: "平均互动率 %",
  engagement_n: "互动率有效数",
  engagement_rate: "互动率 %",
  duration_group: "时长组",
  creator_size: "粉丝规模",
  month: "发布月份",
  total_views: "累计播放",
  field: "字段",
  total: "样本量",
  missing_pct: "缺失率 %",
};
export function downloadTable(rows: Record<string, unknown>[], name: string) {
  if (!rows.length) return;
  const keys = Object.keys(rows[0]);
  const cell = (v: unknown) => {
    let s = v == null ? "" : Array.isArray(v) ? v.join("、") : String(v);
    if (/^[\s]*[=+\-@]/.test(s)) s = "'" + s;
    return '"' + s.replaceAll('"', '""') + '"';
  };
  const blob = new Blob(
    [
      "\ufeff" +
        [
          keys.map((k) => cell(labels[k] || k)).join(","),
          ...rows.map((r) => keys.map((k) => cell(r[k])).join(",")),
        ].join("\r\n"),
    ],
    { type: "text/csv;charset=utf-8;" },
  );
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `analysis-${name}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

