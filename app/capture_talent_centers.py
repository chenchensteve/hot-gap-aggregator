"""Dated public talent-centre announcements, separate from purchased snapshots.

Only explicitly verified adapters publish records. Unadapted directory entries
are reported as pending, never as successful zero-result collectors.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import httpx
import yaml
from dotenv import load_dotenv
from selectolax.parser import HTMLParser

from app.pipeline.gongkao_filter import title_noise_reason
from app.pipeline.purchased_classify import classify_purchased_row

CHINA_TZ = timezone(timedelta(hours=8))
REGISTRY = Path(__file__).resolve().parents[1] / "config/talent_centers.yaml"
DATE_RE = re.compile(r"(?<!\d)(20\d\d)[年./-](\d{1,2})[月./-](\d{1,2})日?")
RECRUIT = re.compile(r"招聘|诚招|招录|招考|考录|考试录用|考聘|招募|选聘|选调|引才|遴选|选拔|竞争性比选|引进.{0,12}人才|人才引进")
# Extend the shared noise gate only for this announcement layer. It is not a
# source of post-exam results, tenders, fairs or administrative news.
NON_JOB = re.compile(r"公示|成绩|名单|笔试通知|资格.{0,4}通知|招标|采购|注销|获奖|大赛|政策解读|政策解答|报考指南|聘任结果|招聘活动|邀请函")
PROVINCES = ("北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江", "上海", "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南", "广东", "广西", "海南", "重庆", "四川", "贵州", "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆")


def registry() -> list[dict[str, Any]]:
    return yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))["sources"]


def decode(response: httpx.Response) -> str:
    raw = response.content
    meta = re.search(rb"charset\s*=\s*[\"']?([\w-]+)", raw[:4096], re.I)
    encoding = meta.group(1).decode("ascii") if meta else "utf-8"
    for codec in dict.fromkeys((encoding, "utf-8", "gb18030")):
        try:
            return raw.decode(codec)
        except (LookupError, UnicodeDecodeError):
            continue
    raise ValueError("unrecognized encoding")


def as_date(text: str, fmt: str = "") -> date | None:
    match = DATE_RE.search(text)
    try:
        if match:
            return date(*map(int, match.groups()))
        if fmt:
            return datetime.strptime(text.strip(), fmt).date()
    except ValueError:
        pass
    return None


def link_of(node: Any, base: str, adapter: str = "") -> str:
    raw = node.attributes.get("href", "").strip()
    click = node.attributes.get("onclick", "")
    if not raw or raw.startswith("javascript:"):
        match = re.search(r"window\.open\(\s*['\"]([^'\"]+)['\"]", click)
        raw = match.group(1) if match else ""
    if adapter == "shanghai":
        match = re.search(r"openNoticeView\('([^']+)',\s*'([^']*)'\)", click)
        if match:
            raw = match.group(2) or f"/website/notice/detail/{match.group(1)}"
    if not raw or raw.startswith(("javascript:", "#")):
        return ""
    value = urljoin(base, raw)
    return value if urlsplit(value).scheme in {"http", "https"} else ""


def parse_html(document: str, source: dict[str, Any]) -> tuple[list[dict[str, str]], int]:
    tree = HTMLParser(document)
    nodes = tree.css(source["item_selector"])
    rows = []
    for node in nodes:
        a = node.css_first(source["link_selector"]) if source.get("link_selector") else node
        title_node = node.css_first(source["title_selector"]) if source.get("title_selector") else a
        if a is None or title_node is None:
            continue
        title_value = title_node.text(strip=True) if source.get("title_from_text") else title_node.attributes.get("title") or title_node.text(strip=True)
        title = " ".join(title_value.split())
        date_node = node.css_first(source["date_selector"]) if source.get("date_selector") else node
        date_text = (date_node.attributes.get(source["date_attribute"], "") if source.get("date_attribute") else date_node.text(separator=" ", strip=True)) if date_node else ""
        if source.get("date_prefix"):
            date_text = date_text.partition(source["date_prefix"])[2]
        if source.get("adapter") == "shanghai" and date_node:
            parts = date_text.split()
            date_text = f"{parts[-1]}/{parts[0]}" if len(parts) == 2 else ""
        published = as_date(date_text, source.get("date_format", ""))
        url = link_of(a, source["list_url"], source.get("adapter", ""))
        if title and url:
            rows.append({"title": title, "url": url, "published_at": published.isoformat() if published else ""})
    return rows, len(nodes)


def tianjin_rows(payload: Any) -> tuple[list[dict[str, str]], int]:
    if not isinstance(payload, dict) or not isinstance(payload.get("articlelist"), list):
        raise ValueError("Tianjin API returned no articlelist (challenge or schema changed)")
    rows = []
    for item in payload["articlelist"]:
        if item.get("iszjfb") == "0":
            url = f"https://www.tjrc.com.cn/app/beifang/{item['zxid']}.shtml"
        else:
            url = str(item.get("zx_link") or "").strip()
            if not url or url == "http://":
                url = f"https://www.tjrc.com.cn/app/article/content/{item['article_id']}.shtml"
        rows.append({"title": str(item.get("zxmc") or ""), "url": url,
                     "published_at": str(item.get("fbsj") or item.get("fbrq") or "")})
    return rows, int(payload.get("pageTotal") or 1)


def json_rows(payload: Any, source: dict[str, Any]) -> list[dict[str, str]]:
    value = payload
    for key in source["items_path"].split("."):
        value = value.get(key) if isinstance(value, dict) else None
    if not isinstance(value, list):
        raise ValueError("API list field changed or challenge response")
    fields = source["fields"]
    rows = []
    for record in value:
        stamp = record.get(fields["date"])
        if isinstance(stamp, (int, float)):
            stamp = datetime.fromtimestamp(stamp / 1000 if stamp > 10_000_000_000 else stamp, CHINA_TZ).date().isoformat()
        rows.append({"title": str(record.get(fields["title"]) or ""),
            "url": str(record.get(source.get("external_link_field", "")) or "") or source["link_template"].format(value=record[fields["id"]]),
            "published_at": str(stamp or ""), "detail_id": str(record[fields["id"]])})
    return rows


def route(row: dict[str, str], source: dict[str, Any], today: date, days: int) -> dict[str, Any] | None:
    title, url = row["title"], row["url"]
    published = as_date(row.get("published_at", ""))
    if not published or not today - timedelta(days=days) <= published <= today:
        return None
    if len(title) < 8 or not RECRUIT.search(title) or NON_JOB.search(title) or title_noise_reason({"title": title}, today=today):
        return None
    # Public list titles are kept intact. No invented job count, deadline,
    # cohort, employment status or implicit promise of a public establishment.
    company = re.split(r"20\d{2}|公开招聘|招聘|招募|选聘", title, maxsplit=1)[0].strip("（《【 ")
    company = company if len(company) >= 3 else title
    kind, company_type = classify_purchased_row({"company_name": company, "position": title})
    if source.get("route") == "gongkao":
        kind = "公考"
    if re.search(r"(?:中学|小学|幼儿园|学校|气象部门|教育系统|人才服务中心|人才交流中心|消防救援局)", title) and not re.search(r"有限公司|集团公司", title):
        kind = "公考"
    if re.search(r"大学|学院|医院|直属事业单位|机关单位|编外人员|事业编制", title) and not re.search(r"有限公司|有限责任公司|集团公司", title):
        kind = "公考"
    if re.search(r"考试录用.{0,15}公务员|公务员.{0,10}(?:考录|录用|遴选|选调)", title):
        kind = "公考"
    if source.get("priority_only") and kind != "公考" and not re.search(
        r"校园招聘|校招|应届|毕业生|20\d{2}届|国有企业|国有独资|国有控股|央企|国企|中央企业", title
    ):
        # Confirmed scope for subsequent sources. A company/group name alone
        # is not evidence of state ownership. Earlier feeds are not reclassified.
        return None
    from app.pipeline.gongkao_classify import detail_category
    category = detail_category({"title": title})
    parsed = urlsplit(url)
    identity = urlunsplit(("", parsed.netloc.lower(), parsed.path, urlencode([
        (k, v) for k, v in parse_qsl(parsed.query) if k.lower() not in {"v", "from", "utm_source", "utm_medium", "utm_campaign"}
    ]), ""))
    digest = hashlib.sha256(identity.encode()).hexdigest()[:24]
    label = "人才服务中心·" + source["name"]
    explicit_province = next((p for p in PROVINCES if p in title), "")
    extra = {
        "id": "talent:" + digest, "talent_source_id": source["id"],
        "talent_source_name": source["name"], "subsource": "talent_centers",
        "upstream_source": "talent_centers", "source_label": label,
        "province": explicit_province or source["province"], "source_province": source["province"],
        "source_city": source.get("city", ""),
        "city": str(row.get("location") or "") if kind == "秋招" else source.get("city", ""),
        "announcement_url": url, "issueTime": published.isoformat(),
        "record_kind": kind, "company": company, "unit": company,
        "has_announcement_structure": True, "source_site": "gov",
        "exam_type": category if category != "其它" else "事业单位",
    }
    return {"source": "gongkao" if kind == "公考" else "jobs", "title": title,
            "title_zh": title, "position": title, "company_name": company,
            "company_type": company_type, "url": url, "apply_url": url,
            # A publisher's province/city is provenance, not proof of a job's
            # workplace. Never turn a provincial company name into a city tag.
            "location": str(row.get("location") or ""),
            "cohort": (match.group(0) if (match := re.search(r"20\d{2}届", title)) else ""),
            "published_at": published.isoformat(), "source_label": label, "extra": extra}


class TalentCapture:
    def __init__(self, *, transport: Any = None, today: date | None = None, days: int = 30):
        self.transport = transport
        self.today = today or datetime.now(CHINA_TZ).date()
        self.days = days
        self.semaphore = asyncio.Semaphore(3)

    async def source(self, source: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        report: dict[str, Any] = {"id": source["id"], "name": source["name"],
            "province": source["province"], "city": source.get("city", ""),
            "url": source["list_url"], "count": 0}
        if not source.get("enabled"):
            return [], {**report, "status": "pending_adapter", "reason": source["note"]}
        async with self.semaphore:
            try:
                async with httpx.AsyncClient(transport=self.transport, timeout=20, follow_redirects=True,
                    verify=source.get("verify_tls", True), headers={"User-Agent": "Mozilla/5.0 (compatible; HotGap/1.0)",
                    "Referer": source["list_url"]}) as client:
                    rows, raw_count, pages = [], 0, 0
                    next_url = source["list_url"]
                    for page in range(1, int(source.get("max_pages", 1)) + 1):
                        if source.get("adapter") == "tianjin":
                            response = await client.post(source["api_url"], data={"currentPage": page, "cate_id": 3013, "searchstr": ""})
                            response.raise_for_status()
                            batch, total_pages = tianjin_rows(response.json())
                            count = len(batch)
                        elif source.get("adapter") == "json":
                            params = {**source.get("params", {}), source.get("page_param", "pageIndex"): page}
                            if source.get("json_body"):
                                response = await client.post(source["api_url"], json=source["json_body"])
                            elif source.get("form_body"):
                                response = await client.post(source["api_url"], data=params)
                            else:
                                response = await client.get(source["api_url"], params=params)
                            response.raise_for_status()
                            batch = json_rows(response.json(), source)
                            count, total_pages = len(batch), source.get("max_pages", 1)
                            if not batch:
                                break
                        else:
                            url = source.get("page_url", source["list_url"]).replace("{page}", str(page)) if page > 1 else source["list_url"]
                            if source.get("next_text"):
                                url = next_url
                            response = await client.post(url, data={"page": page}) if source.get("post_page") else await client.get(url)
                            response.raise_for_status()
                            document = decode(response)
                            batch, count = parse_html(document, source)
                            if count and not batch:
                                raise ValueError("list rows have no validated title/link; selector changed")
                            total_pages = source.get("max_pages", 1)
                            if source.get("next_text"):
                                next_url = next((urljoin(url, a.attributes["href"]) for a in HTMLParser(document).css("a[href]") if source["next_text"] in a.text()), "")
                        pages += 1
                        raw_count += count
                        if not count:
                            raise ValueError("verified list selector matched zero rows; snapshot retained")
                        rows.extend(batch)
                        dated = [d for r in batch if (d := as_date(r["published_at"]))]
                        if page >= total_pages or not batch or (dated and max(dated) < self.today - timedelta(days=self.days)):
                            break
                        if source.get("next_text") and not next_url:
                            break
                        if not source.get("page_url") and not source.get("post_page") and not source.get("next_text") and source.get("adapter") not in {"tianjin", "json"}:
                            break
                        await asyncio.sleep(0.5)
                    if rows and not any(as_date(r["published_at"]) for r in rows):
                        if not source.get("detail_fetch"):
                            raise ValueError("list contains links but no valid publication dates")
                    if source.get("detail_fetch"):
                        for row in rows:
                            if as_date(row["published_at"]) or not RECRUIT.search(row["title"]) or NON_JOB.search(row["title"]) or title_noise_reason({"title": row["title"]}, today=self.today):
                                continue
                            # Never infer the year from a MM-DD homepage label.
                            # Fetch the source's own full publication timestamp.
                            if urlsplit(row["url"]).hostname not in source["detail_hosts"]:
                                continue
                            if source.get("detail_api_url"):
                                response = await client.post(source["detail_api_url"], data={"ArticleId": row["detail_id"]})
                                response.raise_for_status()
                                value = response.json()
                                for key in source["detail_date_path"].split("."):
                                    value = value.get(key) if isinstance(value, dict) else None
                                published = as_date(str(value or ""))
                            else:
                                response = await client.get(row["url"])
                                response.raise_for_status()
                                node = HTMLParser(decode(response)).css_first(source["detail_date_selector"])
                                published = as_date(node.text() if node else "")
                            if published:
                                row["published_at"] = published.isoformat()
                            await asyncio.sleep(0.3)
                        if rows and not any(as_date(r["published_at"]) for r in rows):
                            raise ValueError("detail pages contain no validated publication dates")
                    items = {r["url"]: r for row in rows if (r := route(row, source, self.today, self.days))}
                    observed_dates = [d for row in rows if (d := as_date(row["published_at"]))]
                    return list(items.values()), {**report, "status": "ok", "count": len(items), "list_rows": raw_count,
                        "pages": pages, "gongkao": sum(r["source"] == "gongkao" for r in items.values()),
                        "qiuzhao": sum(r["source"] == "jobs" for r in items.values()),
                        "oldest_seen": min(observed_dates).isoformat() if observed_dates else None,
                        "undated_rows": sum(not as_date(row["published_at"]) for row in rows)}
            except Exception as exc:
                # Never write response bodies, private URLs, cookies or tokens.
                reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
                return [], {**report, "status": "failed", "reason": reason[:180]}

    async def run(self, sources: list[dict[str, Any]], data_dir: Path) -> dict[str, Any]:
        async def bounded(source: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
            try:
                # A hard budget includes queue time; no failed source can hang
                # the daily refresh indefinitely.
                return await asyncio.wait_for(self.source(source), timeout=360)
            except asyncio.TimeoutError:
                return [], {"id": source["id"], "name": source["name"], "province": source["province"],
                            "url": source["list_url"], "status": "failed", "reason": "source timeout (360s including queue)", "count": 0}
        results = await asyncio.gather(*(bounded(s) for s in sources))
        fresh = [item for rows, _ in results for item in rows]
        statuses = {r["id"]: r for _, r in results}
        # Failed sources retain their own previous recent records. Successful
        # sources replace their partition, so deleted source entries disappear.
        preserved = []
        for filename in ("server-talent-gongkao.json", "server-talent-jobs.json"):
            path = data_dir / filename
            old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            for item in old.get("items", []):
                sid = item.get("extra", {}).get("talent_source_id")
                status = statuses.get(sid, {})
                published = as_date(str(item.get("published_at") or ""))
                if status.get("status") == "failed" and published and self.today - timedelta(days=self.days) <= published <= self.today:
                    preserved.append(item)
        items = list({r["url"]: r for r in [*fresh, *preserved]}.values())
        report = {"generated_at": datetime.now(CHINA_TZ).isoformat(), "window_days": self.days,
            "sources": list(statuses.values()), "fresh_count": len(fresh), "preserved_count": len(preserved),
            "gongkao": sum(r["source"] == "gongkao" for r in items), "qiuzhao": sum(r["source"] == "jobs" for r in items)}
        data_dir.mkdir(parents=True, exist_ok=True)
        for kind, filename in (("gongkao", "server-talent-gongkao.json"), ("jobs", "server-talent-jobs.json")):
            atomic_json(data_dir / filename, {"generated_at": report["generated_at"], "source": kind,
                "status": {"source": kind, "status": "partial" if any(r["status"] == "failed" for r in statuses.values()) else "ok"},
                "items": [r for r in items if r["source"] == kind]})
        atomic_json(data_dir / "server-talent-status.json", report)
        return report


def atomic_json(path: Path, value: Any) -> None:
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def main() -> int:
    from app.resource_guard import production_cli_guard
    guarded = production_cli_guard('talent')
    if guarded is not None:
        return guarded
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path(os.getenv("SITE_DATA_DIR", "/var/www/hot-gap/data")))
    parser.add_argument("--min-hours", type=float, default=0)
    parser.add_argument("--notify-failures", action="store_true")
    args = parser.parse_args()
    path = args.data_dir / "server-talent-status.json"
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if path.exists() and args.min_hours:
        previous = json.loads(path.read_text(encoding="utf-8"))
        age = datetime.now(CHINA_TZ) - datetime.fromisoformat(previous["generated_at"])
        if age.total_seconds() < args.min_hours * 3600 and not any(r["status"] == "failed" for r in previous["sources"]):
            print(json.dumps({"event": "talent_centers", "status": "already_fresh"}))
            return 0
    result = asyncio.run(TalentCapture().run(registry(), args.data_dir))
    failed = [r for r in result["sources"] if r["status"] == "failed"]
    alert_key = json.dumps([(r["id"], r["reason"]) for r in failed], ensure_ascii=False)
    alert_date = datetime.now(CHINA_TZ).date().isoformat()
    if args.notify_failures and failed:
        if (previous.get("alert_key"), previous.get("alert_date")) != (alert_key, alert_date):
            from app.capture_monitor import notify_refresh_failure
            providers = notify_refresh_failure("人才服务中心采集异常", "\n".join(
                f"{r['name']}：{r['reason']}（保留该站近30天旧快照）" for r in failed
            ), record_path=Path("/var/log/hot-gap-talent-alerts.jsonl"))
            if any(v == "ok" for v in providers.values()):
                result.update(alert_key=alert_key, alert_date=alert_date)
        else:
            result.update(alert_key=alert_key, alert_date=alert_date)
        atomic_json(path, result)
    print(json.dumps({"event": "talent_centers", **result}, ensure_ascii=False))
    return 0 if any(r["status"] == "ok" for r in result["sources"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
