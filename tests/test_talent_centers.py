from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from app.capture_talent_centers import TalentCapture, json_rows, parse_html, registry, route, tianjin_rows
from app.daily_volume import _gongkao_source, _qiuzhao_source
from app.export_gongkao import write_gongkao
from app.export_qiuzhao import write_qiuzhao
from app.pipeline.gongkao_filter import assess_gongkao

FIXTURES = Path(__file__).parent / "fixtures/talent"
TODAY = date(2026, 12, 1)


def source(sid):
    return next(s for s in registry() if s["id"] == sid)


def test_tianjin_real_response_and_public_filter():
    rows, pages = tianjin_rows(json.loads((FIXTURES / "tianjin.json").read_text(encoding="utf-8")))
    items = [r for row in rows if (r := route(row, source("tianjin"), TODAY, 30))]
    assert pages == 92
    assert len(items) == 6
    assert items[0]["published_at"] == "2026-11-26"
    assert "集中公开招聘" in items[0]["title"]
    assert "WebPage.aspx?id=" in items[0]["url"]
    assert all(assess_gongkao(r, profile="feishu").action == "keep" for r in items)
    assert all(_gongkao_source(r) == "人才服务中心·天津市人才服务中心" for r in items)


@pytest.mark.parametrize("sid,minimum", [("hebei", 4), ("fujian", 4), ("guangxi", 8), ("gansu", 1), ("shanghai", 1), ("chongqing", 4), ("chengdu", 10)])
def test_real_html_dated_records(sid, minimum):
    config = source(sid)
    rows, count = parse_html((FIXTURES / config["fixture"]).read_text(encoding="utf-8"), config)
    items = [r for row in rows if (r := route(row, config, TODAY, 30))]
    assert count > 0
    assert len(items) >= minimum
    assert all(r["published_at"] and r["url"].startswith("https://") for r in items)
    assert not any("公示" in r["title"] or "成绩" in r["title"] for r in items)


def test_click_handler_and_split_year_are_resolved_without_synthetic_links():
    config = source("shanghai")
    rows, _ = parse_html((FIXTURES / config["fixture"]).read_text(encoding="utf-8"), config)
    assert rows[0]["published_at"] == "2026-11-26"
    assert rows[0]["url"] == "https://www.shrc.com.cn/website/notice/detail/560d95407d664a308af176469104eaa2"


def test_unknown_date_news_events_and_future_are_not_invented():
    config = source("hebei")
    for title, published in [("2026年人才招聘会邀请函", "2026-11-30"), ("2026年大型招聘活动即将开始", "2026-11-30"),
                             ("某大学公开招聘工作人员公告", ""), ("某大学公开招聘工作人员公告", "2026-12-02")]:
        assert route({"title": title, "url": "https://www.hbrc.com.cn/web/article?aid=1", "published_at": published}, config, TODAY, 30) is None
    rows, _ = parse_html((FIXTURES / "henan.html").read_text(encoding="utf-8"), source("henan"))
    assert rows and not any(r["published_at"] for r in rows)  # MM-DD needs detail confirmation.


@pytest.mark.parametrize("sid,minimum", [("jilin", 20), ("hubei", 10), ("hunan", 15), ("sichuan", 0)])
def test_real_json_dated_records_and_epoch_timezone(sid, minimum):
    config = source(sid)
    rows = json_rows(json.loads((FIXTURES / config["fixture"]).read_text(encoding="utf-8")), config)
    assert rows and all(as_row["published_at"] for as_row in rows)
    items = [r for row in rows if (r := route(row, config, TODAY, 30))]
    assert len(items) >= minimum
    if sid == "sichuan":
        assert rows[0]["published_at"] == "2026-07-24"
        assert items == []  # A live dated list can legitimately be old.


def test_truncated_city_source_title_keeps_full_announcement_text():
    config = source("shaanxi")
    rows, _ = parse_html((FIXTURES / config["fixture"]).read_text(encoding="utf-8"), config)
    assert rows[0]["title"] == "西安航天发动机有限公司招聘公告"
    assert rows[0]["published_at"] == "2026-12-01"


@pytest.mark.asyncio
async def test_failed_source_preserves_its_recent_partition_and_good_source_runs(tmp_path):
    tj = source("tianjin")
    old = route({"title": "天津市事业单位公开招聘工作人员公告", "url": "https://www.tjrc.com.cn/app/beifang/old.shtml", "published_at": "2026-11-20"}, tj, TODAY, 30)
    (tmp_path / "server-talent-gongkao.json").write_text(json.dumps({"items": [old]}), encoding="utf-8")
    def respond(request):
        if request.url.host == "www.tjrc.com.cn":
            return httpx.Response(200, json={"challenge": "javascript"})
        return httpx.Response(200, content=(FIXTURES / "hebei-list.html").read_bytes())
    report = await TalentCapture(transport=httpx.MockTransport(respond), today=TODAY).run([tj, source("hebei")], tmp_path)
    assert report["preserved_count"] == 1
    assert [r["status"] for r in report["sources"]] == ["failed", "ok"]
    stored = json.loads((tmp_path / "server-talent-gongkao.json").read_text(encoding="utf-8"))["items"]
    assert any(r["url"] == old["url"] for r in stored)
    assert report["fresh_count"] >= 4


