"""Browser-driven employer application connector (Playwright).

Two modes, chosen per site by the user:
  assist (default) - open the real application page, fill it from approved data, then STOP. The user reviews
                     and clicks Submit in the visible browser. `verify()` later checks for the site's confirmation.
  auto             - after filling, click Submit and count it as submitted ONLY if the site shows a confirmation.

Hard rules (never configurable): no CAPTCHA/login bypass, never tick consent boxes, never answer demographic
questions (choose the form's own "decline" option), never submit with required fields unanswered, and only open
allow-listed application sites. Users remain responsible for following each site's terms of use."""
from __future__ import annotations

import hashlib
import logging
import queue
import re
import tempfile
import threading
from concurrent.futures import Future
from pathlib import Path

from ..agents.application import ManualInterruption, SubmissionResult
from . import ats as ats_mod
from .fields import choose_option, classify, resolve

log = logging.getLogger("jobpilot.connectors")

# Gathers every fillable control with a human-readable label, and tags it so we can address it later.
_GATHER_JS = r"""
() => {
  const txt = n => (n && n.textContent || '').replace(/\s+/g, ' ').trim();
  const shown = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
                        return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const labelOf = el => {
    const parts = [];
    const aria = el.getAttribute('aria-label'); if (aria) parts.push(aria);
    (el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean).forEach(id => { const n = document.getElementById(id); if (n) parts.push(txt(n)); });
    if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l) parts.push(txt(l)); }
    const wrap = el.closest('label'); if (wrap && !el.matches('input[type=radio]')) parts.push(txt(wrap));
    if (!parts.length) { const box = el.closest('.field, .form-group, .application-question, [class*=question], li, div');
                         const l = box && box.querySelector('label, legend, [class*=label]'); if (l) parts.push(txt(l)); }
    return parts.join(' ').trim();
  };
  const isReq = (el, label) => el.required || el.getAttribute('aria-required') === 'true' || /\*\s*$/.test(label) || /\(required\)/i.test(label);
  const out = [], seenRadio = {};
  let i = 0;
  document.querySelectorAll('input, textarea, select').forEach(el => {
    const type = (el.getAttribute('type') || (el.tagName === 'TEXTAREA' ? 'textarea' : el.tagName === 'SELECT' ? 'select' : 'text')).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'search'].includes(type)) return;
    if (type !== 'file' && !shown(el)) return;
    if (el.disabled || el.readOnly) return;
    if (type === 'radio') {
      const g = el.name || ('r' + i); if (seenRadio[g]) return; seenRadio[g] = true;
      const radios = [...document.querySelectorAll('input[type=radio]')].filter(r => (r.name || '') === (el.name || ''));
      const fs = el.closest('fieldset'); let q = fs && fs.querySelector('legend') ? txt(fs.querySelector('legend')) : '';
      if (!q) { const box = el.closest('.field, .form-group, [class*=question], li, div'); const l = box && box.querySelector('label, legend, [class*=label]'); q = l ? txt(l) : ''; }
      const options = radios.map(r => { r.setAttribute('data-jp', 'o' + (i++)); const l = r.closest('label') || (r.id && document.querySelector('label[for="' + CSS.escape(r.id) + '"]'));
                                        return { id: r.getAttribute('data-jp'), text: l ? txt(l) : (r.value || '') }; });
      out.push({ kind: 'radio', name: el.name, label: q, required: radios.some(r => r.required) || /\*\s*$/.test(q), options, checked: radios.some(r => r.checked) });
      return;
    }
    const id = 'e' + (i++); el.setAttribute('data-jp', id);
    const label = labelOf(el);
    const d = { id, kind: type === 'file' ? 'file' : type === 'checkbox' ? 'checkbox' : el.tagName === 'SELECT' ? 'select' : el.tagName === 'TEXTAREA' ? 'textarea' : 'text',
                type, name: el.name || '', elId: el.id || '', label, placeholder: el.getAttribute('placeholder') || '',
                autocomplete: el.getAttribute('autocomplete') || '', required: isReq(el, label),
                value: el.tagName === 'SELECT' ? '' : (el.value || ''), checked: !!el.checked };
    if (el.tagName === 'SELECT') d.options = [...el.options].map(o => ({ text: txt(o), value: o.value }));
    out.push(d);
  });
  return out;
}
"""

