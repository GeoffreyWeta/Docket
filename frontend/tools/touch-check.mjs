/* Boxes that touch: two cards, panels or tiles whose borders meet (or nearly
   meet) because nothing put a gap between them. overlap-check.mjs reads the
   stylesheets; this one opens every screen, because a missing gap is a fact
   about the rendered page, not about any one rule. It is how the New tender
   cards sitting border to border were found to be one case of a wider habit:
   .card carries no margin, so every screen has to space its own cards.

   It opens the signed-out pages, then signs in as each demo persona and opens
   each screen and every tab on it, at three widths, and reports:
     stacked / side  two boxes, neither inside the other, under 6px apart
     overlap         two boxes on top of each other
     nested          a bordered box flush against the inside edge of another,
                     so their two borders draw as one thick line
     double rule     a bottom border directly above a top border
   A screen that does not draw is reported too, never passed.

   Run against an isolated, seeded local server, like ux-regression.mjs:
     UX_BASE_URL=http://127.0.0.1:8765 node tools/touch-check.mjs [--users amara,coldline] [--json out.json]
*/
import { chromium } from "playwright";
import fs from "node:fs";

const base = process.env.UX_BASE_URL || "http://127.0.0.1:8765";
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(base)) throw new Error("Use an isolated local demo server for this check.");
const arg = (name) => { const i = process.argv.indexOf(name); return i > 0 ? process.argv[i + 1] : null; };
const onlyUsers = arg("--users")?.split(",") ?? null;
const jsonOut = arg("--json");

const BUYERS = ["tunde", "amara", "chidi", "funke", "deji", "ngozi", "mark", "bisi", "aisha", "auctionhost"];
const VENDORS = ["coldline", "harmattan", "bluechip", "staffbidder"];
const TENDERS = ["t1", "t2", "t3", "t4", "t5", "t6"];
const BUYER_PAGES = ["dashboard", "tenders", "auctions", "new", "suppliers", "team", "analytics", "finance",
  "scorecards", "audit", "approvals", "evals", ...TENDERS.map((t) => "tender/" + t), "tender/th-2026-006",
  "auction/a1", "auction/asaledemo"];
// Signed out: the front page and the forms a visitor sees before an account.
const SIGNED_OUT = "signedout";
const PUBLIC_PAGES = ["", "signin", "demo", "forgot", "register"];
const VENDOR_PAGES = ["portal", ...TENDERS.map((t) => "bidroom/" + t), "auction/a1", "auction/asaledemo"];
const WIDTHS = [[1440, 900], [1024, 768], [390, 844]];
const TOO_CLOSE = 6;

/* Runs in the page. A "box" is anything at least 100x28 with a visible border
   on all four sides, or a rounded, filled, shadowed surface (a card in the
   studio layout has a transparent border and is drawn by its shadow). Form
   controls, buttons, table parts and anything in a floating layer (menus,
   dialogs, toasts) are left out: they are meant to sit close or on top. */
