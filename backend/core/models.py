"""DOCKET data model.

Timestamps are epoch milliseconds (BigInteger) end to end so the API payload
matches the frontend with zero conversion. JSON fields mirror the shapes the
UI consumes; sealing/blindness is enforced at serialization time in views.
"""
from django.db import models

from .util import now_ms as _now_ms
from .util import rid as _rid


# =====================================================================
#  Change tracking - what the outbound data feed reads
# =====================================================================
#
# DOCKET is a source system for somebody else's warehouse. A customer runs
# Redshift, or Snowflake, or BigQuery, or a SQL Server nobody has replaced
# since 2014, and the only integration that survives all four is one where
# they pull and we never hold their credentials. Pulling incrementally needs
# one thing this model did not have: a per-row answer to "changed since when".
#
# Three hazards had to be designed around rather than commented about, because
# each of them fails *silently* - the sync keeps working and quietly stops
# being complete:
#
#   1. `save(update_fields=[...])` is used throughout this codebase. A save
#      that lists its fields writes only those, so a timestamp set in save()
#      is computed and then dropped on the floor. Syncable.save() adds itself
#      to update_fields rather than trusting the caller to remember.
#
#   2. Queryset `.update()` never calls save() at all - it compiles straight
#      to SQL. There are a dozen of them (vendor invitations, round closure,
#      baseline backfill). SyncableQuerySet.update() injects the timestamp, so
#      the bypass stops being a bypass.
#
#   3. Deletes leave nothing behind. A row that is gone is indistinguishable
#      from a row that never matched the cursor, so the customer's warehouse
#      keeps it forever and diverges without either side noticing. Tombstone
#      + a post_delete signal records the death, cascades included.
#
# What is deliberately NOT here: a tenant key. DOCKET is single-tenant per
# deployment (see settings.SIGNUP_URL), so the feed is scoped by deployment and
# an API key needs no tenant column to be safe.

class SyncableQuerySet(models.QuerySet):
    """A queryset whose bulk `update()` still moves the sync cursor.

    Django's `.update()` is a direct UPDATE statement: no signals, no save(),
    no auto fields. That is exactly why it is used for bulk work, and exactly
    why it would have made the feed lie. Callers that genuinely want to move
    rows without publishing a change - a backfill, a data repair - pass
    `touch=False` and take responsibility for saying so.
    """

    def update(self, touch=True, **kwargs):
        if touch and "updated_at" not in kwargs:
            kwargs["updated_at"] = _now_ms()
        return super().update(**kwargs)


class Syncable(models.Model):
    """`updated_at` for anything the outbound feed exports.

    Epoch milliseconds, like every other timestamp here. Indexed because the
    feed's only query is `WHERE updated_at >= ? ORDER BY updated_at, id`, and
    an unindexed cursor turns every customer's five-minute sync into a table
    scan of the whole register.

    Ordering is on the pair, never on the timestamp alone: two rows written in
    the same millisecond are common (a bulk invite writes hundreds) and a
    cursor that cannot separate them either repeats a row or skips one. The id
    breaks the tie and makes the cursor total.
    """
    updated_at = models.BigIntegerField(default=0, db_index=True)

    objects = SyncableQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        self.updated_at = _now_ms()
        uf = kwargs.get("update_fields")
        if uf is not None:
            # The caller named their fields and did not know about this one.
            kwargs["update_fields"] = list(uf) + ["updated_at"]
        super().save(*args, **kwargs)


class Tombstone(models.Model):
    """A row that used to exist, so a downstream warehouse can delete its copy.

    Written by a post_delete signal rather than by turning every delete in the
    codebase into a soft delete: the signal fires for cascades too, and a
    cascade is where the rows a warehouse would otherwise keep forever
    actually come from - delete a tender and its bids, clarifications and
    documents go with it without a single line of view code mentioning them.

    `seq` is the cursor. An autoincrement rather than a timestamp because
    deletions are rare, ordered and never backdated, so the simplest monotonic
    thing is the right one.
    """
    seq = models.BigAutoField(primary_key=True)
    entity = models.CharField(max_length=32, db_index=True)   # feed name: "tender", "bid", ...
    row_id = models.CharField(max_length=64)
    at = models.BigIntegerField(default=0)

    class Meta:
        ordering = ["seq"]

    def __str__(self):
        return f"{self.entity}:{self.row_id}"




class Persona(Syncable):
    """Buyer-side demo personas (procurement / evaluator / approver / auditor)."""
    id = models.CharField(primary_key=True, max_length=16)
    name = models.CharField(max_length=80)
    role = models.CharField(max_length=20)
    title = models.CharField(max_length=80)

    # Who this person reports to. Separate from `role` on purpose: a role says
    # what you may do, a reporting line says whose work you may see. A CFO and a
    # buyer can hold the same capability and still owe an account to different
    # people, and rolling a team's numbers up needs the second fact, not the
    # first. Nulled rather than cascaded when a manager leaves, so deleting a
    # manager never deletes their reports.
    manager = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="reports")

    # Which rung of the delegation-of-authority ladder this person stands on -
    # an id into OrgSetting.data["approvalLevels"], blank for the majority of a
    # workspace who hold no signing authority at all. A plain CharField rather
    # than a foreign key because the ladder is configuration, not a table: an
    # organisation rewrites its authority limits far more often than it would
    # want a migration, and a level that is deleted should leave the person
    # standing on nothing rather than take them with it. See approvals.py.
    approval_level = models.CharField(max_length=16, blank=True, default="")

    def __str__(self):
        return f"{self.name} ({self.role})"

    def chain(self):
        """This person's management chain, nearest first. Cycle-safe: a loop
        introduced by an administrator stops the walk instead of hanging the
        request that discovered it."""
        out, seen, node = [], {self.id}, self.manager
        while node and node.id not in seen:
            out.append(node)
            seen.add(node.id)
            node = node.manager
        return out

    def descendants(self):
        """Everyone below this person, at any depth. One query, walked in memory:
        the org is tens of people, not thousands, and a recursive CTE here would
        buy nothing but a SQLite dependency."""
        everyone = list(Persona.objects.all())
        kids = {}
        for p in everyone:
            kids.setdefault(p.manager_id, []).append(p)
        out, stack, seen = [], list(kids.get(self.id, [])), {self.id}
        while stack:
            p = stack.pop()
            if p.id in seen:
                continue
            seen.add(p.id)
            out.append(p)
            stack.extend(kids.get(p.id, []))
        return out


class SupplierManager(models.Manager.from_queryset(SyncableQuerySet)):
    def get_queryset(self):
        from django.conf import settings
        queryset = super().get_queryset()
        if settings.DEMO_LOGIN:
            queryset = queryset.filter(
                models.Q(registry__referenceSource__isnull=True)
                | ~models.Q(registry__referenceSource="vendors_import.csv")
            )
        return queryset


