"""Every email in one layout, and the invitation link that registers a vendor.

    python test_mail_layout.py

Mail goes to Django's in-memory outbox; nothing leaves the machine.

  ONE LAYOUT: "[Company] Subject", a greeting, the paragraphs, a button where
  the text had a bare link (labelled from what the link does), a sign-off and
  a footer, as HTML with the same words in a plain-text part. Body text is
  escaped, never trusted as HTML.

  ONE CLICK: opening a vendor's invitation link creates their login and signs
  them in, with no form. The same link signs them in again until they choose
  a password, which spends it; the password then works. An email that already
  has a DOCKET login still needs that login's password. A company that already
  has an account cannot be claimed again.

  THE INVITATION LEADS TO THE TENDER: an unclaimed vendor's invitation link
  carries `next`, the bid room it is about.
"""
import json
import os
import sys

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "docket.settings")
os.environ.setdefault("DEMO_LOGIN", "0")
django.setup()

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from django.conf import settings                           # noqa: E402
from django.contrib.auth.models import User                # noqa: E402
from django.core import mail                               # noqa: E402
from django.test import Client                             # noqa: E402
from django.test.runner import DiscoverRunner              # noqa: E402
from django.test.utils import override_settings, setup_test_environment  # noqa: E402

settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
settings.DEMO_LOGIN = False
settings.PUBLIC_BASE_URL = "https://docket.example"
settings.EMAIL_REPLY_TO = ["purchasing@example.org"]

setup_test_environment()
_runner = DiscoverRunner(verbosity=0, interactive=False)
_old_db = _runner.setup_databases()

from core import mail_format                                        # noqa: E402
from core.account_views import _mint                                # noqa: E402
from core.models import ActionToken, OrgSetting, Persona, Profile, Supplier  # noqa: E402
from core.notify import _mail_unclaimed, notify_users               # noqa: E402
from core.util import rid                                           # noqa: E402

PASSED, FAILED = [], []


def ok(label, cond, extra=""):
    (PASSED if cond else FAILED).append(label)
    print(("  PASS  " if cond else "  FAIL  ") + label
          + (f"  - {extra}" if extra and not cond else ""))


OrgSetting.objects.update_or_create(pk=1, defaults={"data": {"name": "Acme Foods", "accent": "forest"}})


def html_of(msg):
    return next((c for c, t in getattr(msg, "alternatives", []) if t == "text/html"), "")


print("\nthe layout")
msg = mail_format.compose(
    "ehi@example.org", "Invitation to tender: AGO",
    "Acme invites your sealed bid for ACM-001 - AGO.\n\n"
    "- Closes 26 Nov at 16:30\n- Lagos delivery\n\n"
    "Open the invitation to bid:\n\n"
    "https://docket.example/?register=abcdefghijklmnop&next=/app/bidroom/t9\n\n"
    "Questions? <script>alert(1)</script>",
    name="Ehi Ventures")
page = html_of(msg)
ok("the subject carries the company", msg.subject == "[Acme Foods] Invitation to tender: AGO", msg.subject)
ok("replies go to the team mailbox", msg.reply_to == ["purchasing@example.org"], msg.reply_to)
ok("there is an HTML part and a plain-text part", bool(page) and "Hello Ehi Ventures," in msg.body)
ok("the subject is the heading", ">Invitation to tender: AGO</h1>" in page)
ok("a link on its own line becomes a labelled button",
   'href="https://docket.example/?register=abcdefghijklmnop&amp;next=/app/bidroom/t9"' in page
   and ">Open the invitation</a>" in page)
ok("with the address underneath for clients that block buttons", "If the button does not work" in page)
ok("dash lines become a list", "<ul" in page and ">Closes 26 Nov at 16:30</li>" in page)
ok("body text is escaped, not trusted as HTML", "<script>" not in page and "&lt;script&gt;" in page)
ok("the workspace accent paints the button", "#0f6b45" in page)
ok("signed by the company", "Regards,<br><strong>Acme Foods</strong>" in page and "Regards,\nAcme Foods" in msg.body)
ok("the footer says where replies go", "Reply to this email to reach purchasing@example.org" in page)
ok("the plain text keeps the link with its label",
   "Open the invitation:\nhttps://docket.example/?register=abcdefghijklmnop&next=/app/bidroom/t9" in msg.body)
ok("no demo banner on a real workspace", "sample data" not in page)

plain, page = mail_format.render("Register", "Dear Ada,\n\nPlease register.")
ok("a body that greets already is not greeted twice", "Hello" not in plain and plain.startswith("Dear Ada,"))
plain, page = mail_format.render("Published", "It is live.", action=("Open in DOCKET", "https://docket.example/app/tender/t1"))
ok("an action becomes a button after the text", ">Open in DOCKET</a>" in page and plain.index("It is live.") < plain.index("Open in DOCKET:"))
for url, label in [("https://x/?rtoken=abc123", "Choose a new password"), ("https://x/?vtoken=abc", "Confirm your email"),
                   ("https://x/?itoken=abc", "Accept the invitation"), ("https://x/?register=1", "Register as a vendor"),
                   ("https://x/?register=abcdefghijk", "Activate your vendor account"), ("https://x/app/tender/1", "Open in DOCKET")]:
    ok(f"button label for {url.split('/')[-1] or url}", mail_format.button_label(url) == label, mail_format.button_label(url))
with override_settings(DEMO_LOGIN=True):
    _, page = mail_format.render("Hi", "Text.")
    ok("the demo says it is sample data", "sample data" in page)