const scan = (TOO_CLOSE) => {
  const skip = new Set(["INPUT", "SELECT", "TEXTAREA", "BUTTON", "OPTION", "IMG", "LABEL", "A", "SUMMARY",
    "svg", "TR", "TD", "TH", "TABLE", "THEAD", "TBODY"]);
  const floating = (el) => {
    for (let p = el; p && p !== document.body; p = p.parentElement) {
      const s = getComputedStyle(p).position;
      if (s === "fixed" || s === "absolute") return true;
    }
    return false;
  };
  const boxes = [];
  for (const el of document.querySelectorAll("body *")) {
    if (skip.has(el.tagName) || el.closest("svg")) continue;
    // checkVisibility also says no for content inside a closed <details>, which
    // still reports a layout box - laid out as if open, so it "overlaps"
    // whatever follows the collapsed section.
    if (!el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (r.width < 100 || r.height < 28) continue;
    // A rotated element's box is the rectangle around the tilted shape, so it
    // "overlaps" neighbours the shape itself never reaches. The front page's
    // tilted tender card with the flow pill tucked under it is the case.
    const m = (cs.transform.match(/matrix\(([^)]+)\)/) || [])[1]?.split(",").map(Number);
    if (m && (Math.abs(m[1]) > 0.01 || Math.abs(m[2]) > 0.01)) continue;
    const widths = ["Top", "Right", "Bottom", "Left"].map((s) => parseFloat(cs["border" + s + "Width"]));
    const color = cs.borderTopColor;
    const bordered = widths.every((w) => w >= 0.5) && color !== "transparent" && !/rgba\([^)]*,\s*0\)/.test(color);
    const shadowed = cs.boxShadow !== "none" && parseFloat(cs.borderTopLeftRadius) > 4
      && cs.backgroundColor !== "rgba(0, 0, 0, 0)";
    if ((bordered || shadowed) && !floating(el)) boxes.push({ el, r, bordered });
  }
  const name = (el) => {
    const h = el.querySelector("h1,h2,h3,h4,summary,.chead,b,strong,.lbl");
    const text = ((h && h.textContent) || el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 40);
    const cls = typeof el.className === "string" && el.className.trim()
      ? "." + el.className.trim().split(/\s+/).join(".") : "";
    return `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}${cls} "${text}"`;
  };
  const found = [];
  // A bordered box drawn flush inside another box: its line sits on the
  // outer edge (a border, or the shadow a studio card is drawn with).
  for (const A of boxes) for (const B of boxes) {
    if (A === B || !A.el.contains(B.el) || !B.bordered) continue;
    const a = A.r, b = B.r;
    const flush = [["top", b.top - a.top], ["bottom", a.bottom - b.bottom],
                   ["left", b.left - a.left], ["right", a.right - b.right]].filter(([, d]) => d >= 0 && d < 3);
    if (flush.length) found.push({ kind: "nested", gap: Math.round(Math.min(...flush.map(([, d]) => d))),
      a: name(A.el), b: name(B.el) + " on " + flush.map(([s]) => s).join("+") });
  }
  // A rule along the bottom of one element directly above a rule along the
  // top of the next: a 2px line where a 1px one was meant.
  const lines = [];
  for (const el of document.querySelectorAll("body *")) {
    if (el.closest("svg") || ["TR", "TD", "TH", "THEAD", "TBODY", "TABLE"].includes(el.tagName)) continue;
    if (!el.checkVisibility({ opacityProperty: true, visibilityProperty: true }) || floating(el)) continue;
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (r.width < 100) continue;
    const seen = (side) => parseFloat(cs[`border${side}Width`]) >= 0.5 && cs[`border${side}Style`] !== "none"
      && !/rgba\([^)]*,\s*0\)/.test(cs[`border${side}Color`]);
    if (seen("Bottom")) lines.push({ el, r, edge: "bottom", y: r.bottom });
    if (seen("Top")) lines.push({ el, r, edge: "top", y: r.top });
  }
  for (const L of lines) for (const M of lines) {
    if (L.edge !== "bottom" || M.edge !== "top" || L.el === M.el) continue;
    if (L.el.contains(M.el) || M.el.contains(L.el)) continue;
    const across = Math.min(L.r.right, M.r.right) - Math.max(L.r.left, M.r.left);
    const gap = M.y - L.y;
    if (across > 40 && gap >= -0.5 && gap < 2) found.push({ kind: "double rule", gap: Math.round(gap), a: name(L.el), b: name(M.el) });
  }
  for (const A of boxes) for (const B of boxes) {
    if (A === B || A.el.contains(B.el) || B.el.contains(A.el)) continue;
    const a = A.r, b = B.r;
    const across = Math.min(a.right, b.right) - Math.max(a.left, b.left);   // shared width
    const along = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);    // shared height
    if (across > 8 && along > 8) {
      if (a.top < b.top || (a.top === b.top && a.left < b.left))
        found.push({ kind: "overlap", gap: -Math.round(Math.min(across, along)), a: name(A.el), b: name(B.el) });
      continue;
    }
    if (across > 40 && b.top > a.top) {
      const gap = b.top - a.bottom;
      if (gap > -3 && gap < TOO_CLOSE) found.push({ kind: "stacked", gap: Math.round(gap), a: name(A.el), b: name(B.el) });
    }
    if (along > 20 && b.left > a.left) {
      const gap = b.left - a.right;
      if (gap > -3 && gap < TOO_CLOSE) found.push({ kind: "side", gap: Math.round(gap), a: name(A.el), b: name(B.el) });
    }
  }
  return found;
};

const login = async (username) => {
  const r = await fetch(`${base}/api/auth/demo/`, { method: "POST",
    headers: { "content-type": "application/json" }, body: JSON.stringify({ username }) });
  return (await r.json().catch(() => ({}))).token;
};