class Supplier(Syncable):
    objects = SupplierManager()
    id = models.CharField(primary_key=True, max_length=16)
    name = models.CharField(max_length=120)
    contact_email = models.CharField(max_length=200, blank=True, default="")
    # When this company joined the vendor register. Everyone imported from the
    # register counts; a company a buyer types in, or one that signs up by
    # itself, stays unregistered until audit approves its first bid or it is
    # prequalified. Until then its bids are held (see Bid.review).
    registered_at = models.BigIntegerField(null=True, blank=True)
    rejected_reason = models.CharField(max_length=300, blank=True, default="")
    category = models.CharField(max_length=60)
    location = models.CharField(max_length=60)
    rating = models.FloatField(default=0)
    prequalified = models.BooleanField(default=False)
    docs = models.JSONField(default=list)   # [{name, expiry(ms)}]
    perf = models.JSONField(default=dict)   # {onTime, quality}

    # --- the vendor master ------------------------------------------------
    # Filled by `manage.py import_vendors` from the register export. `category`
    # above is the normalised bucket the app filters on; `classification` keeps
    # the register's own words, because a mapping nobody can audit is a mapping
    # nobody should trust.
    code = models.CharField(max_length=24, blank=True, default="")   # NAV / RP code
    classification = models.CharField(max_length=140, blank=True, default="")
    # Second layer under `category`, derived from `classification` by
    # taxonomy.subcategory_for. Blank means the rules could not place this
    # vendor below its category - an honest gap, not an "Other" bucket.
    subcategory = models.CharField(max_length=60, blank=True, default="")
    contact_person = models.CharField(max_length=140, blank=True, default="")
    phone = models.CharField(max_length=120, blank=True, default="")
    address = models.CharField(max_length=300, blank=True, default="")
    payment_terms = models.CharField(max_length=80, blank=True, default="")
    # Registration-drive state. `invited_at` is the guard that stops a vendor
    # being emailed twice by two people running the same campaign a week apart;
    # `invite_error` keeps the reason a send failed so a bad address is visible
    # as a bad address rather than as silence.
    invited_at = models.BigIntegerField(null=True, blank=True)
    invite_count = models.IntegerField(default=0)
    invite_error = models.CharField(max_length=200, blank=True, default="")
    # TIN, bank name, masked account, remarks, any code the vendor was
    # previously registered under, and the original cell behind every
    # normalisation. Never the full account number: see vendor_import.py.
    registry = models.JSONField(default=dict, blank=True)

    # The most this vendor may be owed at once: live contract value not yet paid,
    # plus invoices approved and not yet settled. Zero means no limit has been
    # set, which is reported as "no limit on file" rather than as a limit of
    # nothing - the two are opposite findings and a dashboard that confuses them
    # tells Finance every vendor is in breach.
    exposure_limit = models.BigIntegerField(default=0)

    # Who at the vendor receives purchase orders, and who deals with invoices
    # and payments: {name, email, phone} each. The vendor keeps them up to
    # date from their Company tab; `contact_person` above stays the general
    # contact the register came with.
    po_contact = models.JSONField(default=dict, blank=True)
    finance_contact = models.JSONField(default=dict, blank=True)

    # What the company has agreed with this vendor, beyond any one event:
    # {ref, startsAt, endsAt, bonusMalus, escalation, cashBack, notes,
    #  updatedAt, updatedBy}. Payment terms are `payment_terms` above and the
    # credit limit is `exposure_limit`, so the contract tab and Finance read
    # the same numbers. Procurement sets it; the vendor reads it.
    contract = models.JSONField(default=dict, blank=True)

    # --- the verification lifecycle ----------------------------------------
    # `prequalified` has always been the verification decision; these record
    # when it was taken and by whom, which a register that is audited needs and
    # a boolean cannot say. Suspension is the third state the boolean could not
    # express: a vendor who is verified but barred for now - a live dispute, an
    # expired licence, a debarment - and who must come back verified rather
    # than re-register from nothing when the bar lifts.
    verified_at = models.BigIntegerField(null=True, blank=True)
    verified_by = models.CharField(max_length=120, blank=True, default="")
    suspended = models.BooleanField(default=False)
    suspended_reason = models.CharField(max_length=300, blank=True, default="")
    suspended_at = models.BigIntegerField(null=True, blank=True)

    # How this record got onto the register. "self" (they registered), "invite"
    # (a buyer invited them and they completed it), "buyer" (a buyer typed them
    # in), "import" (a register upload). Reporting asks where the register came
    # from and nothing could answer.
    source = models.CharField(max_length=12, blank=True, default="")

    def registration_status(self):
        """invited | pending | registered - how far through onboarding they are."""
        if self.registered_at:
            return "registered"
        if self.invited_at:
            return "invited"
        return "pending"

    def verification_status(self):
        """unverified | verified | rejected | suspended - whether we trust them."""
        if self.suspended:
            return "suspended"
        if self.rejected_reason:
            return "rejected"
        if self.prequalified:
            return "verified"
        return "unverified"

    def __str__(self):
        return self.name


class SpendDimensions(models.Model):
    """The five ways Finance asks "where did the money go".

    Abstract, and inherited by both Tender and Contract, because the question is
    asked of committed spend regardless of whether that commitment started as a
    tender here or arrived from the ledger as a contract nobody tendered. The
    allowed values are organisation configuration (OrgSetting.data["dimensions"]),
    not code: a company reorganises its departments more often than it deploys.

    Blank means *unrecorded*, and unrecorded is reported as its own line rather
    than folded into "Other". A department that cannot see its own spend is a
    department that will not fix its own spend, and burying the gap in a bucket
    labelled "Other" is how the gap survives the review that was supposed to
    close it.
    """
    department = models.CharField(max_length=80, blank=True, default="")
    cost_centre = models.CharField(max_length=40, blank=True, default="")
    project = models.CharField(max_length=120, blank=True, default="")
    region = models.CharField(max_length=60, blank=True, default="")
    funding_source = models.CharField(max_length=80, blank=True, default="")

    DIMENSIONS = (
        ("department", "Department"),
        ("cost_centre", "Cost centre"),
        ("project", "Project"),
        ("region", "Region"),
        ("funding_source", "Funding source"),
    )

    class Meta:
        abstract = True

    def dims(self):
        return {k: (getattr(self, k) or "") for k, _ in self.DIMENSIONS}


class Tender(Syncable, SpendDimensions):
    technical_document_required = models.BooleanField(default=True)
    commercial_document_required = models.BooleanField(default=False)
    # "closed" is the sealed tender: nobody sees anything until the recorded
    # opening. "open" lets each vendor see where their price stands (their
    # position, never anyone else's price) and lower it before the deadline.
    # An open tender cannot be sealed, because ranking needs the prices.
    BID_MODES = (("closed", "Closed (sealed)"), ("open", "Open (vendors see their position)"))
    bid_mode = models.CharField(max_length=8, default="closed", choices=BID_MODES)
    # Whether vendors are told the maximum order value (the ceiling). Off by
    # default: it is the buyer's call per tender.
    budget_visible = models.BooleanField(default=False)
    # What the buyer will pay on, and when. Set on the draft, and a vendor
    # accepts it before they see the rest of the event or bid (see Acceptance).
    # Blank means the event states no payment terms and asks nobody to accept.
    payment_terms = models.CharField(max_length=80, blank=True, default="")
    payment_conditions = models.TextField(blank=True, default="")
    # A sensitive request: vendors sign the non-disclosure agreement before
    # they see anything beyond the title and the closing date. The text is
    # copied onto the event when it is set, so a later change to the company's
    # standard agreement never alters what an earlier vendor signed.
    nda_required = models.BooleanField(default=False)
    nda_text = models.TextField(blank=True, default="")
    # Delivery terms: an Incoterms 2020 rule (vocab "incoterms") and its named
    # place, written "FCA Apapa Port, Incoterms 2020". Blank states none.
    incoterm = models.CharField(max_length=3, blank=True, default="")
    incoterm_place = models.CharField(max_length=120, blank=True, default="")
    # The credit asked of the vendor on this event: the most the buyer may owe
    # the winner at once before paying. Accepted with the payment terms.
    credit_limit = models.BigIntegerField(null=True, blank=True)
    # Document types (vocab "bidDocTypes") a bid must carry, on top of the two
    # envelope requirements above: e.g. a quotation and a product specification.
    required_docs = models.JSONField(default=list, blank=True)
    id = models.CharField(primary_key=True, max_length=16)
    ref = models.CharField(max_length=40, unique=True)
    title = models.CharField(max_length=200)
    ttype = models.CharField(max_length=8)          # RFI / RFQ / RFP
    category = models.CharField(max_length=60)
    budget = models.BigIntegerField()
    status = models.CharField(max_length=16)        # draft/approval/published/evaluation/awarded
    published_at = models.BigIntegerField(null=True, blank=True)
    deadline = models.BigIntegerField()
    opened_at = models.BigIntegerField(null=True, blank=True)
    awarded_at = models.BigIntegerField(null=True, blank=True)
    awarded_to = models.CharField(max_length=16, null=True, blank=True)
    awarded_amount = models.BigIntegerField(null=True, blank=True)
    award_memo = models.TextField(blank=True, default="")
    tech_weight = models.IntegerField(default=70)
    comm_weight = models.IntegerField(default=30)
    scope = models.TextField(blank=True, default="")
    criteria = models.JSONField(default=list)       # [{id, name, weight}]
    lines = models.JSONField(default=list)          # [{id, desc, qty, unit}]
    addenda = models.JSONField(default=list)        # [{id, at, title, note}]
    invited = models.JSONField(default=list)        # [supplier ids]
    award_rec = models.JSONField(null=True, blank=True)  # {bidId, supplierId, amount, by, at, memo}
    # How the award was decided. "single": one vendor takes everything it bid
    # for (the panel's pick, or the lowest total). "item": each line goes to
    # the lowest rate on it, so several vendors can win one tender.
    award_method = models.CharField(max_length=8, blank=True, default="")
    # On an item award, who won what, largest share first:
    # [{supplierId, bidId, amount, lines: [{lineId, qty, rate}]}].
    # `awarded_to` is the first of them; `awarded_amount` the sum.
    award_split = models.JSONField(default=list, blank=True)
    letters = models.JSONField(null=True, blank=True)    # {supplierId: {type, text}}
    coi = models.JSONField(default=dict)                 # {personaId: declaredAt(ms)} - conflict-of-interest sign-offs
    # two-stage envelope opening (technical first; commercial only for compliant bidders)
    two_stage = models.BooleanField(default=False)
    tech_opened_at = models.BigIntegerField(null=True, blank=True)
    tech_threshold = models.IntegerField(default=70)     # min avg technical score (0-100) to reach stage 2

    # --- who owns it -------------------------------------------------------
    # Until now a tender belonged to nobody. Attribution existed only as an
    # actor *name* on the audit chain, which is the right place to record what
    # happened and the wrong place to compute who is carrying what: names are
    # not keys, and an auditor's read of the chain is not a workload report.
    # SET_NULL because a tender outlives the person who ran it.
    owner = models.ForeignKey(Persona, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="owned_tenders")

    # --- what "saving" is measured against ---------------------------------
    # `budget` is a ceiling somebody set before going to market, so budget minus
    # award measures the estimate as much as the negotiation. `baseline` is what
    # this was actually costing before - last year's contract, the incumbent's
    # renewal quote, the price on the shelf. Where it is set, the saving is real
    # and comparable; where it is not, the UI falls back to budget and says so
    # rather than presenting the weaker number as if it were the stronger one.
    baseline = models.BigIntegerField(null=True, blank=True)
    baseline_source = models.CharField(max_length=200, blank=True, default="")

    # --- what the buyer expects to pay -------------------------------------
    # `budget` is the ceiling that must not be crossed and `baseline` is what
    # the organisation was paying before. Neither is what the category manager
    # actually expects this to land at, and that third number is the one an
    # evaluation panel is judged against: a bid under the ceiling but over the
    # projection is a bid that failed to deliver what the business case
    # promised. Optional, and null rather than defaulted to the budget for the
    # same reason `baseline` is - a projection that silently equals the ceiling
    # reads as a real forecast and is not one.
    projected_cost = models.BigIntegerField(null=True, blank=True)

    # --- the lifecycle beyond draft/published/awarded ----------------------
    # A live competition can be suspended (a specification is wrong, a court
    # order lands, the funding is pulled for a quarter) and it can be abandoned.
    # Both are real procurement events with real notification duties, and both
    # were previously only expressible by letting the deadline lapse in silence.
    # Timestamps rather than a status word: `status` says where the event is,
    # these say when it got there, and a resumed event needs to remember that it
    # was ever paused for the audit trail to make sense.
    paused_at = models.BigIntegerField(null=True, blank=True)
    paused_reason = models.CharField(max_length=300, blank=True, default="")
    resumed_at = models.BigIntegerField(null=True, blank=True)
    cancelled_at = models.BigIntegerField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=300, blank=True, default="")

    # Every deadline this event has ever had, oldest first:
    # [{from, to, at, by, reason}]. The audit chain records the act; this
    # records the series, because "how many times has this been extended and
    # who keeps extending it" is a question about the tender, not about one
    # event in a chain of four thousand.
    deadline_changes = models.JSONField(default=list, blank=True)

    def bid_average(self):
        """The average of the priced bids that are in the competition, in the
        latest round anybody priced: what the market asked, on average. None
        until a price has been opened. Used as the savings basis when there is
        no last price on file (see savings_basis)."""
        priced = [b for b in self.bids.select_related("round").all()
                  if b.counts and not b.disqualified and b.amount is not None]
        if not priced:
            return None
        last = max(b.round_number for b in priced)
        amounts = [b.amount for b in priced if b.round_number == last]
        return round(sum(amounts) / len(amounts))

    def savings_basis(self):
        """(amount, basis) - the number to measure the award against and the
        word for where it came from. The last price paid when there is one;
        without it, the average of the bids received; with no bids priced,
        the budget."""
        if self.baseline:
            return self.baseline, "baseline"
        avg = self.bid_average()
        if avg:
            return avg, "bids"
        return self.budget, "budget"

    def active_round(self):
        """The round bids are currently being taken into, or None.

        None is not an error and not an empty event: it is the ordinary
        single-round competition, where the tender's own deadline and invitation
        list *are* the round. Rounds are materialised only when somebody runs a
        second one (see ProcurementRound.materialise), so nothing that worked
        before rounds existed has to know about them."""
        return self.rounds.filter(status="open").order_by("-number").first()

    def latest_round(self):
        return self.rounds.order_by("-number").first()

    def __str__(self):
        return f"{self.ref} {self.title}"


