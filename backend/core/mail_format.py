"""Every email DOCKET sends, in one layout.

Before this, each email was a block of plain text with a bare link pasted in
the middle, and each part of the system wrote its own subject prefix. Now one
function builds them all:

    [Company] Subject
    +--------------------------------------------+
    | Company                         via DOCKET |
    |--------------------------------------------|
    | Subject                                    |
    | Hello Name,                                |
    | the paragraphs                             |
    | [ Button ]                                 |
    | Regards, Company                           |
    |--------------------------------------------|
    | footer: who sent it, where replies go      |
    +--------------------------------------------+

Callers keep writing plain sentences. A paragraph that is only a link becomes
a button, labelled from what the link does (claim, verify, reset...); a
paragraph of "- " lines becomes a list. The same words go out as a plain-text
part for mail clients that show no HTML.

The HTML is tables and inline styles, the only layout Outlook and Gmail both
draw the same way.
"""
import html
import re
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.core.mail import EmailMultiAlternatives

# The workspace accent (Settings > Appearance), as the app paints it in light
# mode: frontend/src/studio.js.
ACCENTS = {
    "blue": "#0066cc", "indigo": "#4b3fd4", "purple": "#7b3fb8", "pink": "#b8235a",
    "crimson": "#b3243a", "orange": "#b2400a", "gold": "#8a5d00", "forest": "#0f6b45",
    "teal": "#0f6b6b", "graphite": "#3a3a3f",
}
FONT = "-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
URL_ONLY = re.compile(r"^https?://\S+$")
URL_IN_TEXT = re.compile(r"https?://[^\s<>\"]+")


def _org():
    from .models import OrgSetting
    from .seed import ORG
    row = OrgSetting.objects.filter(pk=1).first()
    data = {**ORG, **((row.data if row else {}) or {})}
    return data.get("name") or "DOCKET", ACCENTS.get(data.get("accent"), ACCENTS["blue"])


def button_label(url):
    """What pressing the link does, in the words on the button."""
    parts = urlsplit(url)
    q = parse_qs(parts.query)
    if "register" in q:
        if len(q["register"][0]) <= 8:
            return "Register as a vendor"
        return "Open the invitation" if "next" in q else "Activate your vendor account"
    if "vtoken" in q:
        return "Confirm your email"
    if "rtoken" in q:
        return "Choose a new password"
    if "itoken" in q:
        return "Accept the invitation"
    if "/app/" in parts.path or parts.path.endswith("/app"):
        return "Open in DOCKET"
    return "Open the link"


def _blocks(text):
    """The body as ("p", lines) / ("list", items) / ("button", url) blocks."""
    out = []
    for raw in re.split(r"\n\s*\n", (text or "").strip()):
        lines = [l.strip() for l in raw.strip().splitlines() if l.strip()]
        if not lines:
            continue
        if len(lines) == 1 and URL_ONLY.match(lines[0]):
            out.append(("button", lines[0]))
        elif all(l.startswith(("- ", "* ", "• ")) for l in lines):
            out.append(("list", [l[2:].strip() for l in lines]))
        else:
            out.append(("p", lines))
    return out


def _inline(line):
    """One line of body text as HTML: escaped, with any link made clickable."""
    out, at = [], 0
    for m in URL_IN_TEXT.finditer(line):
        url = m.group(0).rstrip(".,;:)")
        out.append(html.escape(line[at:m.start()]))
        out.append(f'<a href="{html.escape(url)}" style="color:inherit;text-decoration:underline">'
                   f"{html.escape(url)}</a>")
        at = m.start() + len(url)
    out.append(html.escape(line[at:]))
    return "".join(out)


def _footer_words(org):
    replies = ", ".join(settings.EMAIL_REPLY_TO)
    if replies:
        return f"Sent by DOCKET for {org}. Reply to this email to reach {replies}."
    sender = str(settings.DEFAULT_FROM_EMAIL).lower()
    if "noreply" in sender or "no-reply" in sender:
        return f"Sent by DOCKET for {org}. This mailbox is not read, so please don't reply."
    return f"Sent by DOCKET for {org}."


