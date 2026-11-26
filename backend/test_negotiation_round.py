"""A negotiation round that shows vendors their position, end to end.

    python test_negotiation_round.py

  SEALED FIRST. A sealed tender shows nobody a position before its recorded
  opening, and a round that would rank vendors cannot be created until then.

  THEN POSITIONS. After the opening the buyer opens a round with positions
  shown: each vendor's opened offer is carried in as their starting bid, they
  see their rank overall and on every line (never a price or a name), and
  they lower their prices in place until it closes.

  NOTHING ELSE CHANGES. An ordinary later round still takes fresh sealed bids,
  and the buyer still sees nothing of the round's prices until its opening.
"""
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
from django.test.utils import setup_test_environment       # noqa: E402

settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
settings.DEMO_LOGIN = False

setup_test_environment()
_runner = DiscoverRunner(verbosity=0, interactive=False)
_old_db = _runner.setup_databases()

from core.models import AuthToken, Bid, OrgSetting, Persona, Profile, Supplier, Tender  # noqa: E402
from core.util import DAY_MS, now_ms, rid                                               # noqa: E402

PASSED, FAILED = [], []
c = Client()
J = "application/json"


def ok(label, cond, extra=""):
    (PASSED if cond else FAILED).append(label)
    print(("  PASS  " if cond else "  FAIL  ") + label + ("" if cond else f"  - {extra}"))


def call(method, path, key, body=None):
    fn = getattr(c, method.lower())
    r = fn(path, body if body is not None else {}, content_type=J, HTTP_AUTHORIZATION="Bearer " + key)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {}


def buyer(name, role):
    p = Persona.objects.create(id=rid("u"), name=name, role=role, title=role.title())
    u = User.objects.create_user(username=f"{p.id}@x.test", password="x")
    Profile.objects.create(user=u, persona=p)
    return AuthToken.objects.create(key=rid("k") + rid("k"), user=u, created=now_ms()).key


def vendor(name):
    s = Supplier.objects.create(id=rid("s"), name=name, category="Fuel", location="Lagos",
                                contact_email=f"{name.split()[0].lower()}@x.test", registered_at=now_ms())
    u = User.objects.create_user(username=f"{s.id}@x.test", email=f"{s.id}@x.test", password="x")
    Profile.objects.create(user=u, supplier=s)
    return s, AuthToken.objects.create(key=rid("k") + rid("k"), user=u, created=now_ms()).key


def view(key, tid):
    return next((t for t in call("GET", "/api/bootstrap/", key)[1]["tenders"] if t["id"] == tid), None)


OrgSetting.objects.update_or_create(pk=1, defaults={"data": {"approvalThreshold": 0, "lineManagerApproval": False}})
PROC = buyer("Amara Okafor", "procurement")
A, A_K = vendor("Alpha Fuels")
B, B_K = vendor("Beta Fuels")
C, C_K = vendor("Gamma Fuels")

code, out = call("POST", "/api/tenders/", PROC, {
    "title": "AGO", "type": "RFQ", "category": "Fuel", "techWeight": 0,
    "criteria": [{"name": "Quality", "weight": 100}], "scope": "Diesel.",
    "invited": [A.id, B.id, C.id], "technicalDocumentRequired": False,
    "deadline": now_ms() + 2 * DAY_MS, "submit": True,
    "lines": [{"desc": "AGO Ikotun", "qty": 100, "unit": "litre"},
              {"desc": "AGO Mowe", "qty": 100, "unit": "litre"}]})
assert code == 200, out
t = Tender.objects.get(pk=out["id"])
L1, L2 = t.lines[0]["id"], t.lines[1]["id"]