class ProcurementRound(models.Model):
    """One bidding round inside a procurement event.

    Multi-round competition - a best-and-final round after a first pass, a
    shortlist re-bid, an RFI that narrows into an RFQ - is a sequence of
    submission windows against one event, one scope and one evaluation. Not a
    sequence of tenders: making round two a second tender would fork the audit
    trail, the invitation list and the award, and leave nothing able to answer
    "what did this vendor bid last time".

    Round 1 is implicit until it isn't. An event with no rows here is a
    single-round event whose window is the tender's own deadline, which is what
    every event created before this existed is. `materialise` is what turns that
    implicit round into a row, and it runs exactly once, when somebody opens a
    second round.
    """
    id = models.CharField(primary_key=True, max_length=16)
    tender = models.ForeignKey(Tender, on_delete=models.CASCADE, related_name="rounds")
    number = models.IntegerField()
    name = models.CharField(max_length=120, blank=True, default="")
    # draft | upcoming | open | closed | evaluation | completed | cancelled
    status = models.CharField(max_length=16, default="draft")
    opens_at = models.BigIntegerField(null=True, blank=True)
    deadline = models.BigIntegerField(null=True, blank=True)
    opened_at = models.BigIntegerField(null=True, blank=True)   # the recorded opening of this round
    closed_at = models.BigIntegerField(null=True, blank=True)
    instructions = models.TextField(blank=True, default="")
    # Who may bid in *this* round. Empty means everyone invited to the event,
    # which is what a first round always is; a best-and-final round carries the
    # shortlist. Stored as ids rather than a join table for the same reason
    # Tender.invited is: it is read on every render and written once.
    invited = models.JSONField(default=list, blank=True)
    # A negotiation round: each vendor's opened offer from the round before is
    # carried in, they are shown their rank on every line (never a price or a
    # name), and they can lower their prices until it closes - an open tender
    # for the length of the round. Only after the earlier bids were opened, so
    # the seal promised in round 1 holds to its own recorded opening.
    open_bidding = models.BooleanField(default=False)
    cancel_reason = models.CharField(max_length=300, blank=True, default="")
    created_at = models.BigIntegerField(default=0)
    created_by = models.CharField(max_length=120, blank=True, default="")

    class Meta:
        ordering = ["tender_id", "number"]
        constraints = [
            models.UniqueConstraint(fields=["tender", "number"], name="one_round_per_number"),
        ]

    def __str__(self):
        return f"{self.tender_id} R{self.number}"

    @property
    def label(self):
        return self.name or f"Round {self.number}"

    def bidders(self):
        """The invitation list that applies to this round."""
        return list(self.invited or []) or list(self.tender.invited or [])

    @classmethod
    def materialise(cls, tender, actor=""):
        """Give an event that has been running implicitly its Round 1 row, and
        adopt the bids already submitted into it. Idempotent."""
        first = tender.rounds.order_by("number").first()
        if first:
            return first
        now = _now_ms()
        status = {"draft": "draft", "approval": "draft", "published": "open",
                  "evaluation": "evaluation", "awarded": "completed",
                  "cancelled": "cancelled", "paused": "open"}.get(tender.status, "closed")
        if status == "open" and tender.deadline and tender.deadline <= now:
            status = "closed"
        r = cls.objects.create(
            id=_rid("r"), tender=tender, number=1, name="Round 1", status=status,
            opens_at=tender.published_at, deadline=tender.deadline,
            opened_at=tender.opened_at, closed_at=None if status == "open" else tender.deadline,
            invited=list(tender.invited or []), created_at=tender.published_at or now,
            created_by=actor,
        )
        Bid.objects.filter(tender=tender, round__isnull=True).update(round=r)
        return r


class Bid(Syncable):
    id = models.CharField(primary_key=True, max_length=16)
    tender = models.ForeignKey(Tender, on_delete=models.CASCADE, related_name="bids")
    # Null means the event's implicit first round - see ProcurementRound. Every
    # bid taken before rounds existed is one of these, and stays valid.
    round = models.ForeignKey("ProcurementRound", null=True, blank=True,
                              on_delete=models.CASCADE, related_name="bids")
    supplier_id = models.CharField(max_length=16)
    submitted_at = models.BigIntegerField()
    amount = models.BigIntegerField(null=True, blank=True)  # None while cryptographically sealed
    sealed_blob = models.BinaryField(null=True, blank=True)  # Fernet({amount, lines}) until opening
    lines = models.JSONField(default=dict)   # {lineId: unitPrice}
    # {lineId: quantity the vendor can supply}. A line missing here is offered
    # in full. Sealed with the prices while the bid is sealed.
    qtys = models.JSONField(default=dict, blank=True)
    scores = models.JSONField(default=dict)  # {personaId: {criterionId: 0-10}}
    notes = models.JSONField(default=dict)   # {personaId: justification text}
    disqualified = models.BooleanField(default=False)  # failed stage 1 - commercial envelope returned unopened
    # A bid from a vendor who is not on the register yet waits for audit.
    # "" = counts normally, "held" = waiting, "approved" / "rejected" = decided.
    review = models.CharField(max_length=10, blank=True, default="")
    review_by = models.CharField(max_length=120, blank=True, default="")
    review_at = models.BigIntegerField(null=True, blank=True)
    review_note = models.CharField(max_length=300, blank=True, default="")

    @property
    def counts(self):
        """Whether this bid takes part in opening, ranking and award."""
        return self.review not in ("held", "rejected")

    class Meta:
        constraints = [
            # One bid per vendor per round. The null-round case needs its own
            # constraint because SQL treats NULLs as distinct, which would let
            # a single-round event take the same vendor's bid twice.
            models.UniqueConstraint(fields=["tender", "supplier_id", "round"],
                                    name="one_bid_per_supplier_round"),
            models.UniqueConstraint(fields=["tender", "supplier_id"],
                                    condition=models.Q(round__isnull=True),
                                    name="one_bid_per_supplier"),
        ]

    @property
    def round_number(self):
        return self.round.number if self.round_id else 1


