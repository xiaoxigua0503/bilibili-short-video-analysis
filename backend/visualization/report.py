"""Export the same chart-local evidence and insights as the analysis workspace."""

from html import escape
import re

import pandas as pd
from pyecharts.charts import Bar, Page, WordCloud
from pyecharts import options as opts


def render_insight(item):
    note = item.get("insight")
    if not note:
        return ""
    html = '<div class="color-key">' + "".join(f"<span><i style='background:{escape(m['color'])}'></i>{escape(m['label'])}</span>" for m in item.get("legend", [])) + '</div>'
    html += '<dl class="visual-highlights">' + "".join(f"<div><dt>{escape(m['label'])}</dt><dd>{escape(m['value'])}</dd></div>" for m in item.get("highlights", [])) + '</dl>'
    if item.get("dataScope"):
        html += f'<p class="visual-scope">{escape(item["dataScope"])}</p>'
    html += '<aside class="chart-insight"><small>INSIGHT · 经营启示</small>'
    html += f"<h3>{escape(note['headline'])}</h3>"
    if note.get("meaning"):
        html += f"<p class='insight-meaning'>{escape(note['meaning'])}</p>"
    if note.get("action"):
        html += f"<div class='insight-action'><b>建议动作</b><p>{escape(note['action'])}</p></div>"
    html += "<details class='insight-evidence'><summary>查看数据依据</summary><dl>"
    html += "".join(f"<div><dt>{escape(m['label'])}</dt><dd>{escape(m['value'])}</dd></div>" for m in note["metrics"])
    html += "</dl>" + "".join(f"<p>{escape(text)}</p>" for text in note["observations"])
    if note.get("context"):
        html += f"<p class='context'>{escape(note['context'])}</p>"
    html += "</details></aside>"
    if item.get("data"):
        html += "<details><summary>查看图表数据</summary>" + pd.DataFrame(item["data"]).to_html(index=False, escape=True) + "</details>"
    return html


def render_report(result):
    page = Page(page_title="短视频平台数据综合分析", layout=Page.SimplePageLayout)
    rendered = []
    for item in result["charts"]:
        cloud = any(s.get("type") == "wordCloud" for s in item["option"].get("series", []))
        init = opts.InitOpts(width="100%", height=f"{item.get('height', 440)}px")
        chart = WordCloud(init_opts=init) if cloud else Bar(init_opts=init)
        chart.options = item["option"]
        page.add(chart)
        rendered.append((chart.chart_id, render_insight(item)))
    html = page.render_embed()
    for chart_id, content in rendered:
        html = re.sub(r'(<div\s+id="' + re.escape(chart_id) + r'"[^>]*>\s*</div>)', lambda match: match.group(0) + content, html, count=1)
    title = escape(result.get("title", "短视频平台数据综合分析"))
    body = f"<article><h1>{title}</h1><p>当前样本：{result['sample']['accounts']:,} 个账号 / {result['sample']['videos']:,} 条视频。</p></article>"
    if result.get("text_sources"):
        body += "<article><p>词频与进度使用已存文本；互动表现使用视频详情中的平台累计计数。</p>"
        for source in result["text_sources"]:
            name = "评论/回复" if source["source"] == "comments" else "弹幕"
            platform = f"{source['platform_events']:,}" if source['platform_events'] is not None else "不可用"
            body += f"<p>{name}：已存原始文本 {source['stored_records']:,} 条，覆盖 {source['covered_videos']:,} 条视频；平台累计计数 {platform} 次。</p>"
            body += f"<p>平台计数大于0但未存{name}文本：{source['platform_positive_without_text']:,} 条视频。没有已存文本不等于零互动。</p>"
        body += "</article>"
    tail = "<article>"
    for title, rows in result["tables"].items():
        tail += f"<details><summary>{escape(title)}</summary>" + (
            pd.DataFrame(rows).to_html(index=False, escape=True) if rows else "<p>无有效数据</p>"
        ) + "</details>"
    tail += "</article>"
    css = """<style>
    body{font:14px/1.7 system-ui,sans-serif;color:#243b50;margin:24px;background:#f7f9fb}
    article,.box{max-width:1200px;margin:24px auto;overflow:auto}
    h1{font-size:24px}h3{font-size:17px;margin:6px 0 12px}
    table{border-collapse:collapse;font-size:12px;width:100%}th,td{border:1px solid #ddd;padding:7px;text-align:left}
    .chart-container{background:white;max-width:100%;margin-top:24px}
    .color-key{display:flex;gap:18px;flex-wrap:wrap;background:white;padding:4px 24px;color:#647588;font-size:12px}.color-key i{display:inline-block;width:9px;height:9px;margin-right:5px}
    .visual-highlights{background:white;padding:14px 24px;margin:0;gap:32px}.visual-highlights dd{font-size:20px}
    .visual-scope{background:#f1f6fa;border-left:3px solid #b9cedf;padding:12px 20px;color:#456078;text-align:left}
    .chart-insight{background:#f0f6fa;border-left:3px solid #3566a0;padding:18px 24px;text-align:left}
    .insight-meaning{font-size:14px;line-height:1.9}.insight-action{background:#edf4ef;border-left:3px solid #60846b;padding:10px 14px;margin:14px 0}.insight-action b{font-size:12px;color:#52715d}.insight-evidence{background:transparent;margin:14px 0 0;border:0;border-top:1px solid #dae4ec;padding:10px 0 0}.insight-evidence dd{font-size:16px}
    small{font-size:11px;color:#3566a0;letter-spacing:.06em}dl{display:flex;gap:32px;flex-wrap:wrap}dt,.context{font-size:12px;color:#647588}dd{margin:0;font-size:21px;font-weight:650}
    details{background:white;border:1px solid #dfe6ed;margin:0 0 16px;padding:12px;text-align:left;overflow:auto}summary{cursor:pointer}
    </style>"""
    html = html.replace("</head>", css + "</head>")
    html = re.sub(r"(<body\b[^>]*>)", lambda match: match.group(1) + body, html, count=1)
    return html.replace("</body>", tail + "</body>")
