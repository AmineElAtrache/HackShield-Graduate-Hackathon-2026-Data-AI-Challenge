"""Exercise photo evidence links in the running merged app using locally saved claim IDs."""

import argparse
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

from urllib.request import urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web", default="http://127.0.0.1:13200")
    parser.add_argument("--browser", default="msedge")
    args = parser.parse_args()
    folder = Path("data/raw/mvp-integration")
    cases = json.loads((folder / "uploads.json").read_text())
    checks = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=args.browser, headless=True)
        page = browser.new_page()
        for name in ("live", "replay", "degraded"):
            run_id = cases[name]["run_id"]
            page.goto(args.web + "/claims/" + run_id, timeout=120000)
            section = page.locator("section.vision-evidence")
            section.wait_for()
            with urlopen(args.web + "/api/claims/" + run_id) as response:
                vision = json.load(response)["photo"]["vision"]
            links = section.locator("a.vision-region")
            assert links.count() == len(vision["detections"]) == cases[name]["regions"]
            assert vision["profile"] in section.inner_text()
            image = section.locator("img")
            image.scroll_into_view_if_needed()
            page.wait_for_function(
                "document.querySelector('.vision-photo-frame img')?.naturalWidth > 0"
            )
            for region in vision["detections"]:
                index = region["region_index"]
                anchor = "#vision-region-" + str(index)
                link = section.locator(f'a[href="{anchor}"]')
                link.click()
                page.wait_for_url("**/" + run_id + anchor)
                detail = section.locator(anchor)
                expected = [
                    o for o in vision["semantic_observations"] if o["region_index"] == index
                ]
                items = detail.locator(".vision-observations > li")
                assert items.count() == len(expected)
                for item, obs in zip(items.all(), expected):
                    label = " ".join(item.inner_text().lower().split())
                    for key in ("vehicle_part", "damage_type", "visible_severity"):
                        assert obs[key].replace("_", " ") in label
            if name == "degraded":
                assert "quality is insufficient" in section.inner_text()
            checks[name] = {
                "region_links_activated": links.count(),
                "observation_targets_checked": len(vision["semantic_observations"]),
            }
        browser.close()
    (folder / "ui.json").write_text(json.dumps(checks, indent=2))
    print(checks)


if __name__ == "__main__":
    main()
