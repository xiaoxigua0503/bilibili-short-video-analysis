import { useEffect, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Download,
  Search,
} from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { Options, PageData, Row } from "../types";
import {
  DataTable,
  Empty,
  ErrorState,
  Loading,
  PageHeader,
  Panel,
} from "../components/UI";
import Filters from "../components/Filters";
import RecordDetail from "../components/RecordDetail";
import { labels, number } from "../utils/format";
export default function Explorer({ kind }: { kind: "accounts" | "videos" }) {
  const [params, setParams] = useSearchParams();
  const query = params.toString();
  const { data, error, loading, refresh } = useApi<PageData>(
    `/${kind}?${query}`,
  );
  const { data: options } = useApi<Options>("/options");
  const [search, setSearch] = useState(params.get("q") || "");
  const [selected, setSelected] = useState<Row | null>(null);
  const isAccount = kind === "accounts";
  useEffect(() => setSearch(params.get("q") || ""), [params]);
  useEffect(() => {
    if (search === (params.get("q") || "")) return;
    const t = setTimeout(() => update("q", search), 400);
    return () => clearTimeout(t);
  }, [search, params]);
  useEffect(() => {
    if (!selected) return;
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSelected(null);
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [selected]);
  const page = Number(params.get("page") || 1);
  const size = Number(params.get("page_size") || 20);
  const update = (key: string, value: string) =>
    setParams((p) => {
      const next = new URLSearchParams(p);
      value ? next.set(key, value) : next.delete(key);
      if (key !== "page") next.delete("page");
      return next;
    });
  return (
    <>
      <PageHeader
        title={isAccount ? "账号数据库" : "视频数据库"}
        description={
          isAccount
            ? "发现游戏内容背后的创作者，构建可追溯的账号样本。"
            : "探索游戏短视频样本，查看传播表现与互动指标。"
        }
        actions={
          <a className="btn primary" href={`/api/export/${kind}?${query}`}>
            <Download size={15} />
            导出筛选结果
          </a>
        }
      />
      {isAccount ? (
        <form
          className="filter-bar account-filters"
          onSubmit={(e) => {
            e.preventDefault();
            update("q", search);
          }}
        >
          <div className="search-input">
            <Search size={17} />
            <input
              aria-label="搜索账号"
              placeholder="搜索账号名称或 ID…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <label>
            最低粉丝
            <input
              aria-label="最低粉丝"
              type="number"
              min="0"
              value={params.get("min_followers") || ""}
              onChange={(e) => update("min_followers", e.target.value)}
            />
          </label>
          <label>
            最高粉丝
            <input
              aria-label="最高粉丝"
              type="number"
              min="0"
              value={params.get("max_followers") || ""}
              onChange={(e) => update("max_followers", e.target.value)}
            />
          </label>
          <select
            aria-label="认证筛选"
            value={params.get("verified") || ""}
            onChange={(e) => update("verified", e.target.value)}
          >
            <option value="">全部认证状态</option>
            <option value="true">已获取认证</option>
          </select>
          <button className="btn primary">查询</button>
          <button type="button" className="btn" onClick={() => setParams({})}>
            重置
          </button>
        </form>
      ) : (
        <Filters options={options} />
      )}
      <Panel
        title={isAccount ? "游戏创作者档案" : "游戏短视频档案"}
        subtitle={`共 ${number(data?.total)} 条记录 · 点击行查看完整字段`}
        actions={
          <div className="table-controls">
            <select
              aria-label="排序字段"
              value={params.get("sort") || (isAccount ? "followers" : "views")}
              onChange={(e) => update("sort", e.target.value)}
            >
              {(isAccount
                ? ["followers", "video_count", "collected_at", "id"]
                : [
                    "views",
                    "likes",
                    "comments",
                    "duration",
                    "published_at",
                    "collected_at",
                  ]
              ).map((k) => (
                <option key={k} value={k}>
                  {labels[k] || k}
                </option>
              ))}
            </select>
            <select
              aria-label="排序方向"
              value={params.get("direction") || "desc"}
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
              isAccount
                ? [
                    "name",
                    "id",
                    "verification",
                    "level",
                    "followers",
                    "video_count",
                    "collected_videos",
                    "collected_at",
                  ]
                : [
                    "title",
                    "creator_name",
                    "game",
                    "category",
                    "duration",
                    "views",
                    "likes",
                    "comments",
                    "published_at",
                  ]
            }
            onRow={setSelected}
          />
        ) : (
          <Empty />
        )}
        <div className="pagination">
          <span>
            每页{" "}
            <select
              aria-label="每页记录数"
              value={size}
              onChange={(e) => update("page_size", e.target.value)}
            >
              {[20, 50, 100].map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>{" "}
            条
          </span>
          <div>
            <span>
              第 {page} 页 / 共{" "}
              {Math.max(1, Math.ceil((data?.total || 0) / size))} 页
            </span>
            <button
              className="icon-btn"
              aria-label="上一页"
              disabled={page <= 1 || loading}
              onClick={() => update("page", String(page - 1))}
            >
              <ChevronLeft size={17} />
            </button>
            <button
              className="icon-btn"
              aria-label="下一页"
              disabled={page * size >= (data?.total || 0) || loading}
              onClick={() => update("page", String(page + 1))}
            >
              <ChevronRight size={17} />
            </button>
          </div>
        </div>
      </Panel>
      {(selected || params.get("detail")) && (
        <RecordDetail
          kind={kind}
          id={String(params.get("detail") || selected?.id)}
          close={() => {
            setSelected(null);
            update("detail", "");
          }}
        />
      )}
    </>
  );
}