class Clarification(models.Model):
    """A vendor's question and the buyer's published answer. Belongs to a
    tender or, before and during an auction, to the auction."""
    id = models.CharField(primary_key=True, max_length=16)
    tender = models.ForeignKey(Tender, null=True, blank=True, on_delete=models.CASCADE,
                               related_name="clarifications")
    auction = models.ForeignKey("Auction", null=True, blank=True, on_delete=models.CASCADE,
                                related_name="questions")
    supplier_id = models.CharField(max_length=16)
    q = models.TextField()
    asked_at = models.BigIntegerField()
    a = models.TextField(null=True, blank=True)
    answered_at = models.BigIntegerField(null=True, blank=True)


class Event(models.Model):
    id = models.CharField(primary_key=True, max_length=16)
    seq = models.IntegerField(default=0)          # position in the hash chain
    prev_hash = models.CharField(max_length=64, blank=True, default="")
    hash = models.CharField(max_length=64, blank=True, default="")
    at = models.BigIntegerField()
    actor = models.CharField(max_length=120)
    role = models.CharField(max_length=20)
    action = models.CharField(max_length=120)
    tender_id = models.CharField(max_length=16, null=True, blank=True)
    detail = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-at"]


class Profile(models.Model):
    """Maps a real Django auth user to a domain identity (buyer persona or supplier).

    A profile with neither persona nor supplier belongs to an administrator: an
    account that manages people and permissions and takes no part in tendering.
    """
    user = models.OneToOneField("auth.User", on_delete=models.CASCADE, related_name="profile")
    persona = models.ForeignKey(Persona, null=True, blank=True, on_delete=models.CASCADE)
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.CASCADE)
    totp_secret = models.CharField(max_length=64, blank=True, default="")
    totp_confirmed = models.BooleanField(default=False)
    must_change_password = models.BooleanField(default=False)
    # Deviations from this person's role defaults - see permissions.py. Empty on
    # every account until an administrator moves someone off their role.
    perm_extra = models.JSONField(default=list, blank=True)     # granted on top of the role
    perm_revoked = models.JSONField(default=list, blank=True)   # taken away from the role

    @property
    def identity(self):
        from .permissions import ADMIN_ROLE, resolve
        if self.persona_id:
            p = self.persona
            base = {"id": p.id, "name": p.name, "role": p.role, "title": p.title,
                    "supplierId": None, "approvalLevel": p.approval_level or None}
        elif self.supplier_id:
            s = self.supplier
            base = {"id": s.id, "name": s.name, "role": "supplier", "title": "Supplier", "supplierId": s.id}
        else:
            base = {"id": f"a{self.user_id}", "name": self.user.get_full_name() or self.user.username,
                    "role": ADMIN_ROLE, "title": "System administrator", "supplierId": None}
        admin = bool(self.user.is_superuser)
        perms = resolve(base["role"], self.perm_extra, self.perm_revoked, superadmin=admin)
        # Standing on a rung of the authority ladder means signatures will be
        # routed to you by name, whatever your role is called. The queue they
        # arrive in has to be reachable, or a workspace can place its finance
        # director on the top rung and give them nowhere to sign. This is the
        # one place a capability is derived from the org chart rather than from
        # the role, and it is derived narrowly: the page, and the recommendation
        # they are being asked to sign (an award nobody can read is not signed,
        # it is guessed at).
        if base.get("approvalLevel"):
            perms = set(perms) | {"page.approvals", "award.see_recommendation"}
        base["perms"] = sorted(perms)
        base["isAdmin"] = admin
        return base


    @property
    def bidder_identity(self):
        if not self.supplier_id:
            return None
        return {"id": self.supplier_id, "name": self.supplier.name, "role": "supplier", "title": "Bidder",
                "supplierId": self.supplier_id, "perms": ["page.portal"], "isAdmin": False}


class AuthToken(models.Model):
    """Opaque bearer token issued at login. Sent as `Authorization: Bearer <key>`."""
    key = models.CharField(primary_key=True, max_length=64)
    user = models.ForeignKey("auth.User", on_delete=models.CASCADE, related_name="tokens")
    created = models.BigIntegerField()
    last_used = models.BigIntegerField(default=0)
    bidder_mode = models.BooleanField(default=False)


class Document(models.Model):
    """Uploaded file, stored in the database so it survives Render deploys.

    kind='tender'  - buyer-published tender document (visible to invited suppliers)
    kind='bid'     - supplier submission document; sealed until the recorded opening
    kind='auction' - a photo of what an auction is buying, shown to its bidders
    kind='auctiondoc' - a document in an auction's pack (specification, drawing)
    envelope       - 'technical' or 'commercial' for bid documents
    """
    id = models.CharField(primary_key=True, max_length=16)
    kind = models.CharField(max_length=12)  # tender | bid | supplier | auction | auctiondoc
    tender = models.ForeignKey(Tender, null=True, blank=True, on_delete=models.CASCADE, related_name="documents")
    auction = models.ForeignKey("Auction", null=True, blank=True, on_delete=models.CASCADE, related_name="images")
    # Which round this belongs to, where it belongs to one. Null is the event
    # itself (the buyer's document pack) or a single-round competition, which is
    # every document uploaded before rounds existed.
    round = models.ForeignKey("ProcurementRound", null=True, blank=True,
                              on_delete=models.SET_NULL, related_name="documents")
    supplier_id = models.CharField(max_length=16, null=True, blank=True)
    envelope = models.CharField(max_length=12, blank=True, default="")
    # What a bid document is (vocab "bidDocTypes": quotation, product
    # specification...). Blank on documents uploaded before types existed.
    doc_type = models.CharField(max_length=40, blank=True, default="")
    encrypted = models.BooleanField(default=False)          # bid docs are ciphertext until opening
    expiry = models.BigIntegerField(null=True, blank=True)  # compliance docs (kind=supplier)
    name = models.CharField(max_length=200)
    content_type = models.CharField(max_length=120, blank=True, default="application/octet-stream")
    size = models.IntegerField()
    data = models.BinaryField()
    uploaded_by = models.CharField(max_length=120)
    uploaded_at = models.BigIntegerField()
    # Its copy in SharePoint (see sharepoint.py): the web link once filed, or
    # the last failure. A bid document is filed only after the recorded
    # opening, so nothing sealed ever leaves.
    sharepoint_url = models.CharField(max_length=1000, blank=True, default="")
    sharepoint_at = models.BigIntegerField(null=True, blank=True)
    sharepoint_error = models.CharField(max_length=300, blank=True, default="")
    sharepoint_tries = models.IntegerField(default=0)


class Notification(models.Model):
    id = models.CharField(primary_key=True, max_length=16)
    user = models.ForeignKey("auth.User", on_delete=models.CASCADE, related_name="notifications")
    at = models.BigIntegerField()
    subject = models.CharField(max_length=200)
    body = models.TextField(blank=True, default="")
    tender_id = models.CharField(max_length=16, null=True, blank=True)
    destination = models.JSONField(default=dict, blank=True)
    read = models.BooleanField(default=False)
    emailed = models.BooleanField(default=False)

    class Meta:
        ordering = ["-at"]


class TaskMark(models.Model):
    """Idempotence keys + throttle for the background sweep."""
    key = models.CharField(primary_key=True, max_length=120)
    at = models.BigIntegerField()


class ChainHead(models.Model):
    """Single-row pointer to the tip of the tamper-evident audit chain."""
    id = models.IntegerField(primary_key=True, default=1)
    seq = models.IntegerField(default=0)
    hash = models.CharField(max_length=64, default="genesis")


class ActionToken(models.Model):
    """Single-use emailed tokens: vendor verification, team invites, password resets."""
    token = models.CharField(primary_key=True, max_length=64)
    kind = models.CharField(max_length=20)  # vendor_verify | vendor_invite | team_invite | reset
    email = models.CharField(max_length=200)
    payload = models.JSONField(default=dict)
    created = models.BigIntegerField()
    used_at = models.BigIntegerField(null=True, blank=True)


# AuctionBid used to live here: one row per price in a reverse auction that was
# itself a Tender. Both are gone. An auction is its own event with its own lots,
# and its prices are LotBid rows at the bottom of this file. Migration 0021
# moved the data; 0022 dropped the table.


