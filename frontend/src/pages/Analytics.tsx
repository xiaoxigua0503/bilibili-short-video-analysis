import { useSearchParams } from "react-router-dom";
import { Download, RefreshCw } from "lucide-react";
import { useApi } from "../hooks/useApi";
import type { Analysis, Options } from "../types";
import { Empty, ErrorState, Loading, PageHeader, Panel, TablePanel } from "../components/UI";
import Filters from "../components/Filters";
import Chart from "../components/Chart";
import { number } from "../utils/format";
const meta: Record<string,[string,string]> = {
  descriptive:["描述统计","把时长与账号规模的覆盖、收藏分享投币表现放在一起，寻找下一轮测试方向。"],
  correlation:["相关性分析","把个体差异与分档典型表现放在一起，检查两个目标是否值得继续做分层对照。"],
  comparison:["对比分析","先按覆盖与行动选择方向，再检查同粉丝档、视频年龄的参照表现。"],
  trends:["时间趋势","对齐发布月份的表现与样本构成，再检查视频年龄带来的差异。"],
  engagement:["传播与互动分析","筛选较少依赖单条作品的创作者，并检查高覆盖是否伴随更密集的行动。"],
  text:["评论与弹幕分析","分来源比较观众表达，再把弹幕密度与跨作品覆盖一起看。"],
  quality:["数据质量","按具体分析任务检查数据可用性，确定补采优先级。"],
};
export default function Analytics({module}:{module:string}) {
  const [params,setParams] = useSearchParams();
  const scope=params.get("scope") || "videos";
  const effective = new URLSearchParams(params);
  if(module === "correlation") {
    if(!effective.has("x")) effective.set("x", scope === "accounts" ? "followers" : "duration");
    if(!effective.has("y")) effective.set("y", scope === "accounts" ? "total_views" : "comments");
  }
  const query=effective.toString();
  const {data:options}=useApi<Options>("/options");
  const {data,error,loading,refresh}=useApi<Analysis>(`/analytics/${module}?${query}`);
  const [title,description]=meta[module];
  const metrics=scope === "accounts" ? options?.account_metrics : options?.metrics;
  function update(key:string,value:string) {setParams(p=>{const n=new URLSearchParams(p);value?n.set(key,value):n.delete(key);return n;});}
  return <>
    <PageHeader title={title} description={description} actions={<>
      <button className="btn" onClick={refresh}><RefreshCw size={15}/>重新分析</button>
      <a className="btn primary" href={`/api/analytics/${module}?${query}&export_format=html`} aria-disabled={!data || !!error || loading} onClick={e=>{if(!data || error || loading)e.preventDefault();}}><Download size={15}/>导出分析报告</a>
    </>}/>
    <Filters options={options}/>
    {module === "correlation" && <div className="analysis-controls">
      <label>分析对象<select aria-label="分析对象" value={scope} onChange={e=>setParams(p=>{const n=new URLSearchParams(p);const account=e.target.value==="accounts";n.set("scope",e.target.value);n.set("x",account?"followers":"duration");n.set("y",account?"total_views":"comments");return n;})}><option value="videos">视频</option><option value="accounts">账号</option></select></label>
      {["x","y"].map(k=><label key={k}>{k.toUpperCase()} 变量<select value={effective.get(k)!} onChange={e=>update(k,e.target.value)}>{Object.entries(metrics || {}).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>)}
      <label>分析方法<select aria-label="分析方法" value={params.get("method") || "spearman"} onChange={e=>update("method",e.target.value)}><option value="spearman">Spearman 秩相关</option><option value="pearson">Pearson 线性相关</option></select></label>
    </div>}
    {module === "comparison" && <div className="segmented">{[["game","按游戏"],["creator","按账号"],["category","按分区"],["creator_size","按创作者规模"],["duration_group","按时长"]].map(([k,v])=><button key={k} className={(params.get("group")||"game")===k?"active":""} onClick={()=>update("group",k)}>{v}</button>)}</div>}
    {module === "text" && <div className="analysis-controls">
      <label>语料来源<select aria-label="语料来源" value={params.get("text_source") || "all"} onChange={e=>update("text_source",e.target.value)}><option value="all">评论 + 弹幕</option><option value="comments">仅评论</option><option value="danmaku">仅弹幕</option></select></label>
      <label>词频单位<select aria-label="词频单位" value={params.get("text_metric") || "count"} onChange={e=>update("text_metric",e.target.value)}><option value="count">原始出现次数</option><option value="per_1000">每千条文本出现次数</option></select></label>
      <form onSubmit={e=>{e.preventDefault();update("text_video",String(new FormData(e.currentTarget).get("bvid")||"").trim());}}>
        <label>视频 BV 号<input key={params.get("text_video") || "all"} name="bvid" pattern="BV[0-9A-Za-z]{10}" placeholder="留空分析当前范围" defaultValue={params.get("text_video") || ""}/></label><button className="btn">应用</button>
      </form>
    </div>}
    {loading?<Loading/>:error?<ErrorState message={error} retry={refresh}/>:data&&<>
      {data.quality && <div className="quality-checks"><span>重复视频 <b>{number(data.quality.video_duplicates)}</b></span><span>重复账号 <b>{number(data.quality.account_duplicates)}</b></span><span>非法时长 <b>{number(data.quality.invalid_duration)}</b></span></div>}
      {data.text_sources && <div className="text-source-summary">{data.text_sources.map(source => <section key={source.source}>
        <h2>{source.source === "comments" ? "评论 / 回复" : "弹幕"}</h2>
        <dl><div><dt>已存原始文本</dt><dd>{number(source.stored_records)} 条</dd></div><div><dt>已存文本覆盖视频</dt><dd>{number(source.covered_videos)} / {number(data.sample.videos)} 条</dd></div><div><dt>视频详情的平台累计计数</dt><dd>{number(source.platform_events)} 次</dd></div></dl>
        {source.valid_progress_records != null && <p>进度分析使用 {number(source.valid_progress_records)} 条弹幕；排除 {number(source.excluded_progress_records)} 条。</p>}
        <p>平台计数 &gt; 0 但未存文本：{number(source.platform_positive_without_text)} 条视频；平台计数为 0 且无已存文本：{number(source.platform_zero_without_text)} 条视频。没有已存文本不等于零互动。</p>
      </section>)}<p className="text-source-explanation">词频和进度图使用已存原始文本；互动表现图使用视频详情的平台累计计数。二者采样范围不同。词频切换为“每千条”后，每个来源独立使用自己的文本数作分母，柱子长短不再代表总量。</p></div>}
      {data.charts.length?<div className="chart-grid">{data.charts.map(c=><Chart key={c.title} chart={c}/>)}</div>:<Panel><Empty title="没有可绘制的有效数据" description={module === "comparison" ? "当前没有达到有效视频≥10及账号数门槛的分组。可调整筛选或展开分组明细。" : "请调整筛选条件。没有足够的有效记录。"}/></Panel>}
      {Object.entries(data.tables).map(([title,rows])=><details className="analysis-table" key={title}><summary>{title}<span>{rows.length} 行 · 查看明细</span></summary><TablePanel title={title} rows={rows}/></details>)}
      {module === "descriptive" && <Panel title="分布图导出"><div className="analysis-controls"><label>视频指标<select aria-label="视频指标" value={params.get("figure_metric") || "duration"} onChange={e=>update("figure_metric",e.target.value)}>{Object.entries(options?.metrics || {}).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label><a className="btn" href={`/api/export-figure?${query}&metric=${params.get("figure_metric") || "duration"}`}><Download size={15}/>导出 PNG</a></div></Panel>}
    </>}
  </>;
}