print("\n-- sealed first")
call("POST", f"/api/tenders/{t.id}/bids/", A_K, {"decl": True, "lines": {L1: 2000, L2: 2500}})
call("POST", f"/api/tenders/{t.id}/bids/", B_K, {"decl": True, "lines": {L1: 2100, L2: 2300}})
call("POST", f"/api/tenders/{t.id}/bids/", C_K, {"decl": True, "lines": {L1: 2200, L2: 2400}})
v = view(A_K, t.id)
ok("a sealed tender shows no position before the opening", v["standing"] is None and v["bidMode"] == "closed", v["standing"])
Tender.objects.filter(pk=t.id).update(deadline=now_ms() - 1000)
code, out = call("POST", f"/api/tenders/{t.id}/rounds/", PROC,
                 {"name": "Negotiation", "deadline": now_ms() + DAY_MS, "openBidding": True})
ok("a round with positions cannot be made before the earlier bids are opened", code == 409, out)
code, out = call("POST", f"/api/tenders/{t.id}/open/", PROC)
ok("the recorded opening", code == 200, out)

print("\n-- then positions")
code, out = call("POST", f"/api/tenders/{t.id}/rounds/", PROC,
                 {"name": "Negotiation", "deadline": now_ms() + DAY_MS, "openBidding": True})
ok("after it, the round is created", code == 200 and out["round"]["openBidding"] is True, out)
rid2 = out["round"]["id"]
mail.outbox = []
code, out = call("POST", f"/api/rounds/{rid2}/open/", PROC)
ok("and opened", code == 200, out)
ok("every vendor's offer is carried in", Bid.objects.filter(round_id=rid2).count() == 3)
carried = Bid.objects.get(round_id=rid2, supplier_id=A.id)
ok("unsealed, with the same prices", carried.amount is not None and carried.sealed_blob is None
   and carried.lines == {L1: 2000, L2: 2500}, carried.lines)
ok("the vendors are told their offer is in and they can see where they stand",
   any("already in" in m.body and "where your price stands" in m.body for m in mail.outbox),
   [m.subject for m in mail.outbox])
v = view(A_K, t.id)
s = v["standing"] or {}
ok("the bid room behaves as open bidding", v["bidMode"] == "open")
ok("A sees their overall position", s.get("position") == 2 and s.get("of") == 3, s)
ok("and their rank on each line", s.get("lines", {}).get(L1) == {"position": 1, "of": 3}
   and s.get("lines", {}).get(L2) == {"position": 3, "of": 3}, s.get("lines"))
ok("but no other vendor's price or name", "Beta" not in str(v.get("standing")) and "2300" not in str(v.get("standing")))
code, out = call("POST", f"/api/tenders/{t.id}/bids/", A_K, {"decl": True, "lines": {L1: 2000, L2: 2200}})
ok("A lowers a price in place, no withdrawal", code == 200 and Bid.objects.filter(round_id=rid2, supplier_id=A.id).count() == 1, out)
s = view(A_K, t.id)["standing"]
ok("and sees the new position", s["lines"][L2] == {"position": 1, "of": 3} and s["position"] == 1, s)
ok("the earlier round's bid is untouched", Bid.objects.filter(tender=t, supplier_id=A.id).exclude(round_id=rid2)
   .first().lines == {L1: 2000, L2: 2500})
bv = view(PROC, t.id)
ok("the buyer's view keeps the tender's own mode", bv["bidMode"] == "closed")

print("\n-- nothing else changes")
from core.models import ProcurementRound  # noqa: E402
r2 = ProcurementRound.objects.get(pk=rid2)
r2.status = "completed"; r2.save(update_fields=["status"])
code, out = call("POST", f"/api/tenders/{t.id}/rounds/", PROC, {"name": "Best and final", "deadline": now_ms() + DAY_MS})
ok("an ordinary round is still created without positions", code == 200 and out["round"]["openBidding"] is False, out)
call("POST", f"/api/rounds/{out['round']['id']}/open/", PROC)
ok("and carries nothing in", Bid.objects.filter(round_id=out["round"]["id"]).count() == 0)
v = view(A_K, t.id)
ok("its bid room is sealed again", v["bidMode"] == "closed" and v["standing"] is None, v["standing"])

_runner.teardown_databases(_old_db)
print(f"\n{len(PASSED)} passed, {len(FAILED)} failed")
sys.exit(1 if FAILED else 0)