class ApprovalStep(models.Model):
    """One signature on one commitment: the chain, made durable.

    The route is computed once, when the request is raised, and then kept. It is
    deliberately not recomputed on every read, because the question an auditor
    asks is "who was required to sign this, at the time it was raised" - and a
    chain derived live from today's org chart answers a different question. A
    reorganisation next quarter must not rewrite who was supposed to have signed
    last quarter, so the level's name and limit are copied in rather than looked
    up, exactly as an award memo copies the amount rather than pointing at a
    price list.

    `persona` is who the reporting line named; null means the rung was reached
    through the ladder's fallback and anybody holding it may sign. `kind` is
    "publish" or "award": the same tender walks the chain twice, once to go to
    market and once to commit the money, and the two are separate records
    because they were separate decisions.
    """
    id = models.CharField(primary_key=True, max_length=16)
    tender = models.ForeignKey(Tender, on_delete=models.CASCADE, related_name="approval_steps")
    kind = models.CharField(max_length=12)              # publish | award
    seq = models.IntegerField()                         # 1-based, signed in order

    level_id = models.CharField(max_length=16)
    level_name = models.CharField(max_length=80)
    level_limit = models.BigIntegerField(default=0)     # 0 = unlimited authority
    role = models.CharField(max_length=40, blank=True, default="")
    holders = models.JSONField(default=list, blank=True)   # persona ids pinned to the level

    persona = models.ForeignKey(Persona, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="approval_steps")
    amount = models.BigIntegerField(default=0)          # what was being signed for
    opened_at = models.BigIntegerField()

    decided_at = models.BigIntegerField(null=True, blank=True)
    decided_by = models.CharField(max_length=120, blank=True, default="")
    decision = models.CharField(max_length=10, blank=True, default="")   # approved | rejected
    note = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["seq"]
        indexes = [models.Index(fields=["tender", "kind", "seq"])]


class OrgSetting(models.Model):
    """Single-row org configuration: the real approval matrix lives here."""
    id = models.IntegerField(primary_key=True, default=1)
    # {approvalThreshold, approvalLevels, dimensions, name, short, profile, logo}
    data = models.JSONField(default=dict)


class SignOff(models.Model):
    """One request for a line manager's yes, outside the publication chain.

    Three things wait on one: an auction going out to its vendors, a tender's
    closing date moving after publication, and an auction's times moving after
    it was scheduled. (A tender going out is the publication chain, with the
    line manager as its first step: see approvals.publish_plan.)

    `approver` is the requester's line manager when the request was made, and
    `also` the people above them, who may sign when the manager cannot. With
    nobody on record above the requester, `approver` is null and anybody
    holding the fallback capability signs. Nobody signs their own request.
    """
    KINDS = (("auction_release", "Auction going out to vendors"),
             ("deadline", "Tender closing date change"),
             ("auction_times", "Auction times change"))
    STATUS = (("pending", "Waiting"), ("approved", "Approved"), ("rejected", "Turned down"),
              ("withdrawn", "Withdrawn"), ("void", "No longer applies"))

    id = models.CharField(primary_key=True, max_length=16)
    kind = models.CharField(max_length=20, choices=KINDS)
    tender = models.ForeignKey(Tender, null=True, blank=True, on_delete=models.CASCADE,
                               related_name="signoffs")
    auction = models.ForeignKey("Auction", null=True, blank=True, on_delete=models.CASCADE,
                                related_name="signoffs")
    requested_by = models.ForeignKey(Persona, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")
    requested_by_name = models.CharField(max_length=120, blank=True, default="")
    requested_at = models.BigIntegerField()
    approver = models.ForeignKey(Persona, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+")
    also = models.JSONField(default=list, blank=True)       # persona ids above the approver
    # What would change, as {field: [from, to]}: {"deadline": [a, b]} or
    # {"startsAt": [a, b], "endsAt": [a, b]}; plus {"resume": true} when a
    # paused tender resumes on the new date.
    change = models.JSONField(default=dict, blank=True)
    reason = models.CharField(max_length=300, blank=True, default="")
    status = models.CharField(max_length=12, default="pending", choices=STATUS)
    decided_at = models.BigIntegerField(null=True, blank=True)
    decided_by = models.CharField(max_length=120, blank=True, default="")
    note = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["-requested_at"]


class Acceptance(models.Model):
    """A vendor's signature on an event's NDA, or acceptance of its payment
    terms. Kept with the exact text accepted and its digest, because "they
    agreed to it" is a claim somebody eventually has to evidence."""
    KINDS = (("nda", "Non-disclosure agreement"), ("payment", "Payment terms"))

    id = models.CharField(primary_key=True, max_length=16)
    kind = models.CharField(max_length=8, choices=KINDS)
    tender = models.ForeignKey(Tender, null=True, blank=True, on_delete=models.CASCADE,
                               related_name="acceptances")
    auction = models.ForeignKey("Auction", null=True, blank=True, on_delete=models.CASCADE,
                                related_name="acceptances")
    supplier_id = models.CharField(max_length=16, db_index=True)
    signed_name = models.CharField(max_length=120)
    signed_title = models.CharField(max_length=120, blank=True, default="")
    username = models.CharField(max_length=150, blank=True, default="")
    text = models.TextField()
    digest = models.CharField(max_length=64)
    at = models.BigIntegerField()
    ip = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        ordering = ["at"]


class Participation(models.Model):
    """An invited vendor's answer to "will you bid on this?".

    Asked on the invitation, before the work of pricing. A "no" carries its
    reason, so the buyer learns early who is out and why, and the reminders
    stop. A vendor can change its answer until bids close, and submitting a
    bid records a yes."""
    ANSWERS = (("yes", "Will bid"), ("no", "Will not bid"))

    id = models.CharField(primary_key=True, max_length=16)
    tender = models.ForeignKey(Tender, null=True, blank=True, on_delete=models.CASCADE,
                               related_name="participation")
    auction = models.ForeignKey("Auction", null=True, blank=True, on_delete=models.CASCADE,
                                related_name="participation")
    supplier_id = models.CharField(max_length=16, db_index=True)
    answer = models.CharField(max_length=3, choices=ANSWERS)
    reason = models.CharField(max_length=80, blank=True, default="")
    note = models.CharField(max_length=300, blank=True, default="")
    by_name = models.CharField(max_length=120, blank=True, default="")
    at = models.BigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tender", "supplier_id"], condition=models.Q(tender__isnull=False),
                                    name="one_answer_per_tender_vendor"),
            models.UniqueConstraint(fields=["auction", "supplier_id"], condition=models.Q(auction__isnull=False),
                                    name="one_answer_per_auction_vendor"),
        ]


class FailedLogin(models.Model):
    """Brute-force lockout: too many failures in a window locks the username."""
    username = models.CharField(max_length=200, db_index=True)
    at = models.BigIntegerField()


class AccessRole(models.Model):
    """A role a company added - "CEO", "Legal", "Board" - from setup, the Team
    page or the administration console.

    The four starter roles (procurement / evaluator / approver / auditor) keep
    fixed keys in code, but the company's names and capabilities for them live
    in OrgSetting "roles" (see roles.py). These are configuration: a name, a
    job title, and a set of capability keys from permissions.py. A person on an
    added role can still be moved off it individually, exactly like anyone else.
    """
    key = models.CharField(primary_key=True, max_length=20)   # slug; lands in Persona.role
    label = models.CharField(max_length=80)
    title = models.CharField(max_length=80, blank=True, default="")  # default job title
    note = models.CharField(max_length=200, blank=True, default="")
    perms = models.JSONField(default=list)
    created = models.BigIntegerField(default=0)
    created_by = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        ordering = ["label"]

    def __str__(self):
        return self.label


# =====================================================================
#  The post-award ledger - a mirror, not a book of record
# =====================================================================
#
# DOCKET runs the competition and stops at award. Contracts, purchase orders,
# receipts, invoices and payments are kept in the finance system (Dynamics NAV
# today, Business Central expected), and that system remains the book of record.
# What lives below is a *mirror*: enough of the ledger, keyed to its own
# identifiers, for Finance to see procurement and its consequences on one page.
#
# Three rules hold every row here honest, and they are enforced by shape rather
# than by discipline:
#
#   1. **Provenance travels with the row.** `source` + `external_id` say which
#      system said this and what it called it. Re-importing updates the same row
#      instead of creating a second truth, and the day the ledger moves to
#      Business Central the old rows stay attributable to NAV.
#
#   2. **Staleness is a fact, not an absence.** `synced_at` on every row and
#      SourceSync per feed. A finance dashboard drawing a stale ledger without
#      saying how stale is worse than one that draws nothing, because the first
#      gets believed.
#
#   3. **One currency in a total.** Every amount is stored twice: `amount` in the
#      base currency for arithmetic, and `amount_src`/`currency`/`fx_rate` for
#      what was actually agreed. Summing mixed currencies is the single easiest
#      way to publish a number that is wrong by an order of magnitude, and the
#      only reliable defence is to make the converted figure the one that adds up.

