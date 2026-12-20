import { Search, SlidersHorizontal, X } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { useEffect, useState } from "react";
import type { Options } from "../types";
export default function Filters({ options }: { options: Options | null }) {
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") || "");
  const [more, setMore] = useState(false);
  useEffect(() => setQ(params.get("q") || ""), [params]);
  function update(key: string, value: string) {
    setParams((p) => {
      const next = new URLSearchParams(p);
      value ? next.set(key, value) : next.delete(key);
      next.delete("page");
      return next;
    });
  }
  const active = [
    "q",
    "game",
    "category",
    "start",
    "end",
    "min_duration",
    "max_duration",
    "min_views",
    "creator_id",
  ].filter((k) => params.has(k)).length;
  return (
    <div className="filter-wrapper">
      <form
        className="filter-bar"
        onSubmit={(e) => {
          e.preventDefault();
          update("q", q);
        }}
      >
        <div className="search-input">
          <Search size={17} />
          <input
            aria-label="搜索视频或创作者"
            placeholder="搜索视频、BV 号或创作者…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          {q && (
            <button
              type="button"
              aria-label="清空搜索"
              onClick={() => {
                setQ("");
                update("q", "");
              }}
            >
              <X size={14} />
            </button>
          )}
        </div>
        <select
          aria-label="游戏筛选"
          value={params.get("game") || ""}
          onChange={(e) => update("game", e.target.value)}
        >
          <option value="">全部游戏</option>
          <option value="__missing__">未识别具体游戏</option>
          {options?.games.map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
        <select
          aria-label="分区筛选"
          value={params.get("category") || ""}
          onChange={(e) => update("category", e.target.value)}
        >
          <option value="">全部分区</option>
          <option value="__missing__">平台未返回分区名称</option>
          {options?.category_ids?.map((id) => (
            <option key={`tid:${id}`} value={`tid:${id}`}>
              分区 ID {id}（采集证据）
            </option>
          ))}
          {options?.categories.map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
        <button
          type="button"
          className={`btn subtle ${more ? "selected" : ""}`}
          onClick={() => setMore(!more)}
        >
          <SlidersHorizontal size={15} />
          更多筛选{active > 0 && <span className="count-bubble">{active}</span>}
        </button>
        <button className="btn primary">查询</button>
      </form>
      {more && (
        <div className="advanced-filters">
          <label>
            开始日期
            <input
              type="date"
              value={params.get("start") || ""}
              onChange={(e) => update("start", e.target.value)}
            />
          </label>
          <label>
            结束日期
            <input
              type="date"
              value={params.get("end") || ""}
              onChange={(e) => update("end", e.target.value)}
            />
          </label>
          <label>
            最小时长 / 秒
            <input
              type="number"
              min="0"
              max="599"
              value={params.get("min_duration") || ""}
              onChange={(e) => update("min_duration", e.target.value)}
            />
          </label>
          <label>
            最大时长 / 秒
            <input
              type="number"
              min="1"
              max="599"
              value={params.get("max_duration") || ""}
              onChange={(e) => update("max_duration", e.target.value)}
            />
          </label>
          <label>
            最低播放量
            <input
              type="number"
              min="0"
              value={params.get("min_views") || ""}
              onChange={(e) => update("min_views", e.target.value)}
            />
          </label>
          <button className="btn" onClick={() => setParams({})}>
            重置筛选
          </button>
        </div>
      )}
    </div>
  );
}