_CAPTCHA_SEL = ("iframe[src*='recaptcha'], iframe[src*='hcaptcha'], .g-recaptcha, .h-captcha, .cf-turnstile, "
                "[data-sitekey], iframe[src*='turnstile'], iframe[src*='arkoselabs']")
_CONFIRM_TEXT = re.compile(r"thank you for (applying|your (application|interest))|application (has been |was )?(successfully )?(submitted|received|sent)|we(?:'|’)ve received your application|you(?:'|’)ve applied|successfully applied", re.I)
_CONFIRM_URL = re.compile(r"confirm|thank|submitted|success", re.I)
_REF = re.compile(r"(?:confirmation|reference|application)\s*(?:id|number|#|code)?\s*[:#]?\s*([A-Z0-9][A-Z0-9-]{5,})", re.I)


class _Worker:
    """Playwright's sync API is bound to the thread that started it, and an 'assist' page must outlive the HTTP
    request that opened it - so one dedicated thread owns the browser for the lifetime of the connector."""

    def __init__(self, headless: bool, channel: str | None):
        self.headless, self.channel = headless, channel
        self._q: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.pw = None
        self.browser = None
        self.sessions: dict[str, object] = {}

    def _start(self) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():   # (re)start: survives shutdown() and crashes
                self._q = queue.Queue()
                self.browser, self.sessions = None, {}
                self._thread = threading.Thread(target=self._run, args=(self._q,), name="jobpilot-browser", daemon=True)
                self._thread.start()

    def _run(self, q: queue.Queue) -> None:
        from playwright.sync_api import sync_playwright
        try:
            with sync_playwright() as pw:
                self.pw = pw
                while True:
                    item = q.get()
                    if item is None:
                        break
                    fn, fut = item
                    try:
                        fut.set_result(fn(self))
                    except BaseException as exc:  # noqa: BLE001 - propagate any failure to the caller
                        fut.set_exception(exc)
                for page in list(self.sessions.values()):
                    try:
                        page.context.close()
                    except Exception:  # noqa: BLE001
                        pass
                if self.browser:
                    try:
                        self.browser.close()
                    except Exception:  # noqa: BLE001
                        pass
        finally:
            # never leave callers waiting on a dead worker: fail anything still queued
            while True:
                try:
                    item = q.get_nowait()
                except queue.Empty:
                    break
                if item is not None:
                    item[1].set_exception(RuntimeError("browser worker stopped"))

    def call(self, fn, timeout: float):
        self._start()
        fut: Future = Future()
        self._q.put((fn, fut))
        return fut.result(timeout)

    def stop(self) -> None:
        with self._lock:
            t, q = self._thread, self._q
        if t is not None and t.is_alive():
            q.put(None)
            t.join(10)

    # --- called only from the worker thread ---
    def get_browser(self):
        if self.browser is None or not self.browser.is_connected():
            kw = {"headless": self.headless}
            if self.channel:
                kw["channel"] = self.channel
            self.browser = self.pw.chromium.launch(**kw)
        return self.browser

    def make_pdf(self, html: str, name: str) -> str:
        """Render HTML to a PDF (headless Chromium is required for printing, even if the visible browser is headed)."""
        digest = hashlib.sha256(html.encode()).hexdigest()[:12]
        path = Path(tempfile.gettempdir()) / f"jobpilot-{name}-{digest}.pdf"
        if path.exists():
            return str(path)
        kw = {"headless": True}
        if self.channel:
            kw["channel"] = self.channel
        b = self.pw.chromium.launch(**kw)
        try:
            pg = b.new_page()
            pg.set_content(html)
            pg.pdf(path=str(path), format="Letter", margin={"top": "0.6in", "bottom": "0.6in", "left": "0.7in", "right": "0.7in"})
        finally:
            b.close()
        return str(path)


def _html(text: str) -> str:
    from ..agents.resume import render_html
    return render_html(text)