const browser = await chromium.launch();
const results = [];
const unchecked = [];
const tokens = {};
try {
  for (const [w, h] of WIDTHS) {
    for (const user of [SIGNED_OUT, ...BUYERS, ...VENDORS]) {
      if (onlyUsers && !onlyUsers.includes(user)) continue;
      if (user !== SIGNED_OUT) {
        tokens[user] ??= await login(user);
        if (!tokens[user]) { console.log(`login failed: ${user}`); continue; }
      }
      const pages = user === SIGNED_OUT ? PUBLIC_PAGES : VENDORS.includes(user) ? VENDOR_PAGES : BUYER_PAGES;
      for (const p of pages) {
        // A fresh context per screen: a tab that crashes (low memory does it)
        // costs one screen and one retry, not the rest of the run.
        for (let attempt = 0; attempt < 2; attempt++) {
          const ctx = await browser.newContext({ viewport: { width: w, height: h }, reducedMotion: "reduce" });
          if (tokens[user]) await ctx.addInitScript(({ t, u }) => {
            try {
              sessionStorage.setItem("docket_demo", "0");
              localStorage.setItem("docket.auth.main", JSON.stringify({ token: t, username: u }));
            } catch {}
          }, { t: tokens[user], u: user });
          const page = await ctx.newPage();
          try {
            await page.goto(user === SIGNED_OUT ? `${base}/${p}` : `${base}/app/${p}`);
            await page.waitForLoadState("networkidle", { timeout: 8000 }).catch(() => {});
            await page.waitForTimeout(500);
            // A screen that never drew has no boxes and so nothing "wrong" with
            // it. Count it as a failure, not a pass: a bundle rebuilt under a
            // running server 404s and every screen after that comes up empty.
            const drawn = await page.evaluate(() => (document.querySelector("#root")?.innerText || "").trim().length > 40);
            if (!drawn) throw new Error("the screen did not draw");
            const guide = page.getByRole("dialog", { name: "Getting started guide" });
            if (await guide.count()) await guide.getByRole("button", { name: "Close", exact: true }).click().catch(() => {});
            const batch = [];
            const record = async (tab) => {
              const where = new URL(page.url()).pathname;
              for (const f of await page.evaluate(scan, TOO_CLOSE)) batch.push({ w, user, where, tab, ...f });
            };
            await record("");
            const tabs = page.locator('[role="tab"]');
            for (let k = 0, n = await tabs.count(); k < n; k++) {
              const t = tabs.nth(k);
              if (!(await t.isVisible().catch(() => false))) continue;
              const label = (await t.textContent()).replace(/\s+/g, " ").trim().slice(0, 30);
              await t.click({ timeout: 3000 }).catch(() => {});
              await page.waitForTimeout(450);
              await record(label);
            }
            results.push(...batch);
            await ctx.close();
            break;
          } catch (e) {
            console.log(`${attempt ? "FAILED" : "retry"} ${w}px ${user} ${p}: ${e.message.split("\n")[0]}`);
            if (attempt) unchecked.push(`${p} as ${user} @${w}`);
            await ctx.close().catch(() => {});
          }
        }
      }
      console.log(`checked ${w}px as ${user}`);
      if (jsonOut) fs.writeFileSync(jsonOut, JSON.stringify(results, null, 1));
    }
  }
} finally {
  await browser.close();
}

/* One line per pair of boxes, with every place it was seen. */
const groups = new Map();
for (const r of results) {
  const key = `${r.kind} | ${r.a} | ${r.b}`;
  const g = groups.get(key) || { ...r, gaps: new Set(), seen: new Set() };
  g.gaps.add(r.gap);
  g.seen.add(`${r.where}${r.tab ? " [" + r.tab + "]" : ""} @${r.w}`);
  groups.set(key, g);
}
for (const g of groups.values()) {
  console.log(`\n${g.kind.toUpperCase()} gap ${[...g.gaps].join("/")}px\n  ${g.a}\n  ${g.b}`);
  const seen = [...g.seen];
  console.log("  seen: " + seen.slice(0, 6).join("; ") + (seen.length > 6 ? `; +${seen.length - 6} more` : ""));
}
console.log(`\n${groups.size} pairs of boxes too close or overlapping.`);
if (unchecked.length) console.log(`${unchecked.length} screens could not be checked: ${unchecked.join("; ")}`);
process.exit(groups.size || unchecked.length ? 1 : 0);