print("\nnotifications use it")
p = Persona.objects.create(id=rid("u"), name="Funke Adeyemi", role="procurement", title="Procurement")
staff = User.objects.create_user(username="funke@example.org", email="funke@example.org", password="x")
Profile.objects.create(user=staff, persona=p)
mail.outbox = []
notify_users([staff], "Published: AGO", "ACM-001 is live.", tender_id="t9")
m = mail.outbox[0] if mail.outbox else None
ok("a notification is one formatted email", m is not None and m.subject == "[Acme Foods] Published: AGO" and html_of(m))
ok("greeting the person by name", m is not None and "Hello Funke Adeyemi," in m.body)
ok("with a button back to the tender", m is not None and 'href="https://docket.example/app/tender/t9"' in html_of(m))


print("\nan unclaimed vendor's invitation")
sup = Supplier.objects.create(id=rid("s"), name="Ehi Ventures", category="Fuel", location="Lagos",
                              contact_email="ehi@example.org", contact_person="Ehi Osu")
mail.outbox = []
sent = _mail_unclaimed(sup.id, "Invitation to tender: AGO", "Acme invites your bid.", next_path="/app/bidroom/t9")
m = mail.outbox[0] if mail.outbox else None
ok("it is sent, and says so", sent is True and m is not None)
ok("its link registers and then opens the bid room",
   m is not None and "&next=/app/bidroom/t9" in m.body and ">Open the invitation</a>" in html_of(m))
ok("greeting the vendor's contact", m is not None and "Hello Ehi Osu," in m.body)


class Boom:
    def __init__(self, *a, **k): pass
    def send_messages(self, messages): raise OSError("relay down")


sys.modules["mailboom"] = type(sys)("mailboom")
sys.modules["mailboom"].Boom = Boom
with override_settings(EMAIL_BACKEND="mailboom.Boom"):
    ok("a refused send is reported, not counted as reached",
       _mail_unclaimed(sup.id, "Invitation", "Body", next_path="/app/bidroom/t9") is False)


print("\none click")
c = Client()
tok = ActionToken.objects.filter(kind="vendor_claim", payload__supplierId=sup.id).first().token


def claim(**body):
    r = c.post("/api/register/claim/", data=json.dumps({"token": tok, **body}), content_type="application/json")
    return r.status_code, json.loads(r.content or b"{}")


r = c.get(f"/api/register/claim/?token={tok}")
info = json.loads(r.content)["supplier"]
ok("the link names the company first", r.status_code == 200 and info["name"] == "Ehi Ventures"
   and info["existingAccount"] is False and info["returning"] is False, info)
mail.outbox = []
code, body = claim(auto=True)
user = User.objects.filter(username="ehi@example.org").first()
ok("opening it registers the vendor and signs them in", code == 200 and body.get("token") and body.get("claimed"), body)
ok("the login belongs to the company", user is not None and user.profile.supplier_id == sup.id)
ok("and has no password yet", user is not None and not user.has_usable_password())
ok("a welcome email with a way back in",
   any(x.subject == "[Acme Foods] You're registered as a vendor" and ">Sign in to DOCKET</a>" in html_of(x)
       for x in mail.outbox), [x.subject for x in mail.outbox])
code, body = claim(auto=True)
ok("the same link signs them in again", code == 200 and body.get("token") and body.get("returning"), body)
info = json.loads(c.get(f"/api/register/claim/?token={tok}").content)["supplier"]
ok("and the page knows they are returning", info["returning"] is True and info["existingAccount"] is False, info)
ok("still one login for the company", Profile.objects.filter(supplier=sup).count() == 1)
code, body = claim(password="short")
ok("a short password is refused", code == 400)
code, body = claim(password="a-good-password")
ok("choosing a password", code == 200 and body.get("passwordSet"), body)
r = c.get(f"/api/register/claim/?token={tok}")
spent = json.loads(r.content)
ok("spends the link", r.status_code == 410)
ok("which then says they are registered and how to sign in, not that it is broken",
   spent.get("registered") is True and spent.get("email") == "ehi@example.org"
   and spent.get("name") == "Ehi Ventures", spent)
r = c.get("/api/register/claim/?token=not-a-real-token")
ok("a link that never existed still says so", r.status_code == 410 and "registered" not in json.loads(r.content))
r = c.post("/api/auth/login/", data=json.dumps({"username": "ehi@example.org", "password": "a-good-password"}),
           content_type="application/json")
ok("and the password signs in", r.status_code == 200, r.content[:120])

print("\nan email that already has a login")
sup2 = Supplier.objects.create(id=rid("s"), name="Staff Side Ltd", category="IT", location="Abuja",
                               contact_email="funke@example.org")
tok = _mint("vendor_claim", "funke@example.org", {"supplierId": sup2.id}).token
info = json.loads(c.get(f"/api/register/claim/?token={tok}").content)["supplier"]
ok("the page is told to ask for that login's password", info["existingAccount"] is True, info)
code, body = claim(auto=True)
ok("one click does not take over an existing login", code == 409, body)
code, body = claim(password="wrong-password")
ok("the wrong password is refused", code == 401, body)
code, body = claim(password="x")
staff.refresh_from_db()
ok("the right one joins the vendor to it", code == 200 and staff.profile.supplier_id == sup2.id, body)

print("\na company that already has an account")
sup3 = Supplier.objects.create(id=rid("s"), name="Taken Ltd", category="IT", location="Abuja",
                               contact_email="taken@example.org")
other = User.objects.create_user(username="someone@example.org", password="x")
Profile.objects.create(user=other, supplier=sup3)
tok = _mint("vendor_claim", "taken@example.org", {"supplierId": sup3.id}).token
code, body = claim(auto=True)
ok("cannot be claimed again through an old link", code == 409, body)

_runner.teardown_databases(_old_db)
print(f"\n{len(PASSED)} passed, {len(FAILED)} failed")
sys.exit(1 if FAILED else 0)