class Mirrored(models.Model):
    """Provenance and staleness for anything mirrored from the finance system."""
    id = models.CharField(primary_key=True, max_length=24)
    source = models.CharField(max_length=12, default="nav")   # nav | bc | seed | manual
    external_id = models.CharField(max_length=80, blank=True, default="")
    synced_at = models.BigIntegerField(default=0)

    class Meta:
        abstract = True


class Money(models.Model):
    """An amount, in the base currency and in the one it was agreed in.

    `amount` is always base (NGN) and is the only field anything sums.
    `amount_src` is what the contract or invoice actually says. When the two
    currencies match, `fx_rate` is 1 and the pair is redundant - which is the
    common case and costs nothing. When they differ, the pair is the entire
    basis of the exchange-rate exposure figure: what we owe in a currency we do
    not earn, struck at a rate that has since moved.
    """
    amount = models.BigIntegerField(default=0)              # base currency (NGN)
    currency = models.CharField(max_length=3, default="NGN")
    amount_src = models.BigIntegerField(default=0)          # as agreed
    fx_rate = models.FloatField(default=1.0)                # base per unit, at commitment

    class Meta:
        abstract = True


class FxRate(models.Model):
    """Base-currency price of one unit of a foreign currency, over time.

    Kept as history rather than a single current figure so exposure can be shown
    as a movement - "this contract was struck at 1,480 and today's rate is
    1,655" - which is the only form of the number anyone can act on.
    """
    currency = models.CharField(max_length=3)
    at = models.BigIntegerField()
    rate = models.FloatField()
    source = models.CharField(max_length=12, default="nav")

    class Meta:
        ordering = ["-at"]
        constraints = [models.UniqueConstraint(fields=["currency", "at"], name="one_rate_per_day")]

    @staticmethod
    def latest():
        """{currency: rate} at the most recent observation of each."""
        out = {}
        for r in FxRate.objects.order_by("currency", "-at"):
            out.setdefault(r.currency, r.rate)
        out["NGN"] = 1.0
        return out


class SourceSync(models.Model):
    """Per-feed import state: what ran, when, and what it did or failed to do.

    One row per (source, entity). The failure fields are as important as the
    success ones - a feed that silently stopped three weeks ago looks exactly
    like a quiet month unless the last attempt is recorded next to the last
    success.
    """
    source = models.CharField(max_length=12)
    entity = models.CharField(max_length=24)     # contract | po | grn | invoice | payment | fx
    last_attempt = models.BigIntegerField(default=0)
    last_success = models.BigIntegerField(default=0)
    rows_seen = models.IntegerField(default=0)
    rows_written = models.IntegerField(default=0)
    error = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "entity"], name="one_sync_per_feed")]


class Item(Syncable, Mirrored):
    """A line on the material master - what the organisation actually buys.

    Until this existed a tender line was free text: somebody typed "Combi oven
    line (2 per store)" and the next buyer typed something else for the same
    oven. That is fine for running one competition and useless for the question
    Finance keeps asking - *are we paying more for this than we were last year* -
    because there is no "this" to compare across tenders.

    Mirrored from the finance system rather than maintained here: the item
    master is somebody else's book of record and a second editable copy of it
    would be two masters and no truth. `blocked` is carried so a discontinued
    item can be kept for the history it appears in without being offered on a
    new tender.
    """
    code = models.CharField(max_length=40, db_index=True)
    description = models.CharField(max_length=200)
    description2 = models.CharField(max_length=200, blank=True, default="")
    uom = models.CharField(max_length=24, blank=True, default="")     # each, carton, kg
    category = models.CharField(max_length=80, blank=True, default="")
    # The ledger's own cost figure. A reference point, never a baseline on its
    # own: what an item cost to buy last is not what the market will quote today,
    # and the savings basis rules (see pricehistory.py) are deliberately stricter.
    unit_cost = models.BigIntegerField(default=0)
    currency = models.CharField(max_length=3, default="NGN")
    blocked = models.BooleanField(default=False)
    kind = models.CharField(max_length=24, blank=True, default="")    # Inventory | Service

    class Meta:
        ordering = ["code"]
        constraints = [models.UniqueConstraint(fields=["source", "external_id"],
                                               name="one_item_per_external_id")]

    def __str__(self):
        return f"{self.code} {self.description}"

    @property
    def label(self):
        return " - ".join(x for x in (self.description, self.description2) if x)


class Contract(Syncable, Mirrored, Money, SpendDimensions):
    """An award turned into a commitment.

    `tender` is nullable and often null: the ledger holds contracts that were
    renewed, novated or placed before this system existed, and dropping them
    would understate committed spend on the very page Finance uses to size it.
    A contract with no tender behind it is *itself* a finding - see the
    single-source figure on the compliance dashboard - so it is kept, counted,
    and marked, never quietly excluded.

    `original_value` and `amount` (the current value) are stored separately so
    cost escalation is a subtraction rather than an assertion. Change orders are
    kept as the list of what actually happened, because "value grew by ₦40m" and
    "value grew by ₦40m across nine variations nobody batched" are different
    findings and only the second one names the problem.
    """
    tender = models.ForeignKey(Tender, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="contracts")
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="contracts")
    ref = models.CharField(max_length=60)
    title = models.CharField(max_length=200, blank=True, default="")
    original_value = models.BigIntegerField(default=0)     # base currency, at signature
    signed_at = models.BigIntegerField(null=True, blank=True)
    starts_at = models.BigIntegerField(null=True, blank=True)
    ends_at = models.BigIntegerField(null=True, blank=True)
    status = models.CharField(max_length=16, default="active")   # active|expired|closed|terminated
    # [{at, amount, reason, ref, approved_by}] - amount is base currency, signed
    change_orders = models.JSONField(default=list, blank=True)
    renewal_notice_days = models.IntegerField(default=90)

    class Meta:
        ordering = ["-signed_at"]
        constraints = [models.UniqueConstraint(fields=["source", "external_id"],
                                               name="one_contract_per_external_id")]

    def __str__(self):
        return f"{self.ref} {self.title}"

    @property
    def escalation(self):
        """Base-currency growth since signature, and what fraction that is."""
        base = self.original_value or 0
        delta = (self.amount or 0) - base
        return delta, ((delta / base * 100) if base else None)


class PurchaseOrder(Syncable, Mirrored, Money):
    """A call-off against a contract, or a standalone order.

    Nullable `contract` on purpose: a PO raised against no contract is the thing
    the "contracts without purchase orders" and "PO not matched" checks exist to
    surface, and a schema that forbade it would simply hide it.
    """
    contract = models.ForeignKey(Contract, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="orders")
    tender = models.ForeignKey(Tender, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="orders")
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="orders")
    ref = models.CharField(max_length=60)
    description = models.CharField(max_length=200, blank=True, default="")
    raised_at = models.BigIntegerField(null=True, blank=True)
    raised_by = models.CharField(max_length=120, blank=True, default="")
    status = models.CharField(max_length=16, default="open")   # open|received|closed|cancelled
    approved_at = models.BigIntegerField(null=True, blank=True)
    approved_by = models.CharField(max_length=120, blank=True, default="")

    class Meta:
        ordering = ["-raised_at"]
        constraints = [models.UniqueConstraint(fields=["source", "external_id"],
                                               name="one_po_per_external_id")]


class GoodsReceipt(Syncable, Mirrored, Money):
    """Evidence that what was ordered actually arrived. The middle leg of the
    three-way match, and the one most often missing."""
    order = models.ForeignKey(PurchaseOrder, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="receipts")
    ref = models.CharField(max_length=60)
    received_at = models.BigIntegerField(null=True, blank=True)
    received_by = models.CharField(max_length=120, blank=True, default="")
    note = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        ordering = ["-received_at"]
        constraints = [models.UniqueConstraint(fields=["source", "external_id"],
                                               name="one_grn_per_external_id")]


class Invoice(Syncable, Mirrored, Money):
    """A supplier's claim, and its progress through approval to settlement.

    `supplier_ref` is the vendor's own invoice number and is the key duplicate
    detection works on. It is stored exactly as the vendor wrote it, with the
    normalised form derived at comparison time: "INV-0042" and "inv 42" are the
    same claim submitted twice, and normalising on the way in would destroy the
    evidence that they arrived differently.
    """
    contract = models.ForeignKey(Contract, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="invoices")
    order = models.ForeignKey(PurchaseOrder, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="invoices")
    receipt = models.ForeignKey(GoodsReceipt, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="invoices")
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="invoices")
    supplier_ref = models.CharField(max_length=80, blank=True, default="")
    invoiced_at = models.BigIntegerField(null=True, blank=True)
    received_at = models.BigIntegerField(null=True, blank=True)
    due_at = models.BigIntegerField(null=True, blank=True)
    approved_at = models.BigIntegerField(null=True, blank=True)
    approved_by = models.CharField(max_length=120, blank=True, default="")
    status = models.CharField(max_length=16, default="received")  # received|approved|rejected|paid|part_paid
    hold_reason = models.CharField(max_length=200, blank=True, default="")
    # Terms offered for settling early, e.g. 2% if paid within 10 days. Earned
    # only if a payment actually lands inside the window - see finance.py.
    discount_pct = models.FloatField(default=0)
    discount_days = models.IntegerField(default=0)

    class Meta:
        ordering = ["-received_at"]
        constraints = [models.UniqueConstraint(fields=["source", "external_id"],
                                               name="one_invoice_per_external_id")]

    @property
    def paid(self):
        return sum(p.amount for p in self.payments.all())


