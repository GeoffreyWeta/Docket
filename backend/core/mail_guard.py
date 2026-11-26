"""Who a workspace is allowed to email.

The demo is open to anybody: one click, no password (DEMO_LOGIN=1). Hand it a
real mail relay as it stands and anybody can type any address into a vendor
form and have the company's own sending account deliver to it. That account is
shared with the live workspace, so the complaints would stop the live
workspace's mail as well.

So a workspace with MAIL_ALLOW set sends for real only to the addresses and
domains on that list, and writes every other message to the log, which is
what a workspace with no relay has always done. Nothing changes for the
caller: a held message counts as handled, exactly as the log-only backend
counted it.

    MAIL_ALLOW=@eatngo-africa.com,someone@gmail.com
    MAIL_SUBJECT_TAG=[DEMO]

An entry starting with @ is a whole domain (that domain only, not its
subdomains); anything else is one address. Case does not matter. The tag goes
in front of every subject, so a tester's inbox never mistakes the demo's
invented company for the real one.

settings.py swaps this in for the real backend and keeps the real one in
MAIL_DELIVERY_BACKEND.
"""
import copy
import logging
from email.utils import parseaddr

from django.conf import settings
from django.core.mail import get_connection
from django.core.mail.backends.base import BaseEmailBackend

log = logging.getLogger("docket.mail")

GUARD = "core.mail_guard.AllowListBackend"
LOG_ONLY = "django.core.mail.backends.console.EmailBackend"


def delivery_backend():
    """The backend that actually reaches the outside, guard or no guard."""
    if settings.EMAIL_BACKEND == GUARD:
        return settings.MAIL_DELIVERY_BACKEND
    return settings.EMAIL_BACKEND


def allowed(address, rules=None):
    """Whether real mail may go to `address`. An empty list allows everybody:
    the guard is then only there for the subject tag."""
    rules = settings.MAIL_ALLOW if rules is None else rules
    if not rules:
        return True
    addr = parseaddr(address or "")[1].strip().lower()
    if "@" not in addr:
        return False
    return addr in rules or "@" + addr.rsplit("@", 1)[1] in rules


class AllowListBackend(BaseEmailBackend):
    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently)
        self.real = get_connection(settings.MAIL_DELIVERY_BACKEND,
                                   fail_silently=fail_silently, **kwargs)
        self.held = get_connection(LOG_ONLY, fail_silently=fail_silently)

    def open(self):
        return self.real.open()

    def close(self):
        self.real.close()

    def _part(self, message, sending):
        """A copy of the message addressed only to the recipients on one side
        of the list, or None when that side has nobody."""
        part = copy.copy(message)
        part.connection = None   # this backend; the copy is handed to another
        part.to = [a for a in message.to if allowed(a) == sending]
        part.cc = [a for a in message.cc if allowed(a) == sending]
        part.bcc = [a for a in message.bcc if allowed(a) == sending]
        tag = settings.MAIL_SUBJECT_TAG
        if tag and not str(message.subject).startswith(tag):
            part.subject = f"{tag} {message.subject}"
        return part if part.recipients() else None

    def send_messages(self, email_messages):
        handled = 0
        for message in email_messages or []:
            going = self._part(message, True)
            kept = self._part(message, False)
            if going:
                handled += self.real.send_messages([going]) or 0
            if kept:
                self.held.send_messages([kept])
                log.info("Mail to %s kept in the log: not on MAIL_ALLOW", ", ".join(kept.recipients()))
                if not going:
                    handled += 1
        return handled
