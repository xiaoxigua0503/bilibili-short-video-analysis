import { type ReactNode, useState, useEffect } from "react";
import {
  AlertCircle,
  Database,
  Download,
  LoaderCircle,
  RefreshCw,
} from "lucide-react";
import {
  labels,
  number,
  downloadTable,
  date,
} from "../utils/format";
import type { Row } from "../types";
export function Loading() {
  return (
    <div className="state">
      <LoaderCircle className="spin" size={28} />
      <b>加载中</b>
    </div>
  );
}
export function ErrorState({
  message,
  retry,
}: {
  message: string;
  retry: () => void;
}) {
  return (
    <div className="state error">
      <AlertCircle size={30} />
      <b>暂时无法加载</b>
      <p>{message}</p>
      <button className="btn" onClick={retry}>
        <RefreshCw size={15} />
        重新加载
      </button>
    </div>
  );
}
export function Empty({
  title = "暂无符合条件的数据",
  description = "当前数据集中没有匹配记录，请调整筛选条件。",
}: {
  title?: string;
  description?: string;
}) {
  return (
    <div className="state empty">
      <div className="empty-icon">
        <Database size={29} />
      </div>
      <b>{title}</b>
      <p>{description}</p>
    </div>
  );
}
export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description: string;
  actions?: ReactNode;
}) {
  return (
    <div className="page-heading">
      <div>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      <div className="heading-actions">{actions}</div>
    </div>
  );
}
export function Panel({
  title,
  subtitle,
  actions,
  children,
  className = "",
}: {
  title?: string;
  subtitle?: string;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`panel ${className}`}>
      {title && (
        <div className="panel-heading">
          <div>
            <h2>{title}</h2>
            {subtitle && <p>{subtitle}</p>}
          </div>
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}
export function Metric({
  label,
  value,
  detail,
}: {
  label: string;
  value: ReactNode;
  detail: ReactNode;
}) {
  return (
    <div className="metric-card">
      <div className="metric-top">
        <span>{label}</span>

      </div>
      <strong>{value}</strong>
      <div className="metric-detail">{detail}</div>
    </div>
  );
}
export function DataTable({
  rows,
  columns,
  onRow,
  sort,
  direction,
  onSort,
  sortableColumns,
}: {
  rows: Row[];
  columns?: string[];
  onRow?: (row: Row) => void;
  sort?: string;
  direction?: string;
  onSort?: (key: string) => void;
  sortableColumns?: string[];
}) {
  const keys = columns || (rows[0] ? Object.keys(rows[0]) : []);
  if (!rows.length) return <Empty />;
  const render = (v: unknown, k: string) => {
    if (v == null) return <span className="null">—</span>;
    if (v === "") return <span className="null">平台未填写</span>;
    if (k === "field") return labels[String(v)] || String(v);
    if (k === "dataset")
      return (
        (
          {
            accounts: "账号",
            videos: "视频",
            candidates: "候选账号",
            comments: "评论",
            danmaku: "弹幕",
          } as Record<string, string>
        )[String(v)] || String(v)
      );
    if (k === "url")
      return (
        <a
          href={String(v)}
          target="_blank"
          rel="noreferrer"
          className="text-link"
          onClick={(e) => e.stopPropagation()}
        >
          查看 ↗
        </a>
      );
    if (k.endsWith("_at")) return date(v);
    if (Array.isArray(v))
      return (
        <span className="tags">
          {v.slice(0, 3).map((s, i) => (
            <span key={i}>{String(s)}</span>
          ))}
        </span>
      );
    if (typeof v === "number") return number(v);
    if (typeof v === "object") return JSON.stringify(v);
    return String(v);
  };
  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            {keys.map((k) => (
              <th
                key={k}
                aria-sort={
                  sort === k
                    ? direction === "asc"
                      ? "ascending"
                      : "descending"
                    : undefined
                }
              >
                {onSort && (!sortableColumns || sortableColumns.includes(k)) ? (
                  <button className="sort-heading" onClick={() => onSort(k)}>
                    {labels[k] || k}
                    {sort === k ? (direction === "asc" ? " ↑" : " ↓") : ""}
                  </button>
                ) : (
                  labels[k] || k
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr
              key={String(r.id ?? i)}
              className={onRow ? "clickable" : ""}
              tabIndex={onRow ? 0 : undefined}
              aria-label={
                onRow ? `查看${r.name || r.title || r.id}详情` : undefined
              }
              onKeyDown={(event) => {
                if (
                  onRow &&
                  event.target === event.currentTarget &&
                  (event.key === "Enter" || event.key === " ")
                ) {
                  event.preventDefault();
                  onRow(r);
                }
              }}
              onClick={() => onRow?.(r)}
            >
              {keys.map((k) => (
                <td
                  key={k}
                  className={
                    ["title", "content", "video_title"].includes(k)
                      ? "title-cell"
                      : k === "id"
                        ? "id-cell"
                        : ""
                  }
                  title={typeof r[k] === "string" ? String(r[k]) : undefined}
                >
                  {render(r[k], k)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
export function TablePanel({ title, rows }: { title: string; rows: Row[] }) {
  const [page, setPage] = useState(1);
  useEffect(() => setPage(1), [rows]);
  const pages = Math.max(1, Math.ceil(rows.length / 20));
  return (
    <Panel
      title={title}
      actions={
        <button
          className="icon-btn"
          title="导出该表 CSV"
          disabled={!rows.length}
          onClick={() => downloadTable(rows, title)}
        >
          <Download size={16} />
        </button>
      }
    >
      <DataTable rows={rows.slice((page - 1) * 20, page * 20)} />
      {pages > 1 && <div className="pagination"><span>共 {number(rows.length)} 行 · {page} / {pages}</span><div><button className="btn" disabled={page === 1} onClick={() => setPage(p => p - 1)}>上一页</button><button className="btn" disabled={page === pages} onClick={() => setPage(p => p + 1)}>下一页</button></div></div>}
    </Panel>
  );
}

export function Pagination({
  page,
  size,
  total,
  loading,
  update,
}: {
  page: number;
  size: number;
  total: number;
  loading: boolean;
  update: (key: string, value: string) => void;
}) {
  return (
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
        条 · 共 {number(total)} 条
      </span>
      <div>
        <span>
          第 {page} / {Math.max(1, Math.ceil(total / size))} 页
        </span>
        <button
          className="btn"
          aria-label="上一页"
          disabled={loading || page <= 1}
          onClick={() => update("page", String(page - 1))}
        >
          上一页
        </button>
        <button
          className="btn"
          aria-label="下一页"
          disabled={loading || page * size >= total}
          onClick={() => update("page", String(page + 1))}
        >
          下一页
        </button>
      </div>
    </div>
  );
}