class Payment(Syncable, Mirrored, Money):
    """Money that actually left. Part payments are rows, not a status: an
    invoice settled in three tranches has three dates, and an average payment
    time computed from only the last one flatters the figure."""
    invoice = models.ForeignKey(Invoice, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="payments")
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="payments")
    ref = models.CharField(max_length=60)
    paid_at = models.BigIntegerField(null=True, blank=True)
    method = models.CharField(max_length=24, blank=True, default="")
    discount_taken = models.BigIntegerField(default=0)

    class Meta:
        ordering = ["-paid_at"]
        constraints = [models.UniqueConstraint(fields=["source", "external_id"],
                                               name="one_payment_per_external_id")]


class DemoFixture(models.Model):
    """A manifest of exactly what the demo seed created, so it can be removed again.

    The alternative - deleting "everything that looks like demo data" - is the
    kind of heuristic that works until the day somebody has a real vendor called
    Coldline Logistics. A workspace that has imported a 1,400-row vendor register
    and a year of NAV contracts cannot be cleaned up by pattern-matching, and
    getting it wrong deletes the real data rather than the fixture.

    So the seed writes down what it made. Recording it is exact rather than
    clever: `wipe()` empties these tables first, so whatever sits in them when
    the seed finishes *is* the fixture, by construction.

    A workspace seeded before this existed has no manifest, and the console says
    so rather than guessing - see `clear_demo`.
    """
    id = models.IntegerField(primary_key=True, default=1)
    at = models.BigIntegerField(default=0)
    # {"core.Tender": ["t1", ...], "auth.User": ["amara", ...]}
    manifest = models.JSONField(default=dict, blank=True)

    def total(self):
        return sum(len(v) for v in (self.manifest or {}).values())


class AdminAudit(models.Model):
    """Administration console log: every act of the console, in its own ledger.

    Separate from Event because these are acts *on* the workspace rather than
    acts *within* it, and because the console is the only place they are read.
    Changes to who can do what are additionally mirrored into the main audit
    chain - a permission that moved during a live tender is exactly the kind of
    thing an auditor is there to find.
    """
    id = models.CharField(primary_key=True, max_length=16)
    at = models.BigIntegerField()
    actor = models.CharField(max_length=200)          # administrator's username
    action = models.CharField(max_length=140)
    target = models.CharField(max_length=200, blank=True, default="")
    detail = models.TextField(blank=True, default="")
    ip = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        ordering = ["-at"]


class ApiKey(models.Model):
    """A service credential for the outbound data feed.

    Deliberately not an AuthToken. A person's bearer token carries a domain
    identity - a persona, a role, a set of capabilities that an administrator
    can move - and it exists so somebody can *act*. This exists so a scheduler
    can read, at three in the morning, with nobody signed in. Reusing the login
    token for it would have meant a warehouse integration breaking the day an
    employee left, and an employee's departure silently granting or revoking a
    pipeline's access. They are different things and they get different tables.

    Only the hash is stored. The key itself is shown once, when it is minted,
    and cannot be recovered afterwards - which is the property that makes a
    leaked database dump not also a leaked integration.
    """
    id = models.CharField(primary_key=True, max_length=16, default=_rid)
    name = models.CharField(max_length=120)
    # The leading, non-secret part, kept so a person can tell two keys apart in
    # a list and revoke the right one without being shown either in full.
    prefix = models.CharField(max_length=24, db_index=True)
    key_hash = models.CharField(max_length=64, unique=True)   # sha256 of the whole key
    scopes = models.JSONField(default=list)                   # see datafeed.SCOPES
    created = models.BigIntegerField(default=0)
    created_by = models.CharField(max_length=200, blank=True, default="")
    last_used = models.BigIntegerField(default=0)
    calls = models.BigIntegerField(default=0)
    revoked_at = models.BigIntegerField(null=True, blank=True)

    # Fixed-window rate limit. Two integers rather than a dependency: the feed
    # is pulled by a scheduler on a timer, not by a browser, so the thing being
    # defended against is a misconfigured cron in a retry loop rather than an
    # adversary - and a window that resets on the minute handles that exactly.
    window_at = models.BigIntegerField(default=0)
    window_calls = models.IntegerField(default=0)

    class Meta:
        ordering = ["-created"]

    @property
    def active(self):
        return self.revoked_at is None

    def __str__(self):
        return f"{self.name} ({self.prefix}...)"


# =====================================================================
#  Reverse auctions - a different event, not a kind of tender
# =====================================================================
#
# These used to be Tender rows wearing ttype="AUC", and the seam showed: nine
# branches of `if t.ttype == "AUC"` through the tender code, a rounds endpoint
# that had to refuse them, a bid room that had to redirect them, and a sweep
# that had to count their movements differently. The type flag was doing the
# work that a separate model should do.
#
# They are separate now because they are genuinely a different event, and the
# difference is not cosmetic:
#
#   A TENDER IS SEALED; AN AUCTION IS NOT. The whole architecture of a tender
#   is that nobody sees a price until a recorded opening. An auction's entire
#   mechanism is that bidders *do* see where they stand and respond to it. One
#   is a closed envelope, the other is a live market. Sharing a table meant one
#   model carrying two opposite promises about the same column.
#
#   A TENDER IS SCORED; AN AUCTION IS RANKED. Technical criteria, weights,
#   blind panel scoring and conflict-of-interest declarations exist for a
#   tender. An auction has already decided that price is the only open
#   variable - qualification happens before the room opens, not after.
#
#   A TENDER HAS ROUNDS; AN AUCTION HAS A CLOCK. Extensions, lots, anti-sniping
#   and proxy bidding have no meaning on a tender, and half of them could not
#   be expressed on one without adding a column nothing else would ever read.
#
# What they still share is what should be shared: the vendor register, the org
# chart, the spend dimensions Finance rolls up, and the hash chain - because an
# auction award is exactly as much of an audit event as a tender award.

class Auction(Syncable, SpendDimensions):
    """A live reverse auction: one clock, one or more lots, price the only variable."""

    # What a bidder is allowed to see of everyone else. Rank is the default and
    # very deliberately so: showing live prices to competitors teaches every
    # vendor in the room what the others' cost base is, and they remember it at
    # the next event. Rank produces the same downward pressure and leaks
    # nothing that outlives the auction. "blind" is for the rare case where
    # even rank is too much - bidders see only their own price and the clock.
    VISIBILITY = (("rank", "Rank only"), ("price", "Best price visible"),
                  ("blind", "Nothing but your own bids"))

    STATUS = (("draft", "Draft"), ("approval", "Waiting for approval"),
              ("scheduled", "Scheduled"), ("live", "Live"),
              ("paused", "Paused"), ("closed", "Closed"), ("awarded", "Awarded"),
              ("cancelled", "Cancelled"))

    id = models.CharField(primary_key=True, max_length=16)
    ref = models.CharField(max_length=40, unique=True)
    title = models.CharField(max_length=200)
    scope = models.TextField(blank=True, default="")
    terms = models.TextField(blank=True, default="")
    status = models.CharField(max_length=12, default="draft")
    visibility = models.CharField(max_length=8, default="rank")
    currency = models.CharField(max_length=3, default="NGN")
    direction = models.CharField(max_length=8, default="reverse", choices=(("reverse", "Buying: lowest wins"), ("sale", "Selling: highest wins")))

    # --- the clock ---------------------------------------------------------
    # `scheduled_ends_at` is what was published and never moves. `ends_at` is
    # what the clock actually says now, after any anti-snipe extension. Keeping
    # both is what lets the award file show that the event closed nine minutes
    # late *and why*, rather than appearing to have been published with the
    # later time all along.
    starts_at = models.BigIntegerField(null=True, blank=True)
    scheduled_ends_at = models.BigIntegerField(null=True, blank=True)
    ends_at = models.BigIntegerField(null=True, blank=True)
    closed_at = models.BigIntegerField(null=True, blank=True)

    # --- anti-sniping ------------------------------------------------------
    # Without this the event is decided by network latency. A bid placed with
    # four seconds left cannot be answered by anybody, however much room they
    # had left in their price, so the winner is whoever's connection was
    # quickest rather than whoever was cheapest - and the buyer never finds out
    # what the second bidder would have done. Any bid inside the window pushes
    # the close out, so the auction ends when bidding stops rather than when
    # the clock happens to run out. The cap stops two bidders extending an
    # event indefinitely.
    snipe_window_ms = models.BigIntegerField(default=120_000)   # 2 minutes
    extend_by_ms = models.BigIntegerField(default=120_000)      # 2 minutes
    max_extensions = models.IntegerField(default=20)
    extensions = models.JSONField(default=list, blank=True)     # [{at, to, bidId, supplierId}]

    # Whether bidders are told the ceiling. Sometimes publishing it anchors the
    # bidding usefully; sometimes it tells a vendor exactly how little they
    # need to move. It is a per-event judgement, so it is a per-event setting.
    ceiling_visible = models.BooleanField(default=True)
    # Bidders must accept the rules before the room will take a price from
    # them. Recorded per participant, because "they agreed to the terms" is a
    # claim somebody eventually has to evidence.
    require_acceptance = models.BooleanField(default=True)

    # When the invitations went out with the schedule. Reminders before the
    # room opens are only sent for moments that came after this.
    scheduled_at = models.BigIntegerField(null=True, blank=True)
    # The pre-bid stage: while the auction is scheduled, invited vendors can
    # read everything, ask questions and, where this is on, put in an opening
    # price that stands as their first bid when the room opens. Pre-bids are
    # sealed from the other vendors until then.
    allow_prebid = models.BooleanField(default=False)
    # Same meaning as on a tender: accepted, or signed, before access.
    payment_terms = models.CharField(max_length=80, blank=True, default="")
    payment_conditions = models.TextField(blank=True, default="")
    nda_required = models.BooleanField(default=False)
    nda_text = models.TextField(blank=True, default="")
    incoterm = models.CharField(max_length=3, blank=True, default="")
    incoterm_place = models.CharField(max_length=120, blank=True, default="")
    credit_limit = models.BigIntegerField(null=True, blank=True)

    owner = models.ForeignKey(Persona, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="owned_auctions")
    created_at = models.BigIntegerField(default=0)
    created_by = models.CharField(max_length=120, blank=True, default="")

    paused_at = models.BigIntegerField(null=True, blank=True)
    paused_reason = models.CharField(max_length=300, blank=True, default="")
    resumed_at = models.BigIntegerField(null=True, blank=True)
    cancelled_at = models.BigIntegerField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=300, blank=True, default="")

    awarded_at = models.BigIntegerField(null=True, blank=True)
    awarded_by = models.CharField(max_length=120, blank=True, default="")
    award_memo = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.ref} {self.title}"

    def is_live(self, now=None):
        """Live is a fact about the clock, not a word in a column.

        A row can say "live" and be over; what decides whether the room takes a
        price is the server's own time against the current close. Everything
        that gates bidding asks this rather than reading `status`.
        """
        now = now if now is not None else _now_ms()
        return (self.status == "live"
                and (self.starts_at or 0) <= now
                and (self.ends_at or 0) > now)


