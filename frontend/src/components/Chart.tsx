import { useEffect, useId, useRef, type CSSProperties } from "react";
import * as echarts from "echarts";
import "echarts-wordcloud";
import { Lightbulb } from "lucide-react";
import { DataTable } from "./UI";
import type { ChartData } from "../types";

export default function Chart({ chart }: { chart: ChartData }) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const insightId = useId();
  const titles = chart.option.title as { subtext?: string }[] | undefined;
  const subtitle = titles?.[0]?.subtext;
  useEffect(() => {
    if (!ref.current) return;
    const instance = echarts.init(ref.current, undefined, { renderer: "canvas" });
    // DOM headings wrap on narrow cards; exported charts retain their own title.
    const option = structuredClone(chart.option) as echarts.EChartsOption;
    option.title = { show: false };
    const legend = (Array.isArray(option.legend) ? option.legend : [option.legend]).filter(Boolean);
    option.legend = legend.map(item => ({ ...item, show: item?.show !== false && !chart.legend, top: 6, left: 8, right: 70 }));
    option.toolbox = { ...option.toolbox, top: 2, right: 4 };
    const composite = Array.isArray(option.grid);
    if (!composite) option.grid = { ...option.grid, top: 65 };
    for (const key of ["xAxis", "yAxis"] as const) {
      const axes = option[key];
      if (Array.isArray(axes)) for (const axis of axes) {
        if ((axis.type === "value" || axis.type === "log") && !composite) {
          axis.nameLocation = "middle";
          axis.nameGap = key === "yAxis" ? 45 : 35;
        }
        axis.nameTextStyle = { fontSize: 10, color: "#647588" };
      }
    }
    option.aria = { enabled: true };
    if (chart.option.xAxis && !chart.option.media && !composite) option.media = [{ query: { maxWidth: 500 }, option: {
      grid: { left: 8, right: 32, bottom: chart.option.visualMap ? 90 : 65 },
      xAxis: { name: "", axisLabel: { fontSize: 10, hideOverlap: true } },
      yAxis: { name: "", axisLabel: { fontSize: 10, width: 85, overflow: "truncate" } },
    } }];
    instance.setOption(option);
    const resize = new ResizeObserver(() => instance.resize());
    resize.observe(ref.current);
    return () => { resize.disconnect(); instance.dispose(); };
  }, [chart]);
  return (
    <section className="panel chart-panel" aria-labelledby={titleId} style={chart.wide ? {gridColumn: "1 / -1"} : undefined}>
      <div className="visual-heading"><h2 id={titleId}>{chart.title}</h2>{subtitle && <p>{subtitle}</p>}</div>
      {chart.dataScope && <p className="visual-scope">{chart.dataScope}</p>}
      {chart.highlights && <dl className="visual-highlights">{chart.highlights.map(item => <div key={item.label}><dt>{item.label}</dt><dd>{item.value}</dd></div>)}</dl>}
      {chart.legend && <div className="visual-key">{chart.legend.map(item => <span key={item.label}><i style={{background: item.color}}/>{item.label}</span>)}</div>}
      <div ref={ref} role="img" aria-label={chart.title} aria-describedby={chart.insight ? insightId : undefined} className="chart" style={{"--visual-height": chart.height ? `${chart.height}px` : undefined, "--visual-mobile-height": chart.mobileHeight ? `${chart.mobileHeight}px` : undefined} as CSSProperties} />
      {chart.insight && <div className="chart-insight" id={insightId}>
        <span className="insight-label"><Lightbulb size={15} aria-hidden="true"/> INSIGHT · 经营启示</span>
        <h3>{chart.insight.headline}</h3>
        {chart.insight.meaning && <p className="insight-meaning">{chart.insight.meaning}</p>}
        {chart.insight.action && <div className="insight-action"><b>建议动作</b><p>{chart.insight.action}</p></div>}
        <details className="insight-evidence"><summary>查看数据依据</summary>
          {chart.insight.metrics.length > 0 && <dl className="insight-metrics">{chart.insight.metrics.map((metric, i) => <div key={i}><dt>{metric.label}</dt><dd>{metric.value}</dd></div>)}</dl>}
          {chart.insight.observations.map((text, i) => <p key={i}>{text}</p>)}
          {chart.insight.context && <p className="insight-context">{chart.insight.context}</p>}
        </details>
      </div>}
      {!!chart.data?.length && <details className="chart-data"><summary>查看图表数据 <span>{chart.data.length} 行</span></summary><DataTable rows={chart.data}/></details>}
    </section>
  );
}
