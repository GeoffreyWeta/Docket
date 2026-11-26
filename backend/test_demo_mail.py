"""The demo's mail: real for the people on the list, the log for everybody else.

    python test_demo_mail.py

Nothing leaves the machine: the real backend is Django's in-memory one.

  MAIL_ALLOW SWITCHES THE GUARD ON over a real relay, and only over a real
  relay: a workspace with no relay still prints to the log, and a workspace
  without the list is untouched.

  ONLY LISTED ADDRESSES AND @DOMAINS GET REAL MAIL, matched without regard to
  case or display name; a subdomain is not its parent. Everybody else's copy
  goes to the log and still counts as handled, as the log-only backend did.

  THE SUBJECT SAYS [DEMO] once, never twice.

  LINKS CARRY THE DEMO'S PATH, both the ones built from a request and the ones
  built from settings, so an invited vendor lands in the demo, not the real
  workspace.
"""
import contextlib
import io
import os
import subprocess
import sys

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "docket.settings")
django.setup()

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from django.core import mail                   # noqa: E402
from django.core.mail import EmailMessage      # noqa: E402
from django.test import RequestFactory         # noqa: E402
from django.test.utils import override_settings  # noqa: E402

from core import mail_guard                    # noqa: E402

PASSED, FAILED = [], []


def ok(label, cond, extra=""):
    (PASSED if cond else FAILED).append(label)
    print(("  PASS  " if cond else "  FAIL  ") + label
          + (f"  - {extra}" if extra and not cond else ""))


print("\nswitching it on")
here = os.path.dirname(os.path.abspath(__file__))
probe = ("import django,os;os.environ['DJANGO_SETTINGS_MODULE']='docket.settings';django.setup();"
         "from django.conf import settings as s;"
         "print(s.EMAIL_BACKEND, s.MAIL_DELIVERY_BACKEND, s.PUBLIC_PATH_PREFIX or '-', "
         "','.join(sorted(s.MAIL_ALLOW)) or '-', s.MAIL_SUBJECT_TAG or '-')")
base = {k: v for k, v in os.environ.items()
        if not k.startswith(("MS365_", "MAIL_", "EMAIL_", "PUBLIC_PATH"))}


def settings_with(**env):
    out = subprocess.run([sys.executable, "-c", probe], cwd=here, env={**base, **env},
                         capture_output=True, text=True)
    return out.stdout.strip().split(" ") if out.returncode == 0 else [out.stderr[-300:]]


SMTP = "django.core.mail.backends.smtp.EmailBackend"
CONSOLE = "django.core.mail.backends.console.EmailBackend"
got = settings_with(EMAIL_HOST="smtp.example.test", MAIL_ALLOW=" @EatnGo-Africa.com, A@gmail.com ",
                    MAIL_SUBJECT_TAG="[DEMO]", PUBLIC_PATH_PREFIX="/demo/")
ok("a list over a relay puts the guard in front of SMTP",
   got[:2] == [mail_guard.GUARD, SMTP], got)
ok("the list is read lower-case and trimmed", got[3:4] == ["@eatngo-africa.com,a@gmail.com"], got)
ok("the path prefix is normalised to /demo", got[2:3] == ["/demo"], got)
got = settings_with(MAIL_ALLOW="@eatngo-africa.com")
ok("no relay: the log, guard or no guard", got[:2] == [CONSOLE, CONSOLE], got)
got = settings_with(EMAIL_HOST="smtp.example.test")
ok("no list, no tag: plain SMTP, exactly as before", got[:3] == [SMTP, SMTP, "-"], got)


print("\nwho gets real mail")
LIVE = dict(EMAIL_BACKEND=mail_guard.GUARD,
            MAIL_DELIVERY_BACKEND="django.core.mail.backends.locmem.EmailBackend",
            MAIL_ALLOW={"@eatngo-africa.com", "a@gmail.com"}, MAIL_SUBJECT_TAG="[DEMO]")


def send(to, subject="[Kestrel] Invitation to tender: AGO", cc=()):
    mail.outbox = []
    printed = io.StringIO()
    with override_settings(**LIVE), contextlib.redirect_stdout(printed):
        n = EmailMessage(subject, "body", "DOCKET <noreply@docket.example>", list(to), cc=list(cc)).send()
    return n, list(mail.outbox), printed.getvalue()


n, out, printed = send(["buyer@eatngo-africa.com"])
ok("a listed domain is sent for real", n == 1 and len(out) == 1 and out[0].to == ["buyer@eatngo-africa.com"])
ok("its subject is tagged", out and out[0].subject == "[DEMO] [Kestrel] Invitation to tender: AGO",
   out and out[0].subject)
ok("and nothing of it is printed", printed == "", printed[:200])

n, out, printed = send(["Ehi <A@Gmail.COM>"])
ok("a listed address matches whatever its case and display name", len(out) == 1, out)

n, out, printed = send(["stranger@gmail.com"])
ok("an unlisted address gets no real mail", out == [])
ok("its copy is printed to the log instead", "To: stranger@gmail.com" in printed, printed[:200])
ok("and it still counts as handled, as before", n == 1, n)

n, out, printed = send(["x@sub.eatngo-africa.com"])
ok("a subdomain is not the listed domain", out == [])

n, out, printed = send(["buyer@eatngo-africa.com", "stranger@gmail.com"], cc=["a@gmail.com", "b@gmail.com"])
ok("a mixed message sends only to the listed people",
   len(out) == 1 and out[0].to == ["buyer@eatngo-africa.com"] and out[0].cc == ["a@gmail.com"],
   out and (out[0].to, out[0].cc))
ok("and logs the rest", "stranger@gmail.com" in printed and "b@gmail.com" in printed
   and "buyer@eatngo-africa.com" not in printed, printed[:300])

n, out, printed = send(["buyer@eatngo-africa.com"], subject="[DEMO] Already tagged")
ok("the tag is never doubled", out and out[0].subject == "[DEMO] Already tagged", out and out[0].subject)

with override_settings(**{**LIVE, "MAIL_ALLOW": set()}):
    ok("an empty list with a tag allows everybody", mail_guard.allowed("anyone@anywhere.test"))


print("\nlinks lead back into the demo")
from core import account_views, invite_views, util  # noqa: E402

with override_settings(PUBLIC_BASE_URL="https://docket.example", PUBLIC_PATH_PREFIX="/demo"):
    ok("links built from settings carry /demo", util.base_url() == "https://docket.example/demo",
       util.base_url())
    req = RequestFactory().get("/api/whatever/")
    link = account_views._link(req, "register", "tok123")
    ok("links built from the request carry /demo", link == "http://testserver/demo/?register=tok123", link)
with override_settings(PUBLIC_BASE_URL="https://docket.example", PUBLIC_PATH_PREFIX=""):
    ok("the real workspace's links are unchanged", util.base_url() == "https://docket.example")
    link = account_views._link(RequestFactory().get("/api/x/"), "rtoken", "t")
    ok("request links on the real workspace are unchanged", link == "http://testserver/?rtoken=t", link)

with override_settings(EMAIL_BACKEND=mail_guard.GUARD,
                       MAIL_DELIVERY_BACKEND="core.graph_mail.GraphEmailBackend"):
    ok("the guard over Microsoft 365 keeps the 365 bulk cap",
       invite_views.send_cap() == invite_views.GRAPH_SEND_CAP, invite_views.send_cap())

print(f"\n{len(PASSED)} passed, {len(FAILED)} failed")
sys.exit(1 if FAILED else 0)
