"""Check the frozen live/replay claim viewer against a receipt from the API rehearsal."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess
from urllib.parse import quote

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = ROOT / "data/raw/mvp-integration"


def verify_case(page, web, name, case):
    run_id = case["run_id"]
    path = "/claims/" + quote(run_id, safe="")
    page.goto(web + path, timeout=120000)
    section = page.locator("section.vision-evidence")
    section.wait_for()
    response = page.request.get(web + "/api" + path)
    assert response.ok, f"{name}: claim API returned {response.status}"
    saved = response.json()
    assert saved["verification"]["run_id"] == run_id
    vision = saved["photo"]["vision"]
    degraded = name == "degraded"
    expected_regions = [] if degraded else [0, 1, 2]
    expected_targets = [] if degraded else [0, 1]
    expected_profile = "live" if degraded else name
    assert vision["profile"] == expected_profile
    assert vision["status"] == ("low_quality" if degraded else "ok")
    assert section.locator(".vision-profile").inner_text() == f"Supplied {expected_profile} result"
    assert sorted(hit["region_index"] for hit in vision["detections"]) == expected_regions
    observations = vision["semantic_observations"]
    assert all(obs["strategy"] == "targeted_crop" for obs in observations)
    assert sorted(obs["region_index"] for obs in observations) == expected_targets
    links = section.locator("a.vision-region")
    assert links.count() == len(expected_regions) == case["regions"]
    assert section.locator(".vision-observations > li").count() == len(expected_targets)
    section.locator("img").scroll_into_view_if_needed()
    page.wait_for_function("document.querySelector('.vision-photo-frame img')?.naturalWidth > 0")
    for index in expected_regions:
        anchor = f"#vision-region-{index}"
        section.locator(f'a[href="{anchor}"]').click()
        page.wait_for_url(web + path + anchor)
        detail = section.locator(anchor)
        assert detail.is_visible()
        items = detail.locator(".vision-observations > li")
        expected = [obs for obs in observations if obs["region_index"] == index]
        assert items.count() == len(expected), f"{name}: observation count for region {index}"
        for item, obs in zip(items.all(), expected):
            label = " ".join(item.inner_text().lower().split())
            for key in ("vehicle_part", "damage_type", "visible_severity"):
                assert obs[key].replace("_", " ").lower() in label
            assert obs["model_version"].lower() in label
    if degraded:
        assert section.locator(".vision-status").inner_text() == "Photo quality is insufficient"
        assert saved["decision"]["route"] == "human_review"
        assert saved["decision"]["eligible_amount_cents"] is None
    return {
        "run_id": run_id,
        "region_links_activated": len(expected_regions),
        "observation_targets_checked": len(expected_targets),
        "region_indices_clicked": expected_regions,
        "observation_region_indices": expected_targets,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web", default="http://127.0.0.1:13200")
    parser.add_argument("--browser", default="msedge", help="Playwright Chromium channel")
    parser.add_argument("--cases", type=Path, default=DEFAULT_DIR / "uploads.json")
    parser.add_argument("--output", type=Path, default=DEFAULT_DIR / "ui.json")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Run with Python assertions enabled.")
    if args.cases.resolve() == args.output.resolve():
        parser.error("Choose a separate output file to preserve the API receipt.")
    raw = args.cases.read_bytes()
    receipt = json.loads(raw)
    cases = receipt.get("cases", receipt)
    if "cases" in receipt and (
        receipt.get("status") != "passed"
        or cases.get("mismatch", {}).get("http_status") != 422
        or cases.get("mismatch", {}).get("code") != "vision_image_mismatch"
    ):
        parser.error("Expected a passing API report with an HTTP 422 vision_image_mismatch result.")
    if cases["mismatch"].get("rejected") is not True:
        parser.error("The API receipt must confirm that the mismatched photo was rejected.")
    report = {
        "checkout_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "worktree_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT)),
        "tested_at_utc": datetime.now(timezone.utc).isoformat(),
        "host_id": sha256(platform.node().casefold().encode("utf-8")).hexdigest()[:16],
        "api_report_sha256": sha256(raw).hexdigest(),
        "web": args.web.rstrip("/"),
        "browser_channel": args.browser,
        "cases": {},
        "passed": False,
    }
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel=args.browser, headless=True)
            report["browser_version"] = browser.version
            page = browser.new_page()
            for name in ("live", "replay", "degraded"):
                report["cases"][name] = verify_case(page, report["web"], name, cases[name])
            browser.close()
        report["passed"] = True
    finally:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Verified live, replay and degraded claim views. Results saved to {args.output}")


if __name__ == "__main__":
    main()
