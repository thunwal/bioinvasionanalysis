"""
Manual end-to-end test of the web app in a headless browser (not run by pytest, as it needs Playwright).

Setup once (in the project environment):  pip install playwright && python -m playwright install chromium
Run:  python -m webapp  (in a second terminal, with DASH_DEBUG=0)
      python tests/e2e_webapp.py . /tmp/e2e        # screenshots and the downloaded zip go to /tmp/e2e
Another server: APP_URL=http://127.0.0.1:7860 python tests/e2e_webapp.py . /tmp/e2e
"""
import os
import sys
import time

from playwright.sync_api import sync_playwright

repo, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
sys.path.insert(0, repo)
from tests.synthetic import REPO_DEMO_SURFACE, write_observations  # noqa: E402

observations = write_observations(os.path.join(repo, REPO_DEMO_SURFACE), os.path.join(out, "observations.csv"))
URL = os.environ.get("APP_URL", "http://127.0.0.1:8050")
bad_csv = os.path.join(out, "bad.csv")
with open(bad_csv, "w") as f:
    f.write("lon;lat;Jahr\n8,5;47,3;2020\n")


def step(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 900}, accept_downloads=True)
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

    page.goto(URL)
    page.wait_for_selector(".figure img")
    page.screenshot(path=f"{out}/0_overview.png", full_page=True)
    page.click("text=Start: 1 Cost surface")
    page.get_by_text("Demo cost surface").click()
    page.wait_for_selector("#cost-result >> text=cells of 5000 m")
    step("cost surface: " + page.inner_text("#cost-result").replace("\n", " | "))
    page.screenshot(path=f"{out}/1_cost.png", full_page=True)

    page.click("text=2 Observation data")
    page.set_input_files("#obs-upload input[type=file]", bad_csv)
    page.wait_for_selector("#obs-result .error")
    step("bad CSV: " + page.inner_text("#obs-result"))
    page.set_input_files("#obs-upload input[type=file]", observations)
    page.wait_for_selector("#obs-result >> text=Observations imported", timeout=60000)
    step("import: " + page.inner_text("#obs-result").split("\n")[0][:300])
    page.screenshot(path=f"{out}/2_observations.png", full_page=True)
    page.click("#obs-compute")
    page.wait_for_selector("#thr-page", timeout=600000)  # page 3 opens by itself when the computation is done
    step("compute: done, page 3 opened")
    page.wait_for_selector("#thr-coarse .shapelayer path", state="attached", timeout=60000)
    step("thresholds: range " + page.input_value("#thr-from") + " to " + page.input_value("#thr-to"))
    page.fill("#thr-from", "10")
    page.fill("#thr-to", "40")
    page.press("#thr-to", "Enter")
    page.fill("#thr-step", "0.5")
    page.click("#thr-rerun")
    page.wait_for_selector("#thr-fine-box:not([hidden])", timeout=300000)
    step("high resolution: done")
    page.fill("#thr-threshold", "25")
    page.press("#thr-threshold", "Enter")
    page.click("#thr-apply")
    page.wait_for_selector("#thr-result >> text=paths kept", timeout=120000)
    step("populations: " + page.inner_text("#thr-result")[:600].replace("\n", " | "))
    page.wait_for_timeout(2000)
    page.screenshot(path=f"{out}/3_thresholds.png", full_page=True)

    page.click("text=4 Export")
    page.wait_for_selector("#exp-current .msg")
    with page.expect_download(timeout=300000) as dl:
        page.click("#exp-build")
    path = os.path.join(out, "results.zip")
    dl.value.save_as(path)
    step(f"export: {os.path.getsize(path):,} bytes")
    page.screenshot(path=f"{out}/4_export.png", full_page=True)
    step("browser console errors: " + ("; ".join(errors[:5]) or "none"))
    browser.close()
