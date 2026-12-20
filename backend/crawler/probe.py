"""Repeatable channel-first feasibility report. No auth payloads or signed URLs are saved."""

import argparse
import asyncio
import json
import httpx
from backend.config import ROOT
from backend.crawler.client import HybridClient
from backend.crawler.normalize import integer


async def probe(transport="both", headless=True):
    report = {"httpx": [], "browser": None}
    if transport in ("httpx", "both"):
        for trust in (False, True):
            try:
                async with httpx.AsyncClient(timeout=20, trust_env=trust) as client:
                    response = await client.get(
                        "https://api.bilibili.com/x/web-interface/search/type",
                        params={"search_type": "bili_user", "keyword": "游戏攻略", "page": 1},
                    )
                    report["httpx"].append(
                        {"trust_env": trust, "http_status": response.status_code}
                    )
            except httpx.HTTPError as error:
                report["httpx"].append({"trust_env": trust, "error": type(error).__name__})
    if transport in ("browser", "both"):
        try:
            async with HybridClient(headless=headless) as browser:
                data, source = await browser.search_channels("游戏攻略", 1)
                rows = data.get("result") or []
                summary = {
                    "search_page": data.get("page"),
                    "rows": len(rows),
                    "pages": data.get("numPages"),
                    "account_fields": sorted({key for row in rows for key in row}),
                    "source": source,
                    "archive": None,
                }
                candidate = next(
                    (row for row in rows if (integer(row.get("videos")) or 0) >= 20), None
                )
                if candidate:
                    packets, archive = await browser.channel(integer(candidate["mid"]), 1)
                    summary["archive"] = {
                        "http_status": archive.get("status"),
                        "code": archive.get("code"),
                        "fields": sorted((archive.get("data") or {}).keys()),
                        "accessible": archive.get("code") == 0,
                    }
                    summary["profile_responses"] = [
                        dict(
                            endpoint=r["path"],
                            status=r["status"],
                            code=r["code"],
                            fields=sorted(r["data"].keys())
                            if isinstance(r.get("data"), dict)
                            else [],
                        )
                        for r in packets
                    ]
                summary["events"] = browser.events
                report["browser"] = summary
        except Exception as error:
            report["browser"] = {"error": type(error).__name__}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transport", choices=["httpx", "browser", "both"], default="both")
    parser.add_argument("--headed", action="store_true")
    args = parser.parse_args()
    report = asyncio.run(probe(args.transport, not args.headed))
    (ROOT / "data/processed/feasibility.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
