import copy
import json

import pytest

from app.snapshot_reader import consumer_row, iter_snapshot_items, read_consumer_items
from app.sync_feishu_public import map_public_gongkao, map_public_qiuzhao


@pytest.mark.parametrize('chunk', [1, 7, 64, 65536])
def test_streamed_items_match_json_even_across_unicode_and_number_boundaries(tmp_path, chunk):
    payload = {'version': 123456789, 'status': {'items': ['not the root items']}, 'items': [
        {'title': '带有"引号"和转义\\的招聘公告', 'n': 123456789, 'date': '2026-12-01'},
        {'title': '中文字段', 'extra': {'nested': [True, None, {'a': 3.14159}]}},
    ], 'after': 'ignored metadata'}
    path = tmp_path / 'snapshot.json'
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    assert list(iter_snapshot_items(path, chunk=chunk)) == payload['items']
    path.write_text(json.dumps(payload['items'], ensure_ascii=False), encoding='utf-8')
    assert list(iter_snapshot_items(path, chunk=chunk)) == payload['items']


@pytest.mark.parametrize('text', ['{"items":[{"id":1}', '{"items":[]}{"other":1}',
    '{"status":{"items":[]}}', '{"items":[],"items":[]}', '{"items":{}}'])
def test_invalid_or_ambiguous_snapshot_is_not_silently_an_empty_success(tmp_path, text):
    path = tmp_path / 'broken.json';path.write_text(text)
    with pytest.raises(ValueError):
        read_consumer_items(path)


def test_compact_consumers_preserve_all_mapped_values_and_source_snapshot(tmp_path):
    row = {'title': '某大学招聘公告', 'url': 'https://example.gov.cn/a', 'company_name': '某大学',
        'position': '软件工程师', 'published_at': '2026-12-01', 'apply_url': 'https://jobs.example.com/apply',
        'extra': {'first_seen': '2026-12-01', 'province': '江苏', 'notes': '保留另一方的补充信息',
            'backup_urls': ['https://example.gov.cn/b'], 'id': 'stable-id',
            'merge_conflicts': {'position': ['另一岗位']}, 'merged_sources': [{'origin': 'government'}],
            'merged_origins': ['government', 'purchased']}}
    original = copy.deepcopy(row)
    compact = consumer_row(row)
    assert row == original and 'merge_conflicts' in row['extra']
    assert map_public_gongkao(row) == map_public_gongkao(compact)
    assert map_public_qiuzhao(row) == map_public_qiuzhao(compact)
    assert compact['extra']['backup_urls'] == row['extra']['backup_urls']
