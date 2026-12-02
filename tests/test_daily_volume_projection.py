import json
from datetime import date
from app.daily_volume import _read_qiuzhao_stats_items, _public_table_volume, update_daily_volume


def test_compact_stats_preserve_keys_dates_last_duplicate_invalids_and_ledger(tmp_path):
    rows=[
        {'company_name':'某公司','position':'工程师','published_at':'2026-12-01','upstream_source':'jobs','source_label':'国聘','notes':'x'*100000},
        {'company_name':'某公司','position':'工程师','published_at':'2026-12-02','upstream_source':'jobs','published_source_label':'国聘'},
        {'company_name':'银行','position':'校招','source_record_id':'purchased:1','first_seen':'2026-12-01','published_at':'2026-12-02','upstream_source':'wanqing_feishu','extra':{'first_seen':'2026-12-01'}},
        {'company_name':'无岗位','published_at':'2026-12-02'},
    ]
    p=tmp_path/'qiuzhao.json';p.write_text(json.dumps({'items':rows}),encoding='utf-8')
    small=_read_qiuzhao_stats_items(p)
    assert 'notes' not in small[0]
    day=date(2026,12,2)
    assert _public_table_volume([],rows,report_date=day,today=day)==_public_table_volume([],small,report_date=day,today=day)
    results=[];states=[]
    for label,items in [('full',rows),('small',small)]:
        state=tmp_path/f'{label}.state.json'
        results.append(update_daily_volume([],items,today=day,state_path=state,output_path=tmp_path/f'{label}.json'))
        states.append(json.loads(state.read_text(encoding='utf-8')))
    results[0].pop('recorded_at');results[1].pop('recorded_at')
    assert results[0]==results[1]
    assert states[0]==states[1]
