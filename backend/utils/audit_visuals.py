"""Read-only reconciliation of the default visible charts against SQL rows.

Run with: python -m backend.utils.audit_visuals --output data/exports/visual-audit.json
The optional raw-text verification file records a separate, full tokenizer pass.
"""

import argparse
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3

import numpy as np
import pandas as pd
from sqlalchemy import text

from backend.analytics.game_context import SCOPE_LABELS
from backend.analytics.service import analyze, METRICS, INTERACTIONS
from backend.analytics.text_index import INDEX_PATH, fingerprint
from backend.database.session import SessionLocal

MODULES = ['overview', 'descriptive', 'correlation', 'comparison', 'trends', 'engagement', 'text', 'quality']


def audit(db, raw_text=None):
    # SQL rows are read separately from load_frames/grouped and the visual builders.
    v = pd.DataFrame(db.execute(text('''SELECT v.id,v.creator_id,v.game,v.duration,v.views,
        v.likes,v.favorites,v.shares,v.comments,v.danmaku,v.coins,v.published_at,
        coalesce(v.enriched_at,v.collected_at) snapshot,a.followers,a.name
        FROM videos v JOIN accounts a ON a.id=v.creator_id''')).mappings().all())
    if v.empty:
        raise ValueError('This audit expects a populated research dataset')
    v['age'] = (pd.to_datetime(v.snapshot, utc=True) - pd.to_datetime(v.published_at, utc=True)).dt.total_seconds()/86400
    v.loc[v.age < 0, 'age'] = np.nan
    v['action'] = [(r.favorites+r.shares+r.coins)/r.views*1000 if r.views is not None and r.views > 0 and all(pd.notna(getattr(r,k)) for k in ['favorites','shares','coins']) else np.nan for r in v.itertuples()]
    v['month'] = pd.to_datetime(v.published_at,utc=True).dt.tz_convert('Asia/Shanghai').dt.strftime('%Y-%m')
    v['size'] = [bisect_right([1000,10000,100000,1000000], value) if pd.notna(value) and value >= 0 else None for value in v.followers]
    v['age_band'] = [bisect_right([90,365], value) if pd.notna(value) else None for value in v.age]
    source = {}
    for kind in ['comments','danmaku']:
        source[kind] = dict(db.execute(text(f'SELECT count(*) records,count(distinct video_id) videos FROM {kind}')).mappings().one())
        source[kind]['platform_events'] = int(v[kind].sum())
        source[kind]['mean_events_per_1000_views'] = float((v[kind]/v.views.where(v.views>0)*1000).mean())
        source[kind]['pooled_events_per_1000_views'] = float(v[kind].sum()/v.views.sum()*1000)
        source[kind]['no_text'] = dict(db.execute(text(f'''SELECT count(*) videos,
            count(*) FILTER(WHERE v.{kind}>0) platform_positive,
            count(*) FILTER(WHERE v.{kind}=0) platform_zero FROM videos v
            WHERE NOT EXISTS(SELECT 1 FROM {kind} t WHERE t.video_id=v.id)''')).mappings().one())
    progress = {int(r['bucket']):dict(r) for r in db.execute(text('''SELECT least(9,floor(d.offset_seconds*10.0/v.duration)) bucket,
        count(*) n,count(distinct d.video_id) videos FROM danmaku d JOIN videos v ON v.id=d.video_id
        WHERE d.offset_seconds>=0 AND d.offset_seconds<=v.duration GROUP BY bucket''')).mappings()}
    source['danmaku']['valid_progress_records'] = sum(r['n'] for r in progress.values())
    source['danmaku']['excluded_progress_records'] = source['danmaku']['records']-source['danmaku']['valid_progress_records']
    covered = db.scalar(text('''SELECT count(distinct d.video_id) FROM danmaku d JOIN videos v ON v.id=d.video_id WHERE d.offset_seconds>=0 AND d.offset_seconds<=v.duration'''))
    sums = db.execute(text('''SELECT count(*) FILTER (WHERE metadata_extra->'stat' IS NOT NULL) snapshots,
        count(*) FILTER (WHERE metadata_extra->'stat'->>'reply' IS NOT NULL AND (metadata_extra->'stat'->>'reply')::bigint IS DISTINCT FROM comments) comment_mismatches,
        count(*) FILTER (WHERE metadata_extra->'stat'->>'danmaku' IS NOT NULL AND (metadata_extra->'stat'->>'danmaku')::bigint IS DISTINCT FROM danmaku) danmaku_mismatches FROM videos''')).mappings().one()
    report = {'as_of':datetime.now(timezone.utc).isoformat(), 'scope':'All stored videos; default chart controls',
              'videos':len(v),'accounts':int(v.creator_id.nunique()),'sources':source,
              'platform_snapshot_mapping':dict(sums),'source_fingerprint':fingerprint(db),
              'raw_text_verification':raw_text, 'checks':0,'failures':[], 'visuals':[], 'word_context':[]}

    def check(actual, expected, label):
        report['checks'] += 1
        if actual is None or expected is None:
            ok = actual is None and expected is None
        elif isinstance(actual,(str,bool)) or isinstance(expected,(str,bool)):
            ok = actual == expected
        else:
            ok = math.isclose(float(actual),float(expected),rel_tol=1e-8,abs_tol=.00011)
        if not ok:
            report['failures'].append({'check':label,'actual':actual,'expected':expected})

    check(v.id.nunique(),len(v),'video join preserves unique videos')
    check(sums['comment_mismatches'],0,'comments column matches original stat.reply')
    check(sums['danmaku_mismatches'],0,'danmaku column matches original stat.danmaku')
    if raw_text:
        for kind, proof in raw_text.items():
            check(proof['records'],source[kind]['records'],kind+' full tokenizer record coverage')
            check(proof['index_aggregate_exact'],True,kind+' full tokenizer term match')
            check(len(proof['per_video_term_and_record_mismatches']),0,kind+' per-video exact term/doc match')
    valid = v[v.action.notna() & v.views.gt(0)]
    duration_names = ['<1分钟','1–3分钟','3–5分钟','5–10分钟']
    size_names = ['<1千','1千–1万','1万–10万','10万–100万','≥100万']
    age_names = ['<7天','7–30天','30–90天','90–365天','1–3年','≥3年']
    # Independent leave-one-game-out reference pools, cached by stratum and game.
    pools = {key:g for key,g in v[v.game.notna() & ~v.game.isin(SCOPE_LABELS) & v.views.ge(0)].dropna(subset=['size','age_band']).groupby(['size','age_band'])}
    peer_ratios = defaultdict(list)
    peer_creators = defaultdict(set)
    for _, g in pools.items():
        for game, target in g.groupby('game'):
            other = g[g.game != game]
            if len(other)>=10 and other.creator_id.nunique()>=3 and other.views.median()>0:
                peer_ratios[game].extend((target.views/other.views.median()).tolist())
                peer_creators[game].update(target.creator_id)
    with sqlite3.connect(f'{INDEX_PATH.as_uri()}?mode=ro',uri=True) as index:
        for module in MODULES:
            result = analyze(db,module)
            for chart in result['charts']:
                start = report['checks']
                data, title = chart['data'],chart['title']
                info = {'module':module,'title':title,'data_rows':len(data)}
                if '集中度' in title:
                    values=np.sort(v.views.dropna().to_numpy())[::-1]
                    for r in data: check(r['累计播放占比 %'],round(values[:r['头部视频数']].sum()/values.sum()*100,4),title)
                    info['included_videos']=len(values)
                elif '机会地图' in title:
                    for r in data:
                        g=valid[valid.game==r['分组']]
                        for key,expected in [('视频数',len(g)),('账号数',g.creator_id.nunique()),('典型播放',g.views.median()),('收藏分享投币/千播放',g.action.median())]:check(r[key],expected,title+' '+r['分组']+' '+key)
                    points=[p for s in chart['option']['series'] for p in s['data']]
                    check(len(points),len(data),title+' rendered groups')
                    for p in points:
                        r=next(r for r in data if r['分组']==p['name'])
                        check(p['value'][0],r['典型播放'],title+' rendered x')
                        check(p['value'][1],r['收藏分享投币/千播放'],title+' rendered y')
                    info['included_videos']=sum(r['视频数'] for r in data)
                    info['groups']=len(data)
                elif '制作形式' in title or '合作规模' in title or '生命周期' in title:
                    f=valid.copy()
                    if '制作形式' in title: f['band']=[duration_names[bisect_right([60,180,300],d)] for d in f.duration]
                    elif '合作规模' in title: f['band']=[size_names[int(i)] if pd.notna(i) else None for i in f['size']]
                    else:f['band']=[age_names[bisect_right([7,30,90,365,1095],age)] if pd.notna(age) else None for age in f.age]
                    for i,r in enumerate(data):
                        g=f[f.band==r['分组']]
                        for key,expected in [('视频数',len(g)),('账号数',g.creator_id.nunique()),('典型播放',g.views.median()),('收藏分享投币/千播放',g.action.median())]:check(r[key],expected,title+' '+r['分组']+' '+key)
                        for si,key in enumerate(['典型播放','收藏分享投币/千播放']):
                            point=chart['option']['series'][si]['data'][i]['value']
                            check(point[0] if isinstance(point,list) else point,r[key] if len(g)>=10 else None,title+' rendered value')
                    info['included_videos']=sum(r['视频数'] for r in data)
                    info['performance_videos']=sum(r['视频数'] for r in data if r['视频数']>=10)
                elif '再看同条件' in title:
                    for r in data:
                        ratios=peer_ratios[r['分组']]
                        check(r['可匹配视频'],len(ratios),title+' matched n')
                        check(r['账号数'],len(peer_creators[r['分组']]),title+' matched creators')
                        for key,value in [('同条件播放倍数',np.median(ratios)),('偏弱作品倍数',np.quantile(ratios,.25)),('较好作品倍数',np.quantile(ratios,.75))]:check(r[key],value,title+' '+r['分组']+' '+key)
                    info['matched_videos']=sum(r['可匹配视频'] for r in data)
                    info['rendered_groups']=len(chart['option']['yAxis'][0]['data'])
                elif '关系验证' in title:
                    f=v[['duration','comments']].dropna()
                    bounds=sorted(set(np.quantile(f.duration,[.25,.5,.75])))
                    bins=[f[[bisect_left(bounds,x)==i for x in f.duration]] for i in range(len(bounds)+1)]
                    for r,g in zip(data,[g for g in bins if len(g)]):
                        check(r['共同有效样本'],len(g),title+' bin n')
                        check(r['Y典型表现'],g.comments.median(),title+' bin outcome')
                    check(result['test']['n'],len(f),title+' coefficient cohort')
                    check(result['test']['coefficient'],f.duration.rank().corr(f.comments.rank()),title+' rank correlation')
                    check(len(chart['option']['series'][0]['data']),min(2000,len(f)),title+' displayed points')
                    info.update(included_videos=len(f),displayed_points=min(2000,len(f)))
                elif '发布队列' in title:
                    for r in data:
                        g=v[v.month==r['发布月']]
                        for key,expected in [('视频数',len(g)),('账号数',g.creator_id.nunique()),('播放有效n',g.views.count()),('播放中位数',g.views.median() if g.views.count()>=10 else None)]:check(r[key],expected,title+' '+r['发布月']+' '+key)
                    info['included_videos']=sum(r['视频数'] for r in data)
                    info['performance_videos']=sum(r['播放有效n'] for r in data if r['播放中位数'] is not None)
                elif '创作者筛选' in title:
                    for r in data:
                        g=v[v.creator_id==int(r['账号ID'])].views.dropna()
                        check(r['视频数'],len(g),title+' creator n')
                        check(r['典型播放'],g.median(),title+' creator median')
                        check(r['最高单条播放贡献 %'],g.max()/g.sum()*100,title+' creator top1 share')
                    check(sum(len(s['data']) for s in chart['option']['series']),len(data),title+' rendered creators')
                    info.update(included_videos=sum(r['视频数'] for r in data),creators=len(data))
                elif '更大覆盖' in title:
                    f=v[v[INTERACTIONS].notna().all(axis=1) & v.views.gt(0)]
                    bounds=sorted(set(np.quantile(f.views,[.25,.5,.75])))
                    bins=[f[[bisect_left(bounds,x)==i for x in f.views]] for i in range(len(bounds)+1)]
                    for i,(r,g) in enumerate(zip(data,[g for g in bins if len(g)])):
                        check(r['视频数'],len(g),title+' cohort n')
                        for j,key in enumerate(INTERACTIONS):
                            expected=(g[key]/g.views*1000).mean()
                            check(r[METRICS[key]],expected,title+' '+key)
                            check(chart['option']['series'][j]['data'][i],expected if len(g)>=10 else None,title+' rendered '+key)
                    info['included_videos']=len(f)
                elif '观众在说什么' in title:
                    for r in data:
                        kind='comments' if r['来源']=='评论/回复' else 'danmaku'
                        n=index.execute('select coalesce(sum(n),0) from terms where kind=? and word=?',(kind,r['词语'])).fetchone()[0]
                        check(r['频次'],n,title+' raw term count')
                        check(r['来源文本数'],source[kind]['records'],title+' denominator')
                        check(r['每千条文本出现次数'],n/source[kind]['records']*1000,title+' normalized term count')
                        per_video = [row[0] for row in index.execute('select n from terms where kind=? and word=? order by n desc',(kind,r['词语']))]
                        report['word_context'].append({'source':kind,'word':r['词语'],'occurrences':n,'videos':len(per_video),
                            'top_video_share_pct':per_video[0]/n*100 if n else 0,
                            'top_5_videos_share_pct':sum(per_video[:5])/n*100 if n else 0})
                    for s in chart['option']['series']:
                        for p in s['data']:check(p[0],p[2],title+' default raw coordinate')
                    info['included_records']={kind:s['records'] for kind,s in source.items()}
                elif '内容节奏' in title:
                    for i,r in enumerate(data):
                        bucket=progress.get(i,{'n':0,'videos':0})
                        for key,expected in [('danmaku',bucket['n']),('videos',covered),('有该段弹幕的视频数',bucket['videos']),('mean_per_video',bucket['n']/covered),('视频覆盖 %',bucket['videos']/covered*100)]:check(r[key],expected,title+' progress '+str(i)+' '+key)
                    check(sum(r['danmaku'] for r in data),source['danmaku']['records'],title+' full record conservation')
                    info.update(included_records=sum(r['danmaku'] for r in data),denominator_videos=covered)
                elif '数据能支持' in title:
                    masks=[v.views.notna(),v[INTERACTIONS].notna().all(axis=1)&v.views.gt(0),v.action.notna(),v.game.notna()&~v.game.isin(SCOPE_LABELS),v.followers.ge(0)&v.age.ge(0)&v.views.notna(),v.published_at.notna()]
                    for r,mask in zip(data,masks):
                        check(r['可用视频'],int(mask.sum()),title+' task n')
                        check(r['可用 %'],mask.mean()*100,title+' task coverage')
                    for r,kind in zip(data[6:],['comments','danmaku']):
                        check(r['可用视频'],source[kind]['videos'],title+' '+kind+' stored text coverage')
                        check(r['可用 %'],source[kind]['videos']/len(v)*100,title+' '+kind+' text coverage %')
                    for kind,quality in result['text_quality'].items():
                        check(quality['platform_positive_without_text'],source[kind]['no_text']['platform_positive'],title+' '+kind+' missing positive text')
                    info['included_videos']=len(v)
                else:raise ValueError('Unreconciled visual: '+title)
                info['checks']=report['checks']-start
                report['visuals'].append(info)
    report['passed']=not report['failures']
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--raw-text-verification',type=Path)
    args=parser.parse_args()
    raw=json.loads(args.raw_text_verification.read_text()) if args.raw_text_verification else None
    with SessionLocal() as db:
        db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY'))
        result=audit(db,raw)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,default=lambda n:n.item() if hasattr(n,'item') else str(n)))
    print(json.dumps({'passed':result['passed'],'checks':result['checks'],'visuals':len(result['visuals']),'failures':result['failures'][:10]},ensure_ascii=False))
    raise SystemExit(0 if result['passed'] else 1)
