"""Where each line is delivered, and the products a line is picked from.

    python test_line_location.py

  A LINE CARRIES A DELIVERY LOCATION. Optional, one of the company's own sites
  as ENG-Analytics knows them (delivery_sites.json: stores, the commissaries,
  the head office): "ikotun" is saved as Ikotun, a place that is not a site is
  refused with a sentence, blank stays blank. A location already on a draft
  survives a save untouched.

  VENDORS SEE IT. The price cap is stripped from what a vendor gets; the
  location is not, because diesel to Magboro is not priced like diesel to Kano.

  MESSAGES NAME THE LINE WITH ITS PLACE. The same product can be on two
  lines, so "AGO (Diesel)" alone does not say which.

  THE PRODUCT LIST HOLDS TOGETHER. Every product's unit is one the unit
  dropdown offers, so picking a product never fills in a unit the server
  refuses.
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
from django.test import Client                             # noqa: E402
from django.test.utils import setup_test_environment       # noqa: E402
from django.test.runner import DiscoverRunner              # noqa: E402

settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
settings.DEMO_LOGIN = False

setup_test_environment()
_runner = DiscoverRunner(verbosity=0, interactive=False)
_old_db = _runner.setup_databases()

from core import vocab                                              # noqa: E402
from core.models import AuthToken, Profile, Tender                  # noqa: E402
from core.seed import seed_all                                      # noqa: E402
from core.util import DAY_MS, line_name, now_ms, rid                # noqa: E402
from core.views import tender_view                                  # noqa: E402

PASSED, FAILED = [], []


def ok(label, cond, extra=""):
    (PASSED if cond else FAILED).append(label)
    print(("  PASS  " if cond else "  FAIL  ") + label
          + (f"  - {extra}" if extra and not cond else ""))


seed_all()

# ------------------------------------------------------------------ the lists

print("\nthe product list")
products = vocab.VOCAB["products"]
names = [p[0] for p in products]
ok("AGO, LPG and LPG cylinders are on it",
   names == ["AGO (Diesel)", "LPG (Cooking Gas)", "LPG Cylinder (Cooking Gas in Cylinder)"], names)
ok("every product's unit is on the unit list", all(p[1] in vocab.UNITS for p in products),
   [p[1] for p in products if p[1] not in vocab.UNITS])
ok("cylinder is a unit", vocab.unit("cylinders") == "cylinder")

print("\nnaming a line")
ok("with a place", line_name({"desc": "AGO (Diesel)", "location": "Lagos"}) == "AGO (Diesel) · Lagos")
ok("without one", line_name({"desc": "AGO (Diesel)", "location": ""}) == "AGO (Diesel)")
ok("from before lines had places", line_name({"desc": "Cups"}) == "Cups")

# ------------------------------------------------------------------ the endpoint

print("\nsaving lines with places")
u = User.objects.create_user(username="loctest@x.test", password="x")
Profile.objects.create(user=u, persona_id="u1")
H = {"HTTP_AUTHORIZATION": "Bearer " + AuthToken.objects.create(
    key=rid("k") + rid("k"), user=u, created=now_ms()).key}
c = Client()

base = {"title": "Fuel for the stores", "type": "RFQ", "category": "Fuel, diesel & gas",
        "deadline": now_ms() + 10 * DAY_MS, "techWeight": 60, "invited": ["s5"],
        "criteria": [{"name": "Quality", "weight": 100}],
        "lines": [{"desc": "AGO (Diesel)", "qty": 33000, "unit": "litre", "price": 1250, "location": "ikotun"},
                  {"desc": "AGO (Diesel)", "qty": 12000, "unit": "litre", "location": "MAGBORO"},
                  {"desc": "LPG Cylinder (Cooking Gas in Cylinder)", "qty": 40, "unit": "cylinder"}]}
r = c.post("/api/tenders/", base, content_type="application/json", **H)
ok("a draft with places saves", r.status_code == 200, r.content)
tid = r.json()["id"] if r.status_code == 200 else None
if tid:
    t = Tender.objects.get(pk=tid)
    ok("a place is stored in the list's spelling", t.lines[0]["location"] == "Ikotun", t.lines[0])
    ok("a second line of the same product keeps its own place", t.lines[1]["location"] == "Magboro", t.lines[1])
    ok("a line with no place stays blank", t.lines[2]["location"] == "", t.lines[2])
    ok("the cylinder line keeps its unit", t.lines[2]["unit"] == "cylinder", t.lines[2])


    # A location saved before the list changed must survive a save of the
    # draft that does not touch it.
    t.lines[2]["location"] = "Old Depot"
    t.save()
    again = {**base, "lines": [{**l, "id": t.lines[i]["id"]} for i, l in enumerate(base["lines"])]}
    again["lines"][2]["location"] = "Old Depot"
    r = c.patch(f"/api/tenders/{tid}/", again, content_type="application/json", **H)
    ok("an unchanged old location survives a save", r.status_code == 200, r.content)
    if r.status_code == 200:
        ok("as it was", Tender.objects.get(pk=tid).lines[2]["location"] == "Old Depot")

print("\nwhat vendors see")
# A live demo tender the vendor is invited to and has cleared the agreements
# for (a draft is not shown to vendors at all).
live = Tender.objects.get(pk="t2")
live.lines[0]["location"] = "Mowe"
seen = tender_view(live, {"role": "supplier", "supplierId": "s2"})
ok("a vendor sees where a line goes", seen["lines"][0].get("location") == "Mowe", seen["lines"][0])
ok("and still not the price cap", all("price" not in l for l in seen["lines"]), seen["lines"])

print("\nthe site list")
from core import vocab  # noqa: E402
names = set(vocab.DELIVERY_SITES)
ok("the commissaries and head office are sites", {"Magboro", "Mowe", "Abiola Way Abeokuta", "Head Office"} <= names)
ok("so are the open stores", {"Ikotun", "Admiralty I", "Wuse II", "LASU Iba"} <= names)
ok("closed stores are left out", not ({"Banana Island", "Zoo Road"} & names))
ok("a state is not a site", "Lagos" not in names)
ok("every site has a group and search words", all(x["group"] and isinstance(x["words"], list) for x in vocab.SITES))
ok("the analytics spelling is read", vocab.delivery_site("IKORODU TOS BENSON") == "Ikorodu TOS Benson")

print("\nrefusing a place")
bad ={**base, "lines": [{"desc": "AGO (Diesel)", "qty": 10, "unit": "litre", "location": "Atlantis"}]}
r = c.post("/api/tenders/", bad, content_type="application/json", **H)
ok("a place that is not on the list is refused", r.status_code == 400, r.status_code)
ok("with a sentence saying so", "not one of the company's delivery sites" in r.json().get("error", ""), r.content)

_runner.teardown_databases(_old_db)
print(f"\n{len(PASSED)} passed, {len(FAILED)} failed")
for f in FAILED:
    print("  FAILED: " + f)
sys.exit(1 if FAILED else 0)
