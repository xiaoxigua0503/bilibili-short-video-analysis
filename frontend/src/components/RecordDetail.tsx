import { useEffect, useRef } from "react";
import { Link, useNavigate } from "react-router-dom";
import { X, ExternalLink } from "lucide-react";
import { useApi } from "../hooks/useApi";
import type { Row } from "../types";
import { DataTable, ErrorState, Loading, Panel } from "./UI";
import Chart from "./Chart";
import type { ChartData } from "../types";
import { date, labels, number } from "../utils/format";
export type AssetKind = "accounts" | "videos" | "comments" | "danmaku";
export default function RecordDetail({
  kind,
  id,
  close,
}: {
  kind: AssetKind;
  id: string;
  close: () => void;
}) {
  const navigate = useNavigate();
  const closeRef = useRef(close);
  closeRef.current = close;
  const previousFocus = useRef(document.activeElement as HTMLElement | null);
  const base =
    kind === "accounts" || kind === "videos"
      ? `/assets/records/${kind}/${id}`
      : `/assets/${kind}/${id}`;
  const { data, error, loading, refresh } = useApi<Row>(base);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeRef.current();
      if (e.key === "Tab") {
        const nodes = Array.from(
          document.querySelectorAll<HTMLElement>(
            '[role="dialog"] button:not(:disabled),[role="dialog"] a[href],[role="dialog"] input,[role="dialog"] select,[role="dialog"] [tabindex="0"]',
          ),
        ).filter((node) => node.getClientRects().length > 0);
        const first = nodes[0],
          last = nodes[nodes.length - 1];
        if (
          first &&
          ((e.shiftKey && document.activeElement === first) ||
            (!e.shiftKey && document.activeElement === last))
        ) {
          e.preventDefault();
          (e.shiftKey ? last : first).focus();
        }
      }
    };
    document.addEventListener("keydown", key);
    const old = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", key);
      document.body.style.overflow = old;
      if (previousFocus.current?.isConnected) previousFocus.current.focus();
    };
  }, []);
  const creator = kind === "accounts" ? id : String(data?.creator_id || "");
  const video = kind === "videos" ? id : String(data?.video_id || "");
  const scope = kind === "accounts" ? `creator_id=${id}` : `video_id=${video}`;
  const playback = Number(
    data?.part_offset_seconds ?? data?.offset_seconds ?? 0,
  );
  const part = Number(data?.part ?? 1);
  return (
    <div className="drawer-overlay" onClick={close}>
      <section
        className="drawer"
        role="dialog"
        aria-modal="true"
        aria-label="数据详情"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="drawer-heading">
          <div>
            <h2>{String(data?.name || data?.title || data?.content || id)}</h2>
          </div>
          <button
            autoFocus
            className="icon-btn"
            aria-label="关闭详情"
            onClick={close}
          >
            <X />
          </button>
        </div>
        {loading ? (
          <Loading />
        ) : error ? (
          <ErrorState message={error} retry={refresh} />
        ) : (
          data && (
            <>
              <div className="drawer-actions">
                {kind !== "accounts" && creator && (
                  <Link className="btn" to={`/accounts?detail=${creator}`}>
                    创作者 · {String(data.creator_name || creator)}
                  </Link>
                )}
                {video && kind !== "videos" && (
                  <Link className="btn" to={`/videos?detail=${video}`}>
                    关联视频
                  </Link>
                )}
                {kind === "accounts" && (
                  <Link className="btn" to={`/videos?creator_id=${id}`}>
                    账号视频 · {number(data.collected_videos)}
                  </Link>
                )}
                <Link className="btn" to={`/comments?${scope}`}>
                  已采评论{" "}
                  {data.collected_comments != null
                    ? number(data.collected_comments)
                    : ""}
                </Link>
                <Link className="btn" to={`/danmaku?${scope}`}>
                  已采弹幕{" "}
                  {data.collected_danmaku != null
                    ? number(data.collected_danmaku)
                    : ""}
                </Link>
                <a
                  className="btn"
                  href={
                    kind === "accounts"
                      ? `https://space.bilibili.com/${id}`
                      : `https://www.bilibili.com/video/${video}?p=${kind === "danmaku" ? part : 1}&t=${kind === "danmaku" ? Math.floor(playback) : 0}`
                  }
                  target="_blank"
                  rel="noreferrer"
                >
                  <ExternalLink size={14} />
                  平台原始页面
                  {kind === "danmaku"
                    ? ` · P${part} ${number(playback)}秒`
                    : ""}
                </a>
              </div>
              {kind === "comments" && (
                <div className="drawer-actions">
                  {["parent_id", "root_id"]
                    .filter((key) => data[key])
                    .map((key) => (
                      <Link
                        className="btn"
                        key={key}
                        to={`/comments?detail=${data[key]}`}
                      >
                        {key === "parent_id" ? "查看父评论" : "查看根评论"} ·{" "}
                        {String(data[key])}
                      </Link>
                    ))}
                </div>
              )}
              {kind === "videos" && (
                <>
                  <p className="panel-foot">
                    创作者：{String(data.creator_name || data.creator_id)} ·
                    粉丝 {number((data.account as Row | null)?.followers)}
                  </p>
                  <DetailTimeline video={id} />
                </>
              )}
              {Array.isArray(data.thread) && (
                <details>
                  <summary className="btn">
                    展开已采集回复线程（含父 / 根 ID）
                  </summary>
                  <Panel
                    title="已采集评论线程"
                    subtitle={String(data.thread_note)}
                  >
                    <DataTable
                      rows={data.thread as Row[]}
                      columns={[
                        "id",
                        "parent_id",
                        "root_id",
                        "content",
                        "likes",
                        "reply_count",
                        "published_at",
                      ]}
                      onRow={(row) => navigate(`/comments?detail=${row.id}`)}
                    />
                  </Panel>
                </details>
              )}
              <dl className="record-details">
                {Object.entries(data)
                  .filter(
                    ([key]) =>
                      !["thread", "thread_note", "account"].includes(key),
                  )
                  .map(([key, value]) => (
                    <div key={key}>
                      <dt>{labels[key] || key}</dt>
                      <dd>
                        {value == null ? (
                          <span className="null">NULL · 暂未获得</span>
                        ) : value === "" ? (
                          <span className="null">空文本 · 平台未填写</span>
                        ) : typeof value === "object" ? (
                          <pre className="metadata-json">
                            {JSON.stringify(value, null, 2)}
                          </pre>
                        ) : key.endsWith("_at") ? (
                          date(value)
                        ) : typeof value === "number" ? (
                          number(value)
                        ) : (
                          String(value)
                        )}
                      </dd>
                    </div>
                  ))}
              </dl>
            </>
          )
        )}
      </section>
    </div>
  );
}
function DetailTimeline({ video }: { video: string }) {
  const { data, error, loading, refresh } = useApi<{ chart: ChartData | null }>(
    `/assets/danmaku/timeline?video_id=${video}`,
  );
  if (loading)
    return (
      <p className="panel-foot" role="status">
        正在加载弹幕分布…
      </p>
    );
  if (error) return <ErrorState message={error} retry={refresh} />;
  return data?.chart ? (
    <Chart chart={data.chart} />
  ) : (
    <p className="panel-foot">
      该视频暂无已采集弹幕；平台弹幕计数保留在视频元数据中。
    </p>
  );
}
