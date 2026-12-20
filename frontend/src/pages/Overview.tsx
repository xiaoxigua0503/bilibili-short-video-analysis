import { Download, RefreshCw } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { Analysis, Options } from "../types";
import { DataTable, ErrorState, Loading, Metric, PageHeader, Panel } from "../components/UI";
import Chart from "../components/Chart";
import Filters from "../components/Filters";
import { number, shortDate } from "../utils/format";
export default function Overview() {
  const [params] = useSearchParams();
  const query = params.toString();
  const {data, error, loading, refresh} = useApi<Analysis>(`/overview?${query}`);
  const {data: options} = useApi<Options>("/options");
  const m = data?.metrics;
  return <>
    <PageHeader title="数据总览" description="B站游戏类短视频：样本规模、内容分布、传播表现与文本覆盖。" actions={<>
      <button className="btn" onClick={refresh}><RefreshCw size={15}/>刷新</button>
      <a className="btn primary" href={`/api/export/videos?${query}`}><Download size={15}/>导出视频 CSV</a>
    </>}/>
    <Filters options={options}/>
    {loading ? <Loading/> : error ? <ErrorState message={error} retry={refresh}/> : data && <>
      <div className="metric-grid">
        {[
          ["账号", number(m?.accounts), "当前筛选范围内的唯一账号"],
          ["视频", number(m?.videos), "1–599 秒的游戏类视频"],
          ["累计播放量", number(m?.views, true), ""],
          ["播放量中位数", number(m?.median_views, true), ""],
          ["平均互动率", m?.engagement == null ? "—" : `${number(m.engagement)}%`, `六项完整样本 ${number(m?.engagement_n)} 条`],
          ["时长中位数", `${number(m?.median_duration)} 秒`, `${shortDate(m?.earliest_published)} 至 ${shortDate(m?.latest_published)}`],
          ["已存评论（含回复）", number(m?.comments), `来自 ${number(m?.comment_videos)} 条视频`],
          ["已存弹幕", number(m?.danmaku), `来自 ${number(m?.danmaku_videos)} 条视频`],
        ].map(([label,value,detail]) => <Metric key={label} label={label} value={value} detail={detail}/>)}
      </div>
      <div className="chart-grid">{data.charts.map(c => <Chart chart={c} key={c.title}/>)}</div>
      <Panel title="播放量最高的视频" subtitle="当前筛选 · 前 10 条">
        <DataTable rows={data.tables["热门视频"] || []} columns={["title","name","game","views","likes","duration","url"]}/>
      </Panel>
      <Panel title="分析入口"><div className="analysis-links">{[
        ["descriptive","描述统计","账号与视频的分布、均值、中位数和缺失值"],
        ["correlation","相关性分析","时长与互动、粉丝与账号表现是否相关"],
        ["comparison","对比分析","账号、游戏、分区与时长组之间的差异"],
        ["trends","时间趋势","发布月份、时段与样本创作者活跃情况"],
        ["engagement","传播与互动","高传播视频、互动构成与账号表现"],
        ["text","评论与弹幕","词频、词云与弹幕播放时间分布"],
      ].map(([path,title,desc]) => <Link key={path} to={`/${path}`}><b>{title} →</b><span>{desc}</span></Link>)}</div></Panel>
    </>}
  </>;
}