class BrowserConnector:
    name = "browser"

    def __init__(self, *, headless: bool = False, channel: str | None = None, extra_hosts: tuple[str, ...] = (),
                 call_timeout: float = 120, confirm_wait_ms: int = 15000):
        self.extra_hosts = tuple(h.lower() for h in extra_hosts)
        self.call_timeout, self.confirm_wait_ms = call_timeout, confirm_wait_ms
        self._worker = _Worker(headless, channel)

    # ------------------------------------------------------------------ public API
    def supports(self, url: str) -> str | None:
        return ats_mod.detect_ats(url, self.extra_hosts)

    def submit(self, job, payload: dict) -> SubmissionResult:
        url = job.url or ""
        ats = self.supports(url)
        if ats is None:
            why = ats_mod.unsupported_reason(url) or "This job isn't on a supported application site"
            raise ManualInterruption(f"{why}. Apply on the employer's site, then click 'I submitted it'.")
        mode = payload.get("mode", "assist")
        key = str(payload.get("application_id", job.id))
        try:
            return self._worker.call(lambda w: self._run_submit(w, url, ats, mode, key, payload), self.call_timeout)
        except (ManualInterruption, TimeoutError):
            raise
        except ImportError as exc:
            raise ManualInterruption("Browser automation isn't installed (pip install playwright && python -m playwright install chromium)") from exc
        except Exception as exc:  # noqa: BLE001
            msg = str(exc).splitlines()[0][:200]
            if "Executable doesn't exist" in str(exc) or "playwright install" in str(exc):
                raise ManualInterruption("Browser not installed. Run: python -m playwright install chromium") from exc
            raise RuntimeError(msg) from exc

    def verify(self, job, key) -> SubmissionResult:
        """Inspect the still-open assist page for the site's own confirmation."""
        def go(w: _Worker) -> SubmissionResult:
            page = w.sessions.get(str(key))
            if page is None or page.is_closed():
                return SubmissionResult(False, "", "The browser window for this application is closed, so I can't check it. If you submitted, click 'I submitted it'.")
            ok, ref = self._confirmation(page, None)
            if ok:
                return SubmissionResult(True, ref, "Confirmation page detected.")
            return SubmissionResult(False, "", "No confirmation is visible yet. Finish and click Submit in the browser window, then verify again.")
        return self._worker.call(go, 30)

    def shutdown(self) -> None:
        self._worker.stop()

    # ------------------------------------------------------------------ worker-thread implementation
    def _run_submit(self, w: _Worker, url: str, ats: str, mode: str, key: str, payload: dict) -> SubmissionResult:
        old = w.sessions.pop(key, None)
        if old is not None:
            try:
                old.context.close()
            except Exception:  # noqa: BLE001
                pass
        ctx = w.get_browser().new_context(viewport={"width": 1280, "height": 900})
        page = ctx.new_page()
        page.set_default_timeout(20000)
        keep_open = False
        try:
            page.goto(ats_mod.application_url(ats, url), wait_until="domcontentloaded")
            page.wait_for_timeout(800)
            if not page.query_selector("input, textarea, select"):
                raise ManualInterruption("I couldn't find an application form on that page (it may need sign-in or have moved).")
            blocked = self._interrupt_if_blocked(page)
            if blocked:
                raise ManualInterruption(blocked)
            report = self._fill(w, page, payload)
            captcha = bool(page.query_selector(_CAPTCHA_SEL))
            summary = f"Filled {len(report['filled'])} field(s)" + (f"; skipped {report['sensitive']} demographic question(s) / chose 'decline'" if report["sensitive"] else "")

            if mode == "auto":
                if captcha:
                    raise ManualInterruption("A CAPTCHA is on this form. I don't bypass those - open the page and finish it yourself.")
                if report["unfilled_required"]:
                    raise ManualInterruption("I need you for these required fields (I won't guess): " + "; ".join(report["unfilled_required"][:8]))
                return self._auto_submit(page, summary)

            keep_open = True            # assist: leave the visible window for the user
            w.sessions[key] = page
            try:
                page.bring_to_front()
            except Exception:  # noqa: BLE001
                pass
            todo = []
            if report["unfilled_required"]:
                todo.append("answer: " + "; ".join(report["unfilled_required"][:8]))
            if captcha:
                todo.append("solve the CAPTCHA")
            todo.append("review everything and click Submit")
            return SubmissionResult(False, "", f"{summary}. In the browser window, please " + ", ".join(todo) + ". Then click 'Verify' here (or 'I submitted it').")
        finally:
            if not keep_open:
                ctx.close()

    @staticmethod
    def _interrupt_if_blocked(page) -> str | None:
        body = (page.inner_text("body") or "")[:4000].lower()
        if re.search(r"sign in to (apply|continue)|log in to (apply|continue)|create an account to apply", body) and not page.query_selector("input[type=file]"):
            return "This site wants you to sign in or create an account first."
        return None

    def _fill(self, w: _Worker, page, payload: dict) -> dict:
        descs = page.evaluate(_GATHER_JS)
        filled: list[str] = []
        sensitive = 0
        handled: set[int] = set()
        for n, d in enumerate(descs):
            key = classify(d)
            kind = d["kind"]
            try:
                if key == "consent" or kind == "checkbox":
                    continue                                    # consent is always the user's own act
                if key == "eeo":
                    sensitive += 1
                    if self._pick(page, d, "eeo", ""):
                        handled.add(n)
                    continue
                if key is None:
                    continue
                if kind == "file":
                    if key == "resume":
                        page.locator(f'[data-jp="{d["id"]}"]').set_input_files(w.make_pdf(_html(payload.get("resume_text", "")), "resume"))
                    elif key == "cover_letter" and payload.get("cover_letter"):
                        page.locator(f'[data-jp="{d["id"]}"]').set_input_files(w.make_pdf(_html(payload["cover_letter"]), "cover"))
                    else:
                        continue
                    filled.append(key); handled.add(n)
                    continue
                if key == "resume":
                    continue
                value = resolve(key, payload)
                if value is None:
                    continue
                if kind in ("text", "textarea"):
                    page.locator(f'[data-jp="{d["id"]}"]').fill(value)
                    filled.append(key); handled.add(n)
                elif kind in ("select", "radio") and self._pick(page, d, key, value):
                    filled.append(key); handled.add(n)
            except Exception as exc:  # noqa: BLE001 - one odd field must not abort the whole form
                log.warning("could not fill %r (%s): %s", d.get("label"), key, str(exc).splitlines()[0])
        unfilled = []
        for n, d in enumerate(descs):
            if not d.get("required") or n in handled:
                continue
            if d["kind"] == "radio" and d.get("checked"):
                continue
            if d["kind"] in ("text", "textarea", "select") and self._current_value(page, d):
                continue
            unfilled.append((d.get("label") or d.get("name") or "unnamed field").strip(" *")[:90])
        return {"filled": filled, "sensitive": sensitive, "unfilled_required": unfilled}

    @staticmethod
    def _current_value(page, d: dict) -> str:
        try:
            v = page.locator(f'[data-jp="{d["id"]}"]').input_value()
            return "" if d["kind"] == "select" and v in ("", "0") else v
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _pick(page, d: dict, key: str, value: str) -> bool:
        if d["kind"] == "select":
            opts = [o["text"] for o in d["options"]]
            i = choose_option(key, value, opts)
            if i is None:
                return False
            page.locator(f'[data-jp="{d["id"]}"]').select_option(index=i)
            return True
        opts = [o["text"] for o in d["options"]]
        i = choose_option(key, value, opts)
        if i is None:
            return False
        page.locator(f'[data-jp="{d["options"][i]["id"]}"]').check()
        return True

    def _auto_submit(self, page, summary: str) -> SubmissionResult:
        before = page.url
        btn = page.locator("button[type=submit], input[type=submit], button:has-text('Submit application'), button:has-text('Submit')").first
        if btn.count() == 0:
            raise ManualInterruption("I couldn't find the Submit button.")
        btn.click()
        deadline = self.confirm_wait_ms
        waited = 0
        while waited < deadline:
            page.wait_for_timeout(500)
            waited += 500
            ok, ref = self._confirmation(page, before)
            if ok:
                return SubmissionResult(True, ref, f"{summary}; the site showed a confirmation.")
            errs = [e.inner_text().strip() for e in page.query_selector_all("[role=alert], .error, .errors, [aria-invalid=true]") if e.is_visible()]
            if errs and waited >= 1500:
                return SubmissionResult(False, "", f"{summary}; the site rejected the form: {'; '.join(x for x in errs if x)[:200] or 'validation error'}")
        return SubmissionResult(False, "", f"{summary}; clicked Submit but the site never showed a confirmation, so I'm not marking it submitted. Check your email or the site, then click 'I submitted it'.")

    @staticmethod
    def _confirmation(page, before_url: str | None) -> tuple[bool, str]:
        try:
            body = page.inner_text("body")
        except Exception:  # noqa: BLE001
            return False, ""
        m = _CONFIRM_TEXT.search(body)
        url_hit = _CONFIRM_URL.search(page.url) and (before_url is None or page.url != before_url)
        if m or url_hit:
            ref = _REF.search(body)
            return True, (f"{ref.group(1)} | " if ref else "") + page.url[:150]
        return False, ""