@pytest.mark.asyncio
async def test_tianjin_stops_after_dated_old_page_and_posts_real_parameters():
    payload = json.loads((FIXTURES / "tianjin.json").read_text(encoding="utf-8"))
    calls = []
    def respond(request):
        calls.append(request)
        page = len(calls)
        if page > 1:
            return httpx.Response(200, json={**payload, "articlelist": [{**r, "fbsj": "2026-09-01"} for r in payload["articlelist"]]})
        return httpx.Response(200, json=payload)
    items, report = await TalentCapture(transport=httpx.MockTransport(respond), today=TODAY).source(source("tianjin"))
    assert len(calls) == 2 and report["status"] == "ok" and len(items) == 6
    assert calls[0].method == "POST" and b"cate_id=3013" in calls[0].content
    assert b"currentPage=2" in calls[1].content


def test_both_exports_intake_talent_and_existing_cross_source_dedup(tmp_path):
    tj = source("tianjin")
    item = route({"title": "天津市事业单位公开招聘工作人员公告", "url": "https://www.tjrc.com.cn/app/beifang/1.shtml", "published_at": "2026-11-25"}, tj, TODAY, 30)
    other = {**item, "url": "https://www.tjrc.com.cn/app/beifang/2.shtml", "extra": {**item["extra"], "id": "other:1"}}
    (tmp_path / "gongkao.json").write_text(json.dumps({"items": [other]}), encoding="utf-8")
    (tmp_path / "server-talent-gongkao.json").write_text(json.dumps({"items": [item]}), encoding="utf-8")
    out = write_gongkao(tmp_path)
    assert len(out["items"]) == 1
    assert item["url"] in [out["items"][0]["url"], *out["items"][0]["extra"].get("backup_urls", [])]
    job = route({"title": "某科技有限公司2027届校园招聘公告", "url": "https://www.hbrc.com.cn/web/article?aid=123", "published_at": "2026-11-25"}, source("hebei"), TODAY, 30)
    assert job["source"] == "jobs"
    (tmp_path / "server-talent-jobs.json").write_text(json.dumps({"items": [job]}), encoding="utf-8")
    jobs = write_qiuzhao(tmp_path)["items"]
    assert len(jobs) == 1 and jobs[0]["published_at"] == "2026-11-25"
    assert _qiuzhao_source(jobs[0]).startswith("人才服务中心·")


def test_directory_is_distinct_from_verified_adapters():
    sources = registry()
    assert len({r["province"] for r in sources}) == 31
    assert len({r["id"] for r in sources}) == len(sources)
    assert all(s.get("evidence_url") for s in sources)
    assert all(s.get("note") for s in sources if not s["enabled"])


def test_public_nonstaff_post_is_not_mistaken_for_enterprise_recruitment():
    row = route({"title": "金牛：2026年成都市金牛区公开招聘编外人员公告", "url": "https://rc114.com/html/quyu/2026/1116/56591.htm", "published_at": "2026-11-16"}, source("chengdu"), TODAY, 30)
    assert row["source"] == "gongkao"
    assert assess_gongkao(row, profile="feishu").action == "keep"


def test_chengdu_official_sichuan_exam_link_is_not_dropped_as_unverified():
    config = source("chengdu")
    rows, _ = parse_html((FIXTURES / config["fixture"]).read_text(encoding="utf-8"), config)
    original = next(r for r in rows if "scpta.com.cn" in r["url"])
    item = route(original, config, TODAY, 30)
    assert item is not None and assess_gongkao(item, profile="feishu").action == "keep"


def test_publisher_location_is_not_a_workplace_and_only_explicit_cohort_is_used():
    row = {"title": "四川某科技有限公司2027届校园招聘公告", "url": "https://rc114.com/html/a.htm", "published_at": "2026-11-20"}
    item = route(row, source("chengdu"), TODAY, 30)
    assert item["location"] == "" and item["extra"]["city"] == ""
    assert item["extra"]["source_city"] == "成都" and item["cohort"] == "2027届"
    item = route({**row, "title": row["title"].replace("2027届", "2027年度"), "location": "苏州"}, source("chengdu"), TODAY, 30)
    assert item["location"] == "苏州" and item["cohort"] == ""


@pytest.mark.parametrize("title", ["2027年度内蒙古自治区机关考试录用公务员公告", "内蒙古自治区人民政府办公厅所属事业单位竞争性比选工作人员的公告"])
def test_non_recruit_wording_is_still_an_open_recruitment(title):
    row = route({"title": title, "url": "https://www.nmrc.com.cn/Home/News?articleId=test", "published_at": "2026-11-30"}, source("neimenggu"), TODAY, 30)
    assert row["source"] == "gongkao"
    if "公务员" in title:
        assert row["extra"]["exam_type"] == "公务员"


@pytest.mark.asyncio
async def test_neimenggu_month_day_requires_api_detail_full_timestamp():
    config = source("neimenggu")
    payload = json.loads((FIXTURES / "neimenggu.json").read_text(encoding="utf-8"))
    payload["data"] = payload["data"][:1]
    rows = json_rows(payload, config)
    assert route(rows[0], config, TODAY, 30) is None
    def respond(request):
        if request.url.path.endswith("ArticleDetail"):
            assert b"ArticleId=" in request.content
            return httpx.Response(200, json={"data": {"CurrentData": {"AddTime": "2026-12-01 16:31:49"}}})
        return httpx.Response(200, json=payload)
    items, report = await TalentCapture(transport=httpx.MockTransport(respond), today=TODAY).source(config)
    assert report["status"] == "ok" and len(items) == 1
    assert items[0]["published_at"] == "2026-12-01"
    assert "消防员岗位" in items[0]["title"]
