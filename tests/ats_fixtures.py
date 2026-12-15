"""A tiny local imitation of employer application sites, used to exercise the real browser connector end to end
without ever touching a real employer. Layouts mimic the common patterns (labels + required stars, a file input,
selects, radio groups, EEO questions, consent boxes, CAPTCHA widgets)."""
from __future__ import annotations

import threading
from email.parser import BytesParser
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STYLE = "<style>body{font:15px sans-serif;margin:30px}.field{margin:10px 0}label{display:block}</style>"


def _form(action: str, extra: str = "", error: str = "", name_mode: str = "split", consent: bool = False, captcha: bool = False) -> str:
    name = ('<div class="field"><label for="first_name">First Name <span>*</span></label><input id="first_name" name="first_name" required></div>'
            '<div class="field"><label for="last_name">Last Name <span>*</span></label><input id="last_name" name="last_name" required></div>'
            if name_mode == "split" else
            '<div class="field"><label for="name">Full name</label><input id="name" name="name" required></div>')
    return f"""<html><head><meta charset=utf-8>{STYLE}</head><body><h1>Apply: Data Engineer</h1>
{'<div role="alert" class="error">' + error + '</div>' if error else ''}
<form id="application_form" method="POST" action="{action}" enctype="multipart/form-data">
{name}
<div class="field"><label for="email">Email <span>*</span></label><input id="email" name="email" type="email" required></div>
<div class="field"><label for="phone">Phone</label><input id="phone" name="phone" type="tel"></div>
<div class="field"><label for="resume">Resume/CV *</label><input id="resume" name="resume" type="file" required></div>
<div class="field"><label for="linkedin">LinkedIn Profile</label><input id="linkedin" name="linkedin"></div>
<div class="field"><label for="cover">Cover Letter</label><textarea id="cover" name="cover_letter"></textarea></div>
<div class="field"><label for="auth">Are you legally authorized to work in the United States? *</label>
  <select id="auth" name="auth" required><option value="">Select...</option><option>Yes</option><option>No</option></select></div>
<fieldset><legend>Will you now or in the future require visa sponsorship? *</legend>
  <label><input type="radio" name="sponsor" value="Yes" required> Yes</label><label><input type="radio" name="sponsor" value="No"> No</label></fieldset>
<div class="field"><label for="salary">What are your salary expectations?</label><input id="salary" name="salary"></div>
<div class="field"><label for="gender">Gender</label><select id="gender" name="gender"><option value="">Select</option><option>Male</option><option>Female</option><option>Decline to self-identify</option></select></div>
{extra}
{'<label><input type="checkbox" name="consent" required> I agree to the processing of my personal data</label>' if consent else ''}
{'<div class="g-recaptcha" data-sitekey="test"></div>' if captcha else ''}
<button type="submit">Submit Application</button></form></body></html>"""


class State:
    def __init__(self):
        self.submissions: list[dict] = []
        self.lock = threading.Lock()


def make_handler(state: State):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # silence
            pass

        def _send(self, html: str, code: int = 200):
            b = html.encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):  # noqa: N802
            p = self.path.split("?")[0].rstrip("/")
            pages = {
                "/greenhouse/jobs/1": _form("/greenhouse/submit"),
                "/greenhouse/jobs/3": _form("/greenhouse/reject"),
                "/lever/jobs/1/apply": _form("/lever/submit", name_mode="full", consent=True),   # consent box -> needs the human
                "/lever/jobs/2/apply": _form("/lever/submit", name_mode="full"),
                "/ashby/jobs/1/application": _form("/ashby/submit", captcha=True),
                "/workable/jobs/1/apply": _form("/workable/submit"),
                "/lever/jobs/9/apply": "<html><body><h1>Sign in to apply</h1><p>Create an account to apply.</p></body></html>",
                "/lever/jobs/8/apply": "<html><body><h1>Position closed</h1></body></html>",
            }
            self._send(pages.get(p, "<h1>not found</h1>"), 200 if p in pages else 404)

        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(n)
            msg = BytesParser(policy=default).parsebytes(b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + body)
            fields: dict = {}
            for part in msg.iter_parts():
                nm = part.get_param("name", header="content-disposition")
                fn = part.get_filename()
                data = part.get_payload(decode=True) or b""
                fields[nm] = {"filename": fn, "size": len(data), "magic": data[:4].decode("latin1")} if fn is not None else data.decode()
            site = self.path.strip("/").split("/")[0]
            if self.path == "/greenhouse/reject":
                return self._send(_form("/greenhouse/reject", error="Email is invalid"))
            missing = [k for k in (("first_name", "last_name") if site in ("greenhouse", "workable", "ashby") else ("name",)) + ("email",) if not fields.get(k)]
            if missing or not (fields.get("resume") or {}).get("size"):
                return self._send(_form(f"/{site}/submit", error="Please complete required fields: " + ", ".join(missing or ["resume"])))
            with state.lock:
                state.submissions.append({"site": site, **fields})
            if site == "workable":   # honest-failure case: accepted? unknown - page never says so
                return self._send("<html><body><p>Processing…</p></body></html>")
            self._send("<html><body><h1>Thank you for applying!</h1><p>Your application has been submitted.</p><p>Confirmation ID: GH-TEST-12345</p></body></html>")
    return H


def start_server():
    state = State()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, state, f"http://127.0.0.1:{srv.server_address[1]}"
