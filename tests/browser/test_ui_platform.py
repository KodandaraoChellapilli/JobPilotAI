"""Browser regression for every screen, run in real Chromium with the strict CSP left ON.

Opt-in because it needs a browser: RUN_BROWSER_TESTS=1 pytest tests/browser
(BROWSER_CHANNEL=chrome uses an installed Chrome; SCREENSHOT_DIR=... saves light/dark screenshots.)"""
import os
import socket
import threading
import time

import pytest

if not os.environ.get("RUN_BROWSER_TESTS"):
    pytest.skip("set RUN_BROWSER_TESTS=1 to run browser tests", allow_module_level=True)

import uvicorn  # noqa: E402
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from jobpilot.agents.application import ManualConnector  # noqa: E402
from jobpilot.config import Settings  # noqa: E402
from jobpilot.main import create_app  # noqa: E402

TABS = ["dashboard", "profile", "jobs", "applications", "studio", "interviews", "career", "activity", "billing"]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    db = tmp_path_factory.mktemp("ui") / "ui.db"
    app = create_app(Settings(database_url=f"sqlite:///{db.as_posix()}", secret_key="ui"), connectors={"manual": ManualConnector()})
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    while not srv.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/"
    srv.should_exit = True
    t.join(timeout=10)


def test_every_feature_works_in_the_browser(server):
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get("BROWSER_CHANNEL") or None, headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900}, accept_downloads=True)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("response", lambda r: errors.append(f"http {r.status} {r.url}") if r.status >= 500 else None)
        view = page.locator("#view")

        def go(tab):
            page.click(f"nav a[data-tab={tab}]")

        def has(text, scope=None):
            expect((scope or view).get_by_text(text, exact=False).first).to_be_visible(timeout=20000)

        page.goto(server)
        page.fill("#em", "ui@example.com")
        page.fill("#pw", "password123")
        page.click("#reg")
        expect(page.locator("#nav")).to_be_visible()

        # a brand-new user (no profile, no data) can open every tab without a single error
        for tab in TABS:
            go(tab)
            expect(view.locator(".card").first).to_be_visible(timeout=20000)
            page.wait_for_timeout(600)
            expect(view.get_by_text("Something went wrong")).to_have_count(0)
        assert errors == [], "new user: " + "; ".join(errors)

        # profile: LinkedIn conversion, then save
        go("profile")
        page.fill("#rtext", "Jane Doe\njane@example.com\n555-222-3333\nHeadline: Data Engineer\nExperience\nData Engineer at Acme\nJan 2020 - Present\n"
                  "- Built Airflow pipelines in Python and SQL, cutting load time 40%\n- Reduced AWS cost 20% with Spark tuning\nSkills\nPython, SQL, Airflow, AWS, Spark\nEducation\nBSc Computer Science")
        page.click("#liparse")
        expect(page.locator("#full_name")).to_have_value("Jane Doe")
        page.fill("#target_titles", "Data Engineer")
        page.click("#save")
        expect(page.locator("#toast")).to_contain_text("saved", ignore_case=True)

        # jobs: search, filter
        go("jobs")
        page.fill("#q", "data")
        page.click("#go")
        expect(page.locator(".job").first).to_be_visible(timeout=20000)
        total = page.locator(".job").count()
        page.select_option("#fmode", "remote")
        expect(page.locator(".job")).not_to_have_count(total)
        page.select_option("#fmode", "")
        expect(page.locator(".job")).to_have_count(total)
        page.locator(".job [data-prep]").first.click()
        has("needs info")          # work authorization etc. is never guessed

        # resume studio
        go("studio")
        page.click("#snew")
        page.wait_for_selector("#ats")
        page.click("#ats")
        has("Fix next", page.locator("#atsout"))
        for fmt, magic in (("pdf", b"%PDF"), ("docx", b"PK")):
            with page.expect_download() as dl:
                page.click(f"[data-dl={fmt}]")
            with open(dl.value.path(), "rb") as fh:
                assert fh.read(4).startswith(magic)
        page.get_by_text("Edit this version").click()
        page.fill("#es", "Data engineer who builds reliable Python pipelines.")
        page.click("#esave")
        has("(edited)")
        page.click("#cmp")
        has("summary changed", page.locator("#cmpout"))
        page.click("#lian")
        has("Headline options", page.locator("#liout"))

        # interviews: answer, buddy, STAR, schedule, calendar file
        go("interviews")
        page.click("#istart")
        box = page.locator('[data-a="0"]')
        box.fill("um we basically did stuff with the pipeline and, you know, it was kind of fine in the end I guess")
        has("filler", page.locator('[data-buddy="0"]'))
        page.locator('[data-star="0"]').click()
        has("STAR outline", page.locator('[data-starout="0"]'))
        box.fill("When our pipeline failed I was responsible for fixing it. I rebuilt the Airflow DAGs in Python and as a result failures dropped 90% in a month.")
        page.locator('[data-grade="0"]').click()
        has("/100", page.locator('[data-fb="0"]'))
        soon = page.evaluate("new Date(Date.now() + 5*3600e3 - new Date().getTimezoneOffset()*60e3).toISOString().slice(0,16)")
        page.fill("#ew", soon)
        page.fill("#el", "Video call")
        page.click("#eadd")
        has("Video call")
        with page.expect_download() as dl:
            page.locator("[data-ics]").first.click()
        with open(dl.value.path(), "rb") as fh:
            assert b"BEGIN:VCALENDAR" in fh.read()

        # career agent and intelligence
        go("career")
        page.click("#agent")
        expect(view.locator(".pill", has_text="completed").first).to_be_visible(timeout=40000)
        has("Career roadmap")
        page.click("#sgo")
        has("posting(s) with pay", page.locator("#sout"))
        page.fill("#cn", "Nobody Inc")
        page.click("#cgo")
        has("nothing verified", page.locator("#cout"))

        # billing without Stripe keys: honest, disabled
        go("billing")
        has("Payments aren't configured")
        expect(page.locator("[data-plan=starter]")).to_be_disabled()

        # dashboard and activity integration
        go("dashboard")
        has("Upcoming interviews")
        has("Agent status")
        go("activity")
        for label in ("Career agent finished", "ATS check run", "Answer evaluated", "Interview scheduled", "Resume exported"):
            has(label)

        # both themes render every tab without errors
        shots = os.environ.get("SCREENSHOT_DIR")
        for theme in ("light", "dark"):
            if page.evaluate("document.documentElement.dataset.theme") != theme:
                page.click("#theme")
            for tab in TABS:
                go(tab)
                expect(view.locator(".card").first).to_be_visible(timeout=20000)
                page.wait_for_timeout(700)
                expect(view.get_by_text("Something went wrong")).to_have_count(0)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"horizontal overflow on {tab}"
                if shots:
                    page.screenshot(path=f"{shots}/{theme}_{tab}.png")
        # narrow (mobile) layout does not overflow either
        page.set_viewport_size({"width": 390, "height": 800})
        for tab in TABS:
            go(tab)
            expect(view.locator(".card").first).to_be_visible(timeout=20000)
            page.wait_for_timeout(500)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"mobile overflow on {tab}: " + str(page.evaluate("[...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > innerWidth + 1).slice(0, 8).map(e => [e.tagName, e.className, e.parentElement.className, e.textContent.slice(0, 70)].join('|'))"))
        browser.close()
    assert errors == [], "\n".join(errors)
