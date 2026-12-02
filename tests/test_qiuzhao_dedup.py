from __future__ import annotations

from app.pipeline.qiuzhao_dedup import deduplicate_qiuzhao_items


def test_position_short_circuit_preserves_original_similarity_values():
    from difflib import SequenceMatcher
    from itertools import product
    import app.pipeline.qiuzhao_dedup as m
    values=['算法工程师','算法/软件工程师','2027届-算法工程师','金融产品经理','','软件开发','AI研发（北京）']
    for a,b in product(values, repeat=2):
        original=max(m.title_similarity(a,b),SequenceMatcher(None,m.normalize_position(a),m.normalize_position(b),autojunk=False).ratio())
        assert m._position_pair_similarity(a,b)==original


def test_exact_variant_match_does_not_scan_remaining_cartesian_product(monkeypatch):
    import app.pipeline.qiuzhao_dedup as m
    calls=[]
    def score(a,b):
        calls.append((a,b))
        return 1.0
    monkeypatch.setattr(m,'_position_pair_similarity',score)
    assert m._position_similarity({'position':'软件、算法'},{'position':'软件、算法、硬件'})==1.0
    assert calls==[('软件','软件')]


def test_source_generator_is_consumed_incrementally_and_originals_stay_unchanged(monkeypatch):
    import copy
    import app.pipeline.qiuzhao_dedup as module
    calls = []
    original_merge = module.merge_qiuzhao_rows
    def merge(left, right):
        calls.append(True)
        return original_merge(left, right)
    monkeypatch.setattr(module, 'merge_qiuzhao_rows', merge)
    row = {'company_name': '示例科技', 'position': '软件工程师', 'upstream_source': 'first', 'extra': {'custom': ['a']}}
    unchanged = copy.deepcopy(row)
    def source_rows():
        yield row
        yield {**row, 'upstream_source': 'second', 'deadline': '2026-12-20'}
        assert calls  # A complete second deep-copied source pool was not built first.
        yield {'company_name': '另一家公司', 'position': '设计师', 'upstream_source': 'third'}
    items, report = deduplicate_qiuzhao_items(source_rows())
    assert report.input_count == 3 and report.output_count == 2
    assert items[0]['deadline'] == '2026-12-20'
    assert row == unchanged


def test_exact_cross_source_duplicate_enriches_existing_without_losing_links() -> None:
    existing = {
        "company_name": "某科技有限公司", "position": "算法工程师",
        "apply_url": "https://old.test/apply", "upstream_source": "wanqing_feishu",
    }
    shasha = {
        "company_name": "某科技", "position": "算法工程师",
        "deadline": "2026-10-31", "written_test_requirement": "含免笔试",
        "apply_url": "https://new.test/apply", "upstream_source": "shasha_feishu",
    }
    items, report = deduplicate_qiuzhao_items([existing, shasha])
    assert len(items) == 1
    assert items[0]["deadline"] == "2026-10-31"
    assert items[0]["written_test_requirement"] == "含免笔试"
    assert items[0]["apply_url"] == "https://old.test/apply"
    assert items[0]["extra"]["backup_apply_urls"] == ["https://new.test/apply"]
    assert report.exact_merged_count == 1
    assert report.enriched_by_origin["shasha_feishu"] == 1


def test_fuzzy_position_uses_shared_similarity_and_evidence() -> None:
    rows = [
        {"company_name": "示例集团", "position": "算法研发工程师", "deadline": "2026-10-31", "upstream_source": "jobs"},
        {"company_name": "示例集团有限公司", "position": "算法研发高级工程师", "deadline": "2026-10-31", "industry": "科技", "upstream_source": "shasha_feishu"},
    ]
    items, report = deduplicate_qiuzhao_items(rows)
    assert len(items) == 1
    assert items[0]["industry"] == "科技"
    assert report.fuzzy_merged_count == 1


def test_conflicting_medium_similarity_is_not_merged() -> None:
    rows = [
        {"company_name": "示例集团", "position": "软件开发工程师", "deadline": "2026-10-01", "upstream_source": "jobs"},
        {"company_name": "示例集团", "position": "软件测试工程师", "deadline": "2026-11-01", "upstream_source": "shasha_feishu"},
    ]
    items, report = deduplicate_qiuzhao_items(rows)
    assert len(items) == 2
    assert report.fuzzy_merged_count == 0


def test_codefather_complete_position_array_enriches_matching_existing_role() -> None:
    rows = [
        {
            "company_name": "英飞源技术", "position": "算法工程师",
            "location": "深圳", "cohort": "2027届", "upstream_source": "wanqing_feishu",
        },
        {
            "company_name": "英飞源技术", "position": "嵌入式软件工程师、算法工程师、硬件工程师",
            "location": "南京、深圳、珠海", "cohort": "2027届",
            "apply_url": "https://mp.weixin.qq.com/s/example", "upstream_source": "codefather",
            "extra": {"position_list": ["嵌入式软件工程师", "算法工程师", "硬件工程师"]},
        },
    ]
    items, report = deduplicate_qiuzhao_items(rows)
    assert len(items) == 1
    assert items[0]["apply_url"] == "https://mp.weixin.qq.com/s/example"
    assert items[0]["extra"]["position_list"] == ["嵌入式软件工程师", "算法工程师", "硬件工程师"]
    assert report.enriched_by_origin["codefather"] == 1
    assert report.new_by_origin["codefather"] == 0
