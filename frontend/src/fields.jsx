/* Form fields for questions with a fixed set of answers.

   Every form that asks for a category, a location, a unit, a phone number and
   the like uses these, so the same question is asked the same way everywhere
   and lands in the data spelled one way. The lists come from vocab.js, which
   reads the file the server validates against.

   Each takes `value` and calls `onChange(value)` with the stored value, never
   an event, so a form's setter can be passed straight in. */
import React, { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

import { fmtMoney } from "./helpers";
import { Icon } from "./icons";

import {
  BID_DOC_TYPES, COUNTRIES, CURRENCIES, DECLINE_REASONS, DELIVERY_SITES, DOC_TYPES, FAMILIES, FY_STARTS, INCOTERMS,
  INDUSTRIES, LOCATIONS, NIGERIAN_STATES, PAYMENT_TERMS, PRODUCTS, TIMEZONES, UNITS, groupNational, incotermWords, joinPhone,
  phoneProblem, splitPhone,
} from "./vocab";

const pairs = (xs) => xs.map((x) => (Array.isArray(x) ? x : [x, x]));

/** A <select> over fixed answers. `options` is a list of values or [value,
    label] pairs; `groups` is [{label, options}] for an <optgroup> list.

    A value already on the record that is not on the list stays selectable and
    says so: opening an old record and saving it must not quietly change a
    field nobody touched. The server lets an unchanged value through on the
    same terms (see vocab.py). */
export function Choice({ id, value, onChange, options, groups, placeholder = "Choose…",
                         required = false, disabled, ariaLabel, className = "" }) {
  const sets = groups ? groups.map((g) => ({ label: g.label, options: pairs(g.options) }))
    : [{ label: null, options: pairs(options || []) }];
  const v = value || "";
  const stray = v && !sets.some((g) => g.options.some(([o]) => o === v));
  const rows = (opts) => opts.map(([o, l]) => <option key={o} value={o}>{l}</option>);
  return (
    <select id={id} className={"in " + className} value={v} required={required} disabled={disabled} aria-label={ariaLabel}
            onChange={(e) => onChange(e.target.value)}>
      <option value="" disabled={required}>{placeholder}</option>
      {stray && <option value={v}>{v} (not on the list)</option>}
      {sets.map((g) => (g.label
        ? <optgroup key={g.label} label={g.label}>{rows(g.options)}</optgroup>
        : rows(g.options)))}
    </select>
  );
}

/* ---------------- the register ---------------- */

/** The spend taxonomy, grouped by family. "Uncategorised" is where the
    importer puts what it cannot place, so nobody is offered it as a choice;
    a record already in it still shows it. */
export function CategorySelect({ value, ...rest }) {
  const groups = FAMILIES.map((f) => ({
    label: f.label,
    options: f.categories.filter((c) => c !== "Uncategorised" || value === c),
  }));
  return <Choice groups={groups} value={value} placeholder="Choose a category" {...rest} />;
}

/** Where a vendor is. "-" is how the register spells "not recorded". */
export function LocationSelect({ value, ...rest }) {
  const groups = LOCATIONS.map((g) => ({ label: g.group, options: g.values }));
  /* "not recorded": a hyphen now, an em dash on rows saved before */
  const blank = value === "-" || value === "\u2014";
  return <Choice groups={groups} value={blank ? "" : value} placeholder="Choose a location" {...rest} />;
}

export function PaymentTermsSelect(props) {
  return <Choice options={PAYMENT_TERMS} placeholder="Not agreed yet" {...props} />;
}

/** What kind of compliance document a file is. */
export function DocTypeSelect(props) {
  return <Choice options={DOC_TYPES} placeholder="What is this document?" {...props} />;
}

/** What a document attached to a bid is: a quotation, a specification... */
/** The eleven Incoterms 2020 rules, in their two groups: any mode of
    transport, and sea and inland waterway only. Blank states no delivery terms. */
export function IncotermSelect(props) {
  const groups = [...new Set(INCOTERMS.map((r) => r[2]))].map((g) => ({
    label: g, options: INCOTERMS.filter((r) => r[2] === g).map(([code, name]) => [code, `${code} - ${name}`]),
  }));
  return <Choice groups={groups} placeholder="No delivery terms stated" {...props} />;
}

/** Why a vendor says it will not bid. */
export function DeclineReasonSelect(props) {
  return <Choice options={DECLINE_REASONS} placeholder="Choose a reason" {...props} />;
}

/* Delivery terms and the credit limit, on a tender or an auction. The
   Incoterm comes off the list of the eleven 2020 rules and says what it means
   once picked, because "CPT" and "CIP" differ by one insurance policy and
   nobody should have to remember which. */
export function TradeTerms({ f, set, disabled = false, idp = "nt" }) {
  const rule = INCOTERMS.find(([c]) => c === f.incoterm);
  return (
    <>
      <div className="grid g2">
        <div className="frow"><label className="lbl" htmlFor={`${idp}-inco`}>Incoterm <span className="faint">optional</span></label>
          <IncotermSelect id={`${idp}-inco`} disabled={disabled} value={f.incoterm || ""} onChange={(v) => set("incoterm", v)} />
          <div className="hint">{rule ? rule[3] : "Who handles shipping, insurance and clearance, and where risk passes to you."}</div></div>
        <div className="frow" id={`${idp}-place`}><label className="lbl" htmlFor={`${idp}-incoplace`}>Named place</label>
          <input id={`${idp}-incoplace`} className="in" maxLength={120} disabled={disabled || !f.incoterm}
                 placeholder={f.incoterm ? (rule && rule[2].startsWith("Sea") ? "e.g. Apapa Port, Lagos" : "e.g. Ikeja central warehouse") : "Choose an Incoterm first"}
                 value={f.incotermPlace || ""} onChange={(e) => set("incotermPlace", e.target.value)} />
          <div className="hint">{f.incoterm && String(f.incotermPlace || "").trim()
            ? <>Vendors read: <b>{incotermWords(f.incoterm, f.incotermPlace)}</b></>
            : "The port, warehouse or address the rule applies at."}</div></div>
      </div>
      <div className="grid g2">
        <div className="frow"><label className="lbl" htmlFor={`${idp}-credit`}>Credit limit <span className="faint">optional</span></label>
          <input id={`${idp}-credit`} className="in" type="number" min="0" inputMode="numeric" placeholder="In naira" disabled={disabled}
                 value={f.creditLimit || ""} onChange={(e) => set("creditLimit", e.target.value)} />
          <div className="hint">{Number(f.creditLimit) > 0
            ? `Vendors accept that you may owe them up to ${fmtMoney(Number(f.creditLimit))} at a time before paying.`
            : "The most you may owe the winning vendor at one time before paying. Vendors accept it with the payment terms."}</div></div>
      </div>
    </>
  );
}

export function BidDocTypeSelect(props) {
  return <Choice options={BID_DOC_TYPES} placeholder="What is this document?" {...props} />;
}

/* ---------------- what is bought ---------------- */

export function UnitSelect(props) {
  const groups = UNITS.map((g) => ({ label: g.group, options: g.values }));
  return <Choice groups={groups} placeholder="Unit" {...props} />;
}

/* ---------------- typing with suggestions ----------------

   A text box that offers what is on a list as you type, and finishes the
   word: type "ag" and "O (Diesel)" shows faintly after the caret. Tab or the
   right arrow takes it, the arrows walk the list, Enter picks, Escape closes.
   Options are {value, words?, group?}: `words` are other things people type
   for it ("diesel" finds AGO), `group` heads the list while nothing is typed. */

const norm = (s) => String(s || "").toLowerCase().replace(/\s+/g, " ").trim();

/** The options matching `q`, best first: the name starting with it, then a
    word for it starting with it, then a word inside the name, then anywhere.
    "Anywhere" waits for three letters, or "la" would offer New Zealand. */
export function rankMatches(options, q) {
  const n = norm(q);
  if (!n) return options;
  const hits = [];
  options.forEach((o, i) => {
    const name = norm(o.value);
    const words = (o.words || []).map(norm);
    const s = name.startsWith(n) ? 0
      : words.some((w) => w.startsWith(n)) ? 1
      : name.split(/[\s(]+/).some((w) => w.startsWith(n)) ? 2
      : n.length >= 3 && (name.includes(n) || words.some((w) => w.includes(n))) ? 3 : -1;
    if (s >= 0) hits.push([s, i, o]);
  });
  return hits.sort((a, b) => a[0] - b[0] || a[1] - b[1]).map((h) => h[2]);
}

/** `text` with the part that matches `q` marked. */
function Hl({ text, q }) {
  const n = String(q || "").trim().toLowerCase();
  const low = text.toLowerCase();
  /* the start of a word first: "gas" marks "Gas", not the middle of a word */
  let i = -1;
  for (let at = low.indexOf(n); n && at >= 0; at = low.indexOf(n, at + 1)) {
    if (i < 0) i = at;
    if (at === 0 || /[\s(]/.test(low[at - 1])) { i = at; break; }
  }
  if (i < 0) return text;
  return <>{text.slice(0, i)}<mark>{text.slice(i, i + n.length)}</mark>{text.slice(i + n.length)}</>;
}

/* What the finishing text copies off the box so the two line up exactly. */
const GHOST_STYLE = ["paddingLeft", "paddingRight", "paddingTop", "paddingBottom", "borderLeftWidth",
  "borderRightWidth", "borderTopWidth", "borderBottomWidth", "fontFamily", "fontSize", "fontWeight",
  "letterSpacing"];

export function Suggest({ value, onChange, onPick, options, render, lead, empty, max = 8,
                          className = "", inputClassName = "", placeholder, ariaLabel, autoFocus,
                          onKeyDown, onPaste, onBlur }) {
  const [open, setOpen] = useState(false);
  const [typing, setTyping] = useState(false);
  const [active, setActive] = useState(-1);
  const input = useRef(null);
  const ghostEl = useRef(null);
  const listId = useId();
  const q = String(value || "");
  const current = options.find((o) => norm(o.value) === norm(q));
  /* Typing narrows the list. Coming back to a box that already holds an
     answer, or nothing, shows the whole list so it can be changed. */
  const narrowed = typing && !!q.trim();
  const shown = narrowed ? rankMatches(options, q).slice(0, max) : options;
  const act = active < shown.length ? active : -1;
  const top = narrowed ? shown[0] : null;
  const ghost = top && top.value.toLowerCase().startsWith(q.toLowerCase()) && top.value.length > q.length
    ? top.value.slice(q.length) : "";
  const listOpen = open && (shown.length > 0 || (narrowed && !!empty));

  /* The finishing text sits behind the box in the box's own type. Once the
     typing is wider than the box it scrolls, and the two would part, so the
     finishing text steps aside. */
  useLayoutEffect(() => {
    const el = input.current, g = ghostEl.current;
    if (!el || !g) return;
    const cs = getComputedStyle(el);
    GHOST_STYLE.forEach((k) => { g.style[k] = cs[k]; });
    g.style.visibility = el.scrollWidth > el.clientWidth + 1 ? "hidden" : "visible";
  });

  useEffect(() => {
    if (listOpen && act >= 0) document.getElementById(`${listId}-${act}`)?.scrollIntoView({ block: "nearest" });
  }, [act, listOpen, listId]);

  const pick = (o, how) => {
    if (onPick) onPick(o, how); else onChange(o.value);
    setOpen(false); setTyping(false); setActive(-1);
  };
  const key = (e) => {
    const n = shown.length;
    const atEnd = e.target.selectionStart === q.length && e.target.selectionEnd === q.length;
    if (e.key === "ArrowDown" && n) { e.preventDefault(); setOpen(true); setActive(act + 1 < n ? act + 1 : 0); return; }
    if (e.key === "ArrowUp" && n && listOpen) { e.preventDefault(); setActive(act <= 0 ? n - 1 : act - 1); return; }
    if (e.key === "Enter" && listOpen && act >= 0) { e.preventDefault(); pick(shown[act], "enter"); return; }
    if (ghost && e.key === "Tab" && !e.shiftKey) { pick(top, "tab"); return; }
    if (ghost && e.key === "ArrowRight" && atEnd) { e.preventDefault(); pick(top, "enter"); return; }
    if (e.key === "Escape" && listOpen) { e.preventDefault(); e.stopPropagation(); setOpen(false); return; }
    onKeyDown?.(e);
  };

  /* Groups head the full list; a narrowed list is one ranked run. */
  const sections = [];
  shown.forEach((o, i) => {
    const label = narrowed ? "" : (o.group || "");
    if (!sections.length || sections[sections.length - 1].label !== label) sections.push({ label, items: [] });
    sections[sections.length - 1].items.push([o, i]);
  });
  const row = ([o, i]) => (
    <div key={o.value} id={`${listId}-${i}`} role="option" aria-selected={i === act}
         className={"sgopt" + (i === act ? " on" : "") + (o === current ? " cur" : "")}
         onClick={() => pick(o, "click")} onMouseMove={() => { if (i !== act) setActive(i); }}>
      {render ? render(o, narrowed ? q : "") : <span className="sgmain"><Hl text={o.value} q={narrowed ? q : ""} /></span>}
      {o === current && <Icon n="check" s={13} className="sgtick" />}
    </div>
  );

  return (
    <div className={"sugg" + (lead ? " haslead" : "") + (listOpen ? " open" : "") + (className ? " " + className : "")}>
      {lead && <span className="sglead" aria-hidden="true">{lead}</span>}
      <input ref={input} className={"in" + (inputClassName ? " " + inputClassName : "")} value={q}
             placeholder={placeholder} autoFocus={autoFocus} autoComplete="off" spellCheck={false}
             role="combobox" aria-label={ariaLabel} aria-expanded={listOpen} aria-autocomplete="both"
             aria-controls={listOpen ? listId : undefined}
             aria-activedescendant={listOpen && act >= 0 ? `${listId}-${act}` : undefined}
             onChange={(e) => { onChange(e.target.value); setTyping(true); setOpen(true); setActive(0); }}
             onFocus={() => { setOpen(true); setTyping(false); setActive(-1); }}
             onBlur={(e) => { setOpen(false); setTyping(false); onBlur?.(e); }}
             onKeyDown={key} onPaste={onPaste} />
      {ghost && <div ref={ghostEl} className="sgghost" aria-hidden="true"><span>{q}</span>{ghost}</div>}
      {listOpen && (
        /* Pressing inside the list must not take focus off the box, or the
           box's blur closes the list before the click lands. */
        <div className="sgpop" onMouseDown={(e) => e.preventDefault()}>
          {shown.length > 0 && (
            <div className="sglist" role="listbox" id={listId} aria-label={ariaLabel}>
              {sections.map((s) => (s.label
                ? <div key={s.label} role="group" aria-labelledby={`${listId}-g-${s.label}`}>
                    <div className="sggrp" id={`${listId}-g-${s.label}`}>{s.label}</div>
                    {s.items.map(row)}
                  </div>
                : s.items.map(row)))}
            </div>
          )}
          {narrowed && !shown.length && empty && <div className="sgempty">{empty(q)}</div>}
          {shown.length > 0 && (
            <div className="sgkeys" aria-hidden="true">
              <span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>Enter</kbd> choose</span>
              {ghost && <span><kbd>Tab</kbd> finish the word</span>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/* ---------------- what is being bought ---------------- */

/** The mark for a product: a drop for liquid fuel, a flame for gas, a
    cylinder for gas sold in cylinders, a plain sheet for anything else. */
export function productIcon(name) {
  const s = String(name || "");
  if (/cylinder/i.test(s)) return "cylinder";
  if (/\b(ago|diesel|petrol|pms|kerosene|dpk|fuel)\b/i.test(s)) return "drop";
  if (/\b(lpg|gas)\b/i.test(s)) return "flame";
  return "tender";
}

const PRODUCT_OPTIONS = PRODUCTS.map(([value, unit, words]) => ({ value, unit, words, icon: productIcon(value) }));

/** The product on the list a description names, or undefined. */
export const productFor = (desc) => PRODUCT_OPTIONS.find((o) => norm(o.value) === norm(desc));

function ProductTile({ icon, s = 14 }) {
  return <span className={"ptile pt-" + icon}><Icon n={icon} s={s} /></span>;
}

/** A line's description: suggests the products on the list as it is typed.
    Something off the list still goes through as typed. `onPick(product)` gets
    the product, so the caller can fill the unit in with it. */
export function ProductInput({ value, onChange, onPick, ...rest }) {
  const hit = productFor(value);
  return (
    <Suggest value={value} onChange={onChange} onPick={onPick} options={PRODUCT_OPTIONS} className="sgprod"
             lead={hit ? <ProductTile icon={hit.icon} s={12} /> : null}
             empty={(q) => <>Not one of the usual items. <b>{q}</b> goes to vendors as you typed it.</>}
             render={(o, q) => (
               <>
                 <ProductTile icon={o.icon} s={15} />
                 <span className="sgmain"><Hl text={o.value} q={q} /></span>
                 <span className="sgunit">per {o.unit}</span>
               </>
             )} {...rest} />
  );
}

/* The company's own sites, from ENG-Analytics: kitchens and head office
   first, then stores by state. `words` carry the state, city, store short
   name and address, so "Lagos", "Lekki" or a street finds the site. */
const SITE_OPTIONS = DELIVERY_SITES.map((x) => ({ value: x.name, group: x.group, words: x.words,
                                                 hint: x.kind === "Store" ? x.state : x.kind }));
const SITE_HINT = Object.fromEntries(SITE_OPTIONS.map((o) => [o.value, o.hint]));

/** Where a line is delivered. A pin chip once chosen; until then a quiet
    "add" button. Picking types ahead over the company's sites (stores, the
    commissaries, the head office), with the places already on this tender
    (`used`) at the top, since most lines go to the same few.
    `onChange("")` clears it. */
export function LocationPick({ value, onChange, used = [], ariaLabel = "Delivery location" }) {
  const [editing, setEditing] = useState(false);
  const [q, setQ] = useState("");
  const [pop, setPop] = useState(false);
  const done = useRef(false);
  const chip = useRef(null);
  const refocus = useRef(false);
  const first = useRef(true);

  /* The pin drops in whenever a place lands on the line: picked here, or
     filled in from another line. Not on first showing, or a draft with
     forty lines would bounce all forty open. */
  useEffect(() => {
    if (first.current) { first.current = false; return undefined; }
    if (!value) return undefined;
    setPop(true);
    const t = setTimeout(() => setPop(false), 900);
    return () => clearTimeout(t);
  }, [value]);
  useEffect(() => {
    if (!editing && refocus.current) { refocus.current = false; chip.current?.focus(); }
  });

  const start = () => { done.current = false; setQ(""); setEditing(true); };
  const take = (v, how) => {
    done.current = true;
    refocus.current = how !== "tab";
    setEditing(false);
    if (v !== value) onChange(v);
  };

  if (editing) {
    const near = [...new Set(used.filter((u) => u && u !== value))];
    const opts = [...near.map((v) => ({ value: v, group: "On this tender", hint: SITE_HINT[v] || "" })),
                  ...SITE_OPTIONS.filter((o) => !near.includes(o.value))];
    return (
      <Suggest value={q} onChange={setQ} options={opts} autoFocus className="sgloc" inputClassName="locin"
               placeholder="Type a store, kitchen or area" ariaLabel={ariaLabel}
               lead={<Icon n="pin" s={13} />}
               render={(o, hq) => (
                 <>
                   <span className="sgmain"><Hl text={o.value} q={hq} /></span>
                   {o.hint ? <span className="sgunit">{o.hint}</span> : null}
                 </>
               )}
               empty={(t) => <>No site called <b>{t}</b>. Choose a store, a commissary or the head office.</>}
               onPick={(o, how) => take(o.value, how)}
               onKeyDown={(e) => {
                 if (e.key === "Escape") { e.preventDefault(); done.current = true; refocus.current = true; setEditing(false); }
                 if (e.key === "Enter") e.preventDefault();
               }}
               onBlur={() => {
                 if (done.current) return;
                 /* Leaving with a few letters typed takes the best match:
                    "abu" and Tab is Abuja. Leaving with nothing keeps what
                    was there. */
                 const hit = q.trim() ? rankMatches(opts, q)[0] : null;
                 if (hit) take(hit.value, "tab"); else { done.current = true; setEditing(false); }
               }} />
    );
  }
  if (!value) {
    return (
      <button ref={chip} type="button" className="locchip add" onClick={start} aria-label={"Add " + ariaLabel.toLowerCase()}>
        <Icon n="pin" s={13} />Add delivery location
      </button>
    );
  }
  return (
    <span className={"locchip on" + (pop ? " pop" : "")}>
      <button ref={chip} type="button" className="locbody" onClick={start} aria-label={`${ariaLabel}: ${value}. Change it`}>
        <span className="locpin"><Icon n="pin" s={13} /></span><span className="locname">{value}</span>
      </button>
      <button type="button" className="locx" onClick={() => onChange("")} aria-label={"Remove " + ariaLabel.toLowerCase()}>
        <Icon n="close" s={10} />
      </button>
    </span>
  );
}

/** A line as a sentence names it: "AGO (Diesel) · Lagos". The same product
    can be on several lines, one per place, so the description alone does not
    say which line. Mirrors util.line_name. */
export const lineName = (l) => (l.location ? `${l.desc} · ${l.location}` : l.desc);

/** A line where a table names it: the product's mark, the description, and
    the delivery location as a small pin. */
export function LineLabel({ line, code = false }) {
  const p = productFor(line.desc);
  return (
    <span className="linelbl">
      {p && <ProductTile icon={p.icon} s={11} />}
      <span>{line.desc}{code && line.itemCode ? <span className="mono faint"> · {line.itemCode}</span> : null}</span>
      {line.location && <span className="locmini"><Icon n="pin" s={11} />{line.location}</span>}
    </span>
  );
}

export const FIELDS_CSS = `
/* ---- typing with suggestions ---- */
.sugg{position:relative;min-width:0;width:100%}
.sugg>.in{position:relative;z-index:1;background-clip:padding-box}
/* !important: the studio layout sets field padding through a selector this
   cannot outrank, and the mark must never sit on the text. */
.sugg.haslead>.in{padding-left:34px !important}
.sglead{position:absolute;z-index:2;left:7px;top:50%;transform:translateY(-50%);display:inline-flex;
  pointer-events:none;color:var(--muted)}
/* The finishing text: the box is see-through over it, so it shows after the
   caret in the box's own type. */
.sgghost{position:absolute;inset:0;z-index:2;display:flex;align-items:center;pointer-events:none;
  border-style:solid;border-color:transparent;white-space:pre;overflow:hidden;color:var(--faint)}
.sgghost>span{color:transparent}
.sgpop{position:absolute;z-index:40;top:calc(100% + 6px);left:0;min-width:100%;width:max-content;
  max-width:min(440px,calc(100vw - 32px));background:var(--card);border:1px solid var(--line2);
  border-radius:12px;box-shadow:var(--sh-3,0 14px 34px rgba(0,0,0,.18));padding:6px;
  animation:sg-in 160ms cubic-bezier(.16,1,.3,1)}
@keyframes sg-in{from{opacity:0;transform:translateY(-4px) scale(.985)}to{opacity:1;transform:none}}
.sglist{max-height:262px;overflow-y:auto;overscroll-behavior:contain}
.sggrp{font-size:10.5px;font-weight:600;color:var(--faint);padding:8px 9px 4px}
.sgopt{display:flex;align-items:center;gap:10px;padding:7px 9px;border-radius:8px;cursor:pointer;
  font-size:13px;color:var(--ink);transition:background 90ms ease}
.sgopt.on{background:var(--sunk)}
.sgopt.cur{font-weight:600}
.sgmain{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sgmain mark{background:none;color:var(--brand);font-weight:700}
.sgtick{color:var(--green);margin-left:auto}
.sgunit{font-family:var(--font-mono);font-size:10.5px;color:var(--muted);padding:2px 7px;
  border:1px solid var(--line);border-radius:99px;white-space:nowrap}
.sgempty{font-size:12.5px;color:var(--muted);padding:8px 9px;line-height:1.45;max-width:320px;white-space:normal}
.sgkeys{display:flex;gap:12px;flex-wrap:wrap;padding:7px 9px 3px;margin-top:4px;border-top:1px solid var(--hair,var(--line));
  font-size:10.5px;color:var(--faint)}
.sgkeys kbd{font:inherit;font-family:var(--font-mono);font-size:10px;padding:0 4px;margin-right:2px;
  border:1px solid var(--line);border-bottom-width:2px;border-radius:4px;color:var(--muted);background:var(--card)}
@media(hover:none){.sgkeys{display:none}}

/* product marks: fuel in brass, gas in wax red, cylinders in the brand colour */
.ptile{display:inline-flex;align-items:center;justify-content:center;flex:0 0 auto;width:26px;height:26px;
  border-radius:7px;background:var(--sunk);color:var(--muted)}
.sglead .ptile{width:21px;height:21px;border-radius:6px}
.ptile.pt-drop{background:var(--brass-tint);color:var(--brass)}
.ptile.pt-flame{background:var(--wax-tint);color:var(--wax)}
.ptile.pt-cylinder{background:var(--brand-tint);color:var(--brand)}

/* ---- delivery location ---- */
.locchip{display:inline-flex;align-items:center;gap:6px;max-width:100%;min-height:28px;border-radius:99px;
  font:inherit;font-size:12px;line-height:1}
.locchip.add{padding:5px 11px 5px 9px;border:1px dashed var(--line2);background:transparent;color:var(--muted);
  cursor:pointer;transition:color var(--t) var(--ease),border-color var(--t) var(--ease),background var(--t) var(--ease)}
.locchip.add:hover,.locchip.add:focus-visible{color:var(--brand);border-color:var(--brand);border-style:solid;
  background:var(--brand-tint)}
.locchip.on{padding:0 3px 0 0;border:1px solid color-mix(in srgb,var(--brand) 38%,var(--line));
  background:var(--brand-tint);color:var(--ink);box-shadow:0 1px 0 rgba(0,0,0,.03)}
.locbody{display:inline-flex;align-items:center;gap:6px;min-width:0;padding:4px 4px 4px 4px;border:0;background:none;
  font:inherit;font-weight:600;color:inherit;cursor:pointer;border-radius:99px}
.locpin{display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;border-radius:50%;
  background:var(--brand);color:var(--on-brand,#fff)}
.locname{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.locx{display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;border:0;border-radius:50%;
  background:transparent;color:var(--muted);cursor:pointer}
.locx:hover{background:color-mix(in srgb,var(--wax) 14%,transparent);color:var(--wax)}
.locchip.on.pop{animation:loc-pop 420ms cubic-bezier(.34,1.56,.64,1)}
.locchip.on.pop .locpin{animation:loc-drop 520ms cubic-bezier(.34,1.56,.64,1)}
.locchip.on.pop::after{content:"";position:absolute;inset:-3px;border-radius:99px;pointer-events:none;
  border:2px solid var(--brand);animation:loc-ring 700ms ease-out forwards}
.locchip.on{position:relative}
@keyframes loc-pop{0%{transform:scale(.7);opacity:0}100%{transform:none;opacity:1}}
@keyframes loc-drop{0%{transform:translateY(-9px);opacity:0}55%{transform:translateY(1px);opacity:1}100%{transform:none}}
@keyframes loc-ring{0%{opacity:.55;transform:scale(.96)}100%{opacity:0;transform:scale(1.12)}}
.sgloc{max-width:250px}
.sgloc>.in.locin{min-height:0;padding-top:5px !important;padding-bottom:5px !important;border-radius:99px;font-size:12.5px}

/* a line named in a table */
.linelbl{display:inline-flex;align-items:center;gap:7px;flex-wrap:wrap;min-width:0}
.linelbl .ptile{width:20px;height:20px;border-radius:5px}
/* brand mixed toward the text colour: readable on the tint in both themes */
.locmini{display:inline-flex;align-items:center;gap:3px;font-size:11.5px;font-weight:550;color:color-mix(in srgb,var(--brand) 62%,var(--ink));
  padding:1px 7px 1px 5px;border-radius:99px;background:var(--brand-tint);white-space:nowrap}
@media(prefers-reduced-motion:reduce){
  .sgpop,.locchip.on.pop,.locchip.on.pop .locpin{animation:none}
  .locchip.on.pop::after{display:none}
}
`;

/* ---------------- the company profile ---------------- */

export function IndustrySelect(props) {
  return <Choice options={INDUSTRIES} placeholder="Not stated" {...props} />;
}

export function CurrencySelect(props) {
  return <Choice options={CURRENCIES} placeholder="Choose a currency" {...props} />;
}

export function CountrySelect(props) {
  return <Choice options={COUNTRIES.map((c) => c[0])} placeholder="Not stated" {...props} />;
}

/** A Nigerian state from the list; anywhere else has no list to offer, so
    the state or region is typed. */
export function StateField({ country, id, value, onChange, ...rest }) {
  if (country && country !== "Nigeria") {
    return <input id={id} className="in" value={value || ""} onChange={(e) => onChange(e.target.value)} {...rest} />;
  }
  return <Choice id={id} options={NIGERIAN_STATES} value={value} onChange={onChange}
                 placeholder="Not stated" {...rest} />;
}

export function TimezoneSelect(props) {
  return <Choice options={TIMEZONES} placeholder="Choose a time zone" {...props} />;
}

/** The month the financial year starts in, stored "01-MM". */
export function FiscalStartSelect(props) {
  return <Choice options={FY_STARTS} placeholder="Choose a month" {...props} />;
}

const THIS_YEAR = new Date().getFullYear();
const YEARS = Array.from({ length: THIS_YEAR - 1899 }, (_, i) => String(THIS_YEAR - i));

export function YearSelect(props) {
  return <Choice options={YEARS} placeholder="Not stated" {...props} />;
}

/* ---------------- typed values with a fixed shape ---------------- */

/* Keeps a two-part field's own state in step with `value`: what this field
   last sent is ignored, anything else (a form reset, a record loaded) is
   parsed afresh. */
function useParsed(value, parse) {
  const sent = useRef(value);
  const [parts, setParts] = useState(() => parse(value));
  useEffect(() => {
    if (value !== sent.current) { sent.current = value; setParts(parse(value)); }
  }, [value]);
  return [parts, setParts, sent];
}

const parsePhone = (value) => {
  const p = splitPhone(value);
  // An old record typed before this keeps its text until somebody edits it.
  return p ? { iso: p.iso, num: groupNational(p.national) } : { iso: "NG", num: value || "" };
};

/** A phone number: the country's dialling code from a list, then the number.
    Sends the stored shape, +2348031234567; nothing else reaches the server. */
export function PhoneInput({ id, value, onChange, disabled }) {
  const [parts, setParts, sent] = useParsed(value, parsePhone);
  const [touched, setTouched] = useState(false);
  const send = (next) => {
    setParts(next);
    setTouched(true);
    const v = joinPhone(next.iso, next.num);
    sent.current = v;
    onChange(v);
  };
  const problem = touched ? phoneProblem(value) : "";
  return (
    <>
      <div className="pairin">
        <Choice options={COUNTRIES.map(([name, iso, dial]) => [iso, `+${dial} ${name}`])}
                value={parts.iso} required ariaLabel="Country code" disabled={disabled}
                onChange={(iso) => send({ ...parts, iso })} />
        <input id={id} className="in" type="tel" inputMode="tel" autoComplete="tel-national"
               placeholder={parts.iso === "NG" ? "0803 123 4567" : "Number"} disabled={disabled}
               value={parts.num} onChange={(e) => send({ ...parts, num: e.target.value.replace(/[^\d\s-]/g, "") })} />
      </div>
      {problem && <div className="hint fieldwarn">{problem}</div>}
    </>
  );
}

const parseRc = (value) => {
  const m = /^(RC|BN|IT)?\s*[-:.#]?\s*(\d*)$/i.exec(String(value || "").trim());
  return m ? { pre: (m[1] || "RC").toUpperCase(), num: m[2] } : { pre: "RC", num: value || "" };
};

/** A CAC registration number: RC for a company, BN for a business name, IT
    for incorporated trustees, then the digits. Stored "RC 1234567". */
export function RcNumberInput({ id, value, onChange }) {
  const [parts, setParts, sent] = useParsed(value, parseRc);
  const send = (next) => {
    setParts(next);
    const v = next.num ? `${next.pre} ${next.num}` : "";
    sent.current = v;
    onChange(v);
  };
  return (
    <div className="pairin">
      <Choice className="rcpre" options={[["RC", "RC"], ["BN", "BN"], ["IT", "IT"]]} value={parts.pre}
              required ariaLabel="Register" onChange={(pre) => send({ ...parts, pre })} />
      <input id={id} className="in mono" inputMode="numeric" placeholder="1234567" value={parts.num}
             onChange={(e) => send({ ...parts, num: e.target.value.replace(/\D/g, "").slice(0, 8) })} />
    </div>
  );
}
