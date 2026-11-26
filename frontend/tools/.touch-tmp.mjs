// Finds bordered boxes whose edges touch (gap < 6px) or overlap, on every screen.
import { chromium } from "playwright";
import fs from "node:fs";
const base = "http://127.0.0.1:8765";
const out = process.argv[2];
const onlyUsers = process.argv[3] ? process.argv[3].split(",") : null;
const BUYERS = ["tunde","amara","chidi","funke","deji","ngozi","mark","bisi","aisha","auctionhost"];
const VENDORS = ["coldline","harmattan","bluechip","staffbidder"];
const BUYER_PAGES = ["dashboard","tenders","auctions","new","suppliers","team","analytics","finance","scorecards","audit","approvals","evals",
  "tender/t1","tender/t2","tender/t3","tender/t4","tender/t5","tender/t6","tender/th-2026-006","auction/a1","auction/asaledemo"];
const VENDOR_PAGES = ["portal","bidroom/t1","bidroom/t2","bidroom/t3","bidroom/t4","bidroom/t5","bidroom/t6","auction/a1","auction/asaledemo"];
const VIEWS = [[1440, 900], [1024, 768], [390, 844]];

const scan = () => {
  const skipTags = new Set(["INPUT","SELECT","TEXTAREA","BUTTON","OPTION","IMG","LABEL","A","SUMMARY","svg","TR","TD","TH","TABLE","THEAD","TBODY"]);
  const boxes = [];
  for (const el of document.querySelectorAll("body *")) {
    if (skipTags.has(el.tagName) || el.closest("svg")) continue;
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden" || +cs.opacity === 0) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 100 || r.height < 28) continue;
    const bw = ["Top","Right","Bottom","Left"].map((s) => parseFloat(cs["border" + s + "Width"]));
    const bc = cs.borderTopColor;
    const borderVisible = bw.every((w) => w >= 0.5) && !/rgba\([^)]*,\s*0\)/.test(bc) && bc !== "transparent";
    const shadowCard = cs.boxShadow !== "none" && parseFloat(cs.borderTopLeftRadius) > 4 &&
                       cs.backgroundColor !== "rgba(0, 0, 0, 0)";
    if (!borderVisible && !shadowCard) continue;
    // anything inside a fixed/absolute layer (menus, dialogs, toasts) is not page flow
    let p = el, floating = false;
    while (p && p !== document.body) { const s = getComputedStyle(p).position; if (s === "fixed" || s === "absolute") { floating = true; break; } p = p.parentElement; }
    if (floating) continue;
    boxes.push({ el, r });
  }
  const desc = (el) => {
    const h = el.querySelector("h1,h2,h3,h4,summary,.chead,b,strong,.lbl");
    const t = ((h && h.textContent) || el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 40);
    const cls = typeof el.className === "string" && el.className ? "." + el.className.trim().split(/\s+/).join(".") : "";
    return `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}${cls} "${t}"`;
  };
  const found = [];
  for (let i = 0; i < boxes.length; i++) for (let j = 0; j < boxes.length; j++) {
    if (i === j) continue;
    const A = boxes[i], B = boxes[j];
    if (A.el.contains(B.el) || B.el.contains(A.el)) continue;
    const a = A.r, b = B.r;
    const hOverlap = Math.min(a.right, b.right) - Math.max(a.left, b.left);
    const vOverlap = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    if (hOverlap > 40 && b.top >= a.top) {          // B below A
      const gap = b.top - a.bottom;
      if (gap > -3 && gap < 6) found.push({ kind: "stacked", gap: Math.round(gap), a: desc(A.el), b: desc(B.el) });
    }
    if (vOverlap > 20 && b.left >= a.left && i < j || (vOverlap > 20 && b.left > a.left)) {   // B right of A
      const gap = b.left - a.right;
      if (gap > -3 && gap < 6) found.push({ kind: "side", gap: Math.round(gap), a: desc(A.el), b: desc(B.el) });
    }
    if (hOverlap > 8 && vOverlap > 8 && i < j) found.push({ kind: "overlap", gap: -Math.round(Math.min(hOverlap, vOverlap)), a: desc(A.el), b: desc(B.el) });
  }
  const seen = new Set();
  return found.filter((f) => { const k = f.kind + f.a + f.b; if (seen.has(k)) return false; seen.add(k); return true; });
};

const browser = await chromium.launch();
const results = [];
const tokens = {};
for (const [w, h] of VIEWS) {
  for (const user of [...BUYERS, ...VENDORS]) {
    if (onlyUsers && !onlyUsers.includes(user)) continue;
    if (!tokens[user]) {
      const r = await fetch(`${base}/api/auth/demo/`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ username: user }) });
      tokens[user] = (await r.json().catch(() => ({}))).token;
    }
    if (!tokens[user]) { console.log("login failed", user); continue; }
    const pages = VENDORS.includes(user) ? VENDOR_PAGES : BUYER_PAGES;
    for (const p of pages) {
      for (let attempt = 0; attempt < 2; attempt++) {
        const ctx = await browser.newContext({ viewport: { width: w, height: h }, reducedMotion: "reduce" });
        await ctx.addInitScript(({ t, u }) => { try { sessionStorage.setItem("docket_demo", "0");
          localStorage.setItem("docket.auth.main", JSON.stringify({ token: t, username: u })); } catch {} }, { t: tokens[user], u: user });
        const page = await ctx.newPage();
        try {
          await page.goto(`${base}/app/${p}`); await page.waitForLoadState("networkidle", { timeout: 8000 }).catch(() => {});
          await page.waitForTimeout(500);
          const g = page.getByRole("dialog", { name: "Getting started guide" });
          if (await g.count()) await g.getByRole("button", { name: "Close", exact: true }).click().catch(() => {});
          const batch = [];
          for (const f of await page.evaluate(scan)) batch.push({ w, user, path: new URL(page.url()).pathname, tab: "", ...f });
          const tabs = page.locator('[role="tab"]');
          const n = await tabs.count();
          for (let k = 0; k < n; k++) {
            const t = tabs.nth(k); if (!(await t.isVisible().catch(() => false))) continue;
            const name = (await t.textContent()).replace(/\s+/g, " ").trim().slice(0, 30);
            await t.click({ timeout: 3000 }).catch(() => {}); await page.waitForTimeout(450);
            for (const f of await page.evaluate(scan)) batch.push({ w, user, path: new URL(page.url()).pathname, tab: name, ...f });
          }
          results.push(...batch); await ctx.close(); break;
        } catch (e) { console.log("retry", w, user, p, e.message.split("\n")[0]); await ctx.close().catch(() => {}); }
      }
    }
    console.log("done", w, user, results.length);
    fs.writeFileSync(`${out}/touch.json`, JSON.stringify(results, null, 1));
  }
}
await browser.close();
fs.writeFileSync(`${out}/touch.json`, JSON.stringify(results, null, 1));
console.log("findings", results.length);
