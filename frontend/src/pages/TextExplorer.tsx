import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Download } from "lucide-react";
import { useApi } from "../hooks/useApi";
import type { ChartData, Options, PageData, Row } from "../types";
import {
  DataTable,
  Empty,
  ErrorState,
  Loading,
  Metric,
  PageHeader,
  Panel,
  Pagination,
} from "../components/UI";
import RecordDetail from "../components/RecordDetail";
import Chart from "../components/Chart";
import { labels, number } from "../utils/format";
export default function TextExplorer({
  kind,
}: {
  kind: "comments" | "danmaku";
}) {
  const comments = kind === "comments";
  const [params, setParams] = useSearchParams();
  const query = new URLSearchParams(params);
  query.delete("detail");
  const qs = query.toString();
  const filters = new URLSearchParams(query);
  ["page", "page_size", "sort", "direction"].forEach((k) => filters.delete(k));
  const fq = filters.toString();
  const { data, error, loading, refresh } = useApi<PageData>(
    `/assets/${kind}?${qs}`,
  );
  const stats = useApi<Row>(`/assets/${kind}/stats?${fq}`);
  const { data: options } = useApi<Options>("/options");
  const [search, setSearch] = useState(params.get("q") || "");
  const update = (key: string, value: string) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      value ? next.set(key, value) : next.delete(key);
      if (key !== "page") next.delete("page");
      return next;
    });
  useEffect(() => setSearch(params.get("q") || ""), [params]);
  useEffect(() => {
    if (search === (params.get("q") || "")) return;
    const t = setTimeout(() => update("q", search), 400);
    return () => clearTimeout(t);
  }, [search, params]);
  const sort = params.get("sort") || "collected_at";
  const direction = params.get("direction") || "desc";
  const sorts = comments
    ? ["collected_at", "published_at", "likes", "reply_count", "id"]
    : ["collected_at", "published_at", "offset_seconds", "id"];
  const field = (key: string, title: string, type = "text") => (
    <label key={key}>
      {title}
      <input
        aria-label={title}
        type={type}
        min={type === "number" ? 0 : undefined}
        step={key.includes("offset") ? "any" : undefined}
        value={params.get(key) || ""}
        onChange={(e) => update(key, e.target.value)}
      />
    </label>
  );
  const s = stats.data;
  return (
    <>
      <PageHeader
        title={comments ? "评论数据库" : "弹幕数据库"}
        description=""
        actions={
          <a className="btn primary" href={`/api/assets/${kind}/export?${fq}`}>
            <Download size={15} />
            导出筛选结果
          </a>
        }
      />
      {stats.error ? (
        <ErrorState message={stats.error} retry={stats.refresh} />
      ) : (
        <div className="asset-metrics">
          {(comments
            ? [
                ["已采评论（含回复）", s?.total],
                ["顶层评论", s?.top_level],
                ["嵌套回复", s?.replies],
                ["覆盖视频", s?.covered_videos],
              ]
            : [
                ["已采集弹幕", s?.total],
                ["覆盖视频", s?.covered_videos],
                ["每覆盖视频平均弹幕", s?.average_per_covered_video],
                ["平台报告弹幕累计", s?.platform_reported],
              ]
          ).map(([label, value]) => (
            <Metric
              key={String(label)}
              label={String(label)}
              value={number(value)}
              detail={
                String(label).includes("平台")
                  ? `${number(s?.platform_known_videos)} / ${number(s?.scope_videos)} 条视频计数已知`
                  : "当前文本筛选范围 · 实时数据库记录"
              }
            />
          ))}
        </div>
      )}
      <Panel
        title="筛选与排序"
        subtitle="文本发布日期按北京时间筛选；未知值不等于零。"
      >
        <div className="asset-filters">
          <label className="asset-search">
            内容搜索
            <input
              aria-label="搜索文本内容"
              placeholder="输入评论或弹幕内容…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
          <label>
            创作者
            <select
              aria-label="创作者筛选"
              value={params.get("creator_id") || ""}
              onChange={(e) => update("creator_id", e.target.value)}
            >
              <option value="">全部频道</option>
              {options?.accounts?.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          </label>
          {field("video_id", "视频 BV 号")}
          {["game", "category"].map((k) => (
            <label key={k}>
              {k === "game" ? "游戏" : "平台分区"}
              <select
                aria-label={k === "game" ? "游戏筛选" : "分区筛选"}
                value={params.get(k) || ""}
                onChange={(e) => update(k, e.target.value)}
              >
                <option value="">全部{k === "game" ? "游戏" : "分区"}</option>
                <option value="__missing__">
                  {k === "game" ? "未识别具体游戏" : "平台未返回分区名称"}
                </option>
                {k === "category" &&
                  options?.category_ids?.map((id) => (
                    <option key={id} value={`tid:${id}`}>
                      分区 ID {id}（采集证据）
                    </option>
                  ))}
                {(k === "game" ? options?.games : options?.categories)?.map(
                  (v) => (
                    <option key={v}>{v}</option>
                  ),
                )}
              </select>
            </label>
          ))}
          {field("start", "发布日期起", "date")}
          {field("end", "发布日期止", "date")}
          {comments ? (
            <>
              {field("min_likes", "最低点赞", "number")}
              {field("max_likes", "最高点赞", "number")}
              <label>
                评论类型
                <select
                  aria-label="评论类型"
                  value={params.get("comment_type") || "all"}
                  onChange={(e) => update("comment_type", e.target.value)}
                >
                  <option value="all">评论与回复</option>
                  <option value="top">顶层评论</option>
                  <option value="reply">嵌套回复</option>
                </select>
              </label>
            </>
          ) : (
            <>
              {field("min_offset", "播放位置起 / 秒", "number")}
              {field("max_offset", "播放位置止 / 秒", "number")}
            </>
          )}
          <button className="btn" onClick={() => setParams({})}>
            重置筛选
          </button>
        </div>
      </Panel>
      <Panel
        title={comments ? "评论与回复记录" : "弹幕记录"}
        subtitle={`共 ${number(data?.total)} 条 · 点击记录查看关系与完整元数据`}
        actions={
          <div className="table-controls">
            <select
              aria-label="排序字段"
              value={sort}
              onChange={(e) => update("sort", e.target.value)}
            >
              {sorts.map((k) => (
                <option value={k} key={k}>
                  {labels[k] || k}
                </option>
              ))}
            </select>
            <select
              aria-label="排序方向"
              value={direction}
              onChange={(e) => update("direction", e.target.value)}
            >
              <option value="desc">降序</option>
              <option value="asc">升序</option>
            </select>
          </div>
        }
      >
        {loading ? (
          <Loading />
        ) : error ? (
          <ErrorState message={error} retry={refresh} />
        ) : data?.items.length ? (
          <DataTable
            rows={data.items}
            columns={
              comments
                ? [
                    "content",
                    "video_title",
                    "creator_name",
                    "published_at",
                    "likes",
                    "reply_count",
                    "comment_type",
                  ]
                : [
                    "content",
                    "video_title",
                    "creator_name",
                    "offset_seconds",
                    "published_at",
                    "cid",
                    "mode",
                    "color",
                  ]
            }
            onRow={(row) => update("detail", String(row.id))}
            sort={sort}
            direction={direction}
            sortableColumns={sorts}
            onSort={(key) => {
              if (sorts.includes(key)) {
                setParams((prev) => {
                  const n = new URLSearchParams(prev);
                  n.set("sort", key);
                  n.set(
                    "direction",
                    sort === key && direction === "desc" ? "asc" : "desc",
                  );
                  n.delete("page");
                  return n;
                });
              }
            }}
          />
        ) : (
          <Empty
            title="暂无已采集文本记录"
            description="当前筛选没有匹配记录。"
          />
        )}
        <Pagination
          page={Number(params.get("page") || 1)}
          size={Number(params.get("page_size") || 20)}
          total={data?.total || 0}
          loading={loading}
          update={update}
        />
      </Panel>
      {!comments && <Timeline query={fq} />}
      {params.get("detail") && (
        <RecordDetail
          kind={kind}
          id={params.get("detail")!}
          close={() => update("detail", "")}
        />
      )}
    </>
  );
}
function Timeline({ query }: { query: string }) {
  const { data, error, loading, refresh } = useApi<{ chart: ChartData | null }>(
    `/assets/danmaku/timeline?${query}`,
  );
  return loading ? (
    <Loading />
  ) : error ? (
    <ErrorState message={error} retry={refresh} />
  ) : data?.chart ? (
    <Chart chart={data.chart} />
  ) : null;
}