class AuctionLot(Syncable):
    """One line being competed. A single-lot auction is the ordinary case and
    is still a lot, so nothing downstream needs two shapes to read."""

    id = models.CharField(primary_key=True, max_length=16)
    auction = models.ForeignKey(Auction, on_delete=models.CASCADE, related_name="lots")
    number = models.IntegerField(default=1)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    qty = models.BigIntegerField(default=1)
    uom = models.CharField(max_length=24, blank=True, default="")

    # The opening price, and the most anybody may bid. A reverse auction with
    # no ceiling is an invitation to bid anything at all and then negotiate,
    # which is not an auction.
    ceiling = models.BigIntegerField(default=0)

    # Undisclosed. If the best price at close is still above it, the auction
    # closes without an automatic winner and the buyer decides in the open
    # rather than being bound by a number nobody met. Never shown to a bidder,
    # and withheld from the data feed until the auction is over.
    reserve = models.BigIntegerField(null=True, blank=True)

    # How far a bid must beat the standing best. A percentage suits lots whose
    # value spans orders of magnitude; an absolute figure suits everything
    # else. Zero means any improvement counts, which is legitimate and is why
    # it is allowed.
    min_decrement = models.BigIntegerField(default=0)
    decrement_is_pct = models.BooleanField(default=False)

    status = models.CharField(max_length=12, default="open")   # open|closed|awarded|cancelled
    awarded_to = models.CharField(max_length=16, blank=True, default="")
    awarded_amount = models.BigIntegerField(null=True, blank=True)
    awarded_at = models.BigIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["auction", "number"]
        constraints = [models.UniqueConstraint(fields=["auction", "number"],
                                               name="one_lot_number_per_auction")]

    def __str__(self):
        return f"{self.auction_id} lot {self.number}: {self.title}"

    def step_to_beat(self, from_amount):
        """The highest a bid may be and still count as beating `from_amount`."""
        step = max(1, (from_amount * self.min_decrement + 99) // 100) if self.decrement_is_pct else max(1, self.min_decrement)
        if self.auction.direction == "sale":
            return from_amount + step
        # Keep reverse-auction percentage rounding compatible with existing rules.
        if self.decrement_is_pct:
            step = max(1, (from_amount * self.min_decrement) // 100)
        return from_amount - step


class AuctionParticipant(Syncable):
    """A vendor's standing in one auction, and the evidence they were asked.

    Separate from an invitation list held as a JSON array - which is how
    tenders do it - because a participant accumulates facts: when they were
    invited, how many times, whether the invitation bounced, when they accepted
    the rules, when they first appeared in the room, whether they were
    disqualified and why. A list of ids cannot hold any of that, and every one
    of those facts is something somebody asks about afterwards.
    """
    id = models.CharField(primary_key=True, max_length=16)
    auction = models.ForeignKey(Auction, on_delete=models.CASCADE, related_name="participants")
    supplier_id = models.CharField(max_length=16)

    invited_at = models.BigIntegerField(null=True, blank=True)
    invite_count = models.IntegerField(default=0)
    invite_error = models.CharField(max_length=200, blank=True, default="")
    accepted_at = models.BigIntegerField(null=True, blank=True)   # accepted the rules
    joined_at = models.BigIntegerField(null=True, blank=True)     # first seen in the room
    withdrawn_at = models.BigIntegerField(null=True, blank=True)
    disqualified = models.BooleanField(default=False)
    disqualified_reason = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["auction", "supplier_id"]
        constraints = [models.UniqueConstraint(fields=["auction", "supplier_id"],
                                               name="one_participant_per_auction")]

    @property
    def may_bid(self):
        return not self.disqualified and self.withdrawn_at is None


class LotBid(Syncable):
    """One price, submitted once. Append-only.

    Never updated and never deleted: the movement history *is* the auction, and
    a leaderboard that cannot be reconstructed from its own bid log is a
    leaderboard nobody can check. A bidder who wants to correct a price bids
    again; a buyer who has to void one sets `retracted_at`, which leaves the
    row and the reason in place.
    """
    KINDS = (("manual", "Entered by the bidder"),
             ("proxy", "Placed automatically from a standing instruction"),
             ("prebid", "Opening price put in before the room opened"))

    id = models.CharField(primary_key=True, max_length=16)
    lot = models.ForeignKey(AuctionLot, on_delete=models.CASCADE, related_name="bids")
    # Denormalised so the common queries - this auction's movements, this
    # vendor's history - do not have to join through lots on every poll.
    auction = models.ForeignKey(Auction, on_delete=models.CASCADE, related_name="bids")
    supplier_id = models.CharField(max_length=16, db_index=True)
    amount = models.BigIntegerField()
    at = models.BigIntegerField()
    kind = models.CharField(max_length=8, default="manual")

    # What the clock said when this landed, kept because "was this bid inside
    # the extension window" is the question every disputed auction turns on,
    # and recomputing it later against a close time that has since moved gives
    # the wrong answer.
    closes_at_bid_time = models.BigIntegerField(default=0)
    extended = models.BooleanField(default=False)

    retracted_at = models.BigIntegerField(null=True, blank=True)
    retracted_reason = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["at", "id"]
        indexes = [models.Index(fields=["lot", "amount"])]

    @property
    def live(self):
        return self.retracted_at is None


class ProxyBid(Syncable):
    """A bidder's standing instruction: keep me leading, down to this floor.

    The honest reason this exists is that a live auction otherwise rewards
    whoever happens to be at their desk with a good connection. A vendor who
    has decided their floor should be able to say so once and have the room
    enforce it - that is the same price they would have bid manually, placed
    without requiring them to sit and watch for an hour.

    The floor is never shown to anybody, including the buyer, while the auction
    is live: it is the vendor's walk-away price, and a buyer who could see it
    would know exactly how much further the room could be pushed.
    """
    id = models.CharField(primary_key=True, max_length=16)
    lot = models.ForeignKey(AuctionLot, on_delete=models.CASCADE, related_name="proxies")
    supplier_id = models.CharField(max_length=16)
    floor = models.BigIntegerField()          # will not bid below this
    created_at = models.BigIntegerField(default=0)
    cancelled_at = models.BigIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["lot", "supplier_id"]
        constraints = [models.UniqueConstraint(fields=["lot", "supplier_id"],
                                               condition=models.Q(cancelled_at__isnull=True),
                                               name="one_live_proxy_per_lot")]

    @property
    def active(self):
        return self.cancelled_at is None