def render(subject, text, *, name=None, action=None):
    """(plain_text, html) for one email. `action` is (label, url) for a button
    the text does not already carry."""
    org, accent = _org()
    demo = bool(getattr(settings, "DEMO_LOGIN", False))
    blocks = _blocks(text)
    if action and action[1] and not any(b == ("button", action[1]) for b in blocks):
        blocks.append(("button", action[1]))
    labels = {action[1]: action[0]} if action and action[1] else {}
    greeted = bool(blocks) and blocks[0][0] == "p" and re.match(r"(?i)^(dear|hello|hi)\b", blocks[0][1][0])
    greeting = None if greeted else (f"Hello {name}," if name else "Hello,")
    footer = _footer_words(org)
    demo_words = "DOCKET demo: the company, people and tenders in this email are sample data."

    # ---- plain text ---------------------------------------------------------
    t = []
    if demo:
        t += [demo_words, ""]
    if greeting:
        t += [greeting, ""]
    for kind, val in blocks:
        if kind == "button":
            t += [f"{labels.get(val) or button_label(val)}:", val, ""]
        elif kind == "list":
            t += [f"- {item}" for item in val] + [""]
        else:
            t += val + [""]
    t += ["Regards,", org, "", "--", footer]
    plain = "\n".join(t).strip() + "\n"

    # ---- HTML ---------------------------------------------------------------
    p_style = "margin:0 0 16px;font-size:15px;line-height:1.6;color:#1f2937"
    body = []
    if greeting:
        body.append(f'<p style="{p_style}">{html.escape(greeting)}</p>')
    first_button = True
    for kind, val in blocks:
        if kind == "button":
            label = html.escape(labels.get(val) or button_label(val))
            href = html.escape(val)
            body.append(
                '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:4px 0 20px">'
                f'<tr><td style="border-radius:6px;background:{accent}">'
                f'<a href="{href}" style="display:inline-block;padding:12px 24px;font-family:{FONT};'
                f'font-size:15px;font-weight:600;line-height:1.2;color:#ffffff;text-decoration:none;'
                f'border-radius:6px">{label}</a></td></tr></table>')
            if first_button:
                body.append(
                    f'<p style="margin:-8px 0 20px;font-size:12px;line-height:1.5;color:#6b7280">'
                    f'If the button does not work, copy this link into your browser:<br>'
                    f'<a href="{href}" style="color:#6b7280;word-break:break-all">{href}</a></p>')
                first_button = False
        elif kind == "list":
            items = "".join(f'<li style="margin:0 0 6px">{_inline(i)}</li>' for i in val)
            body.append(f'<ul style="margin:0 0 16px;padding-left:20px;font-size:15px;'
                        f'line-height:1.6;color:#1f2937">{items}</ul>')
        else:
            body.append(f'<p style="{p_style}">' + "<br>".join(_inline(l) for l in val) + "</p>")
    body.append(f'<p style="{p_style};margin-top:8px">Regards,<br><strong>{html.escape(org)}</strong></p>')

    first_words = next((" ".join(v) for k, v in blocks if k == "p"), "")
    preheader = html.escape(first_words[:140])
    demo_row = (
        f'<tr><td style="padding:10px 28px;background:#fff8e1;border-bottom:1px solid #f3e3a6;'
        f'font-family:{FONT};font-size:12.5px;line-height:1.5;color:#6b4e00">{html.escape(demo_words)}</td></tr>'
        if demo else "")
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><title>{html.escape(subject)}</title></head>
<body style="margin:0;padding:0;background:#f3f4f6">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">{preheader}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#f3f4f6">
<tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
       style="max-width:600px;background:#ffffff;border:1px solid #e5e7eb;border-radius:10px;border-collapse:separate;overflow:hidden">
<tr><td style="height:4px;line-height:4px;font-size:0;background:{accent}">&nbsp;</td></tr>
<tr><td style="padding:18px 28px;border-bottom:1px solid #eef0f3">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
    <td style="font-family:{FONT};font-size:16px;font-weight:700;color:#111827">{html.escape(org)}</td>
    <td align="right" style="font-family:{FONT};font-size:12px;color:#9ca3af">via DOCKET</td>
  </tr></table>
</td></tr>
{demo_row}
<tr><td style="padding:28px 28px 12px;font-family:{FONT}">
<h1 style="margin:0 0 18px;font-size:21px;line-height:1.3;font-weight:700;color:#111827">{html.escape(subject)}</h1>
{"".join(body)}
</td></tr>
<tr><td style="padding:16px 28px;background:#f9fafb;border-top:1px solid #eef0f3;font-family:{FONT};
               font-size:12px;line-height:1.5;color:#6b7280">{html.escape(footer)}</td></tr>
</table>
</td></tr></table>
</body></html>"""
    return plain, page


def compose(to, subject, text, *, name=None, action=None, connection=None):
    """The message, ready to send: "[Company] Subject", plain text and HTML."""
    org, _ = _org()
    plain, page = render(subject, text, name=name, action=action)
    msg = EmailMultiAlternatives(f"[{org}] {subject}", plain, settings.DEFAULT_FROM_EMAIL,
                                 [to] if isinstance(to, str) else list(to),
                                 reply_to=settings.EMAIL_REPLY_TO, connection=connection)
    msg.attach_alternative(page, "text/html")
    return msg
