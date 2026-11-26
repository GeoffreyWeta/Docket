export const PORTAL_CSS = `
.cofield{border:0;padding:0;margin:14px 0 4px;min-width:0}
.cofield>legend{padding:0;margin-bottom:2px}
.portaltabs{margin-bottom:16px;overflow-x:auto;max-width:100%}
.portaltabs button{white-space:nowrap}
/* An expiry that has passed, or is about to, stops being a quiet grey note.
   It is the commonest way a vendor loses a prequalification they had. */
.docwarn{color:var(--wax);font-weight:600}

/* ---- the bid card's head: the draft's state, then what is left ---- */
.bidchead{flex-wrap:wrap;row-gap:6px}
.draftsave{margin-left:auto;display:inline-flex;align-items:center;gap:5px;font-size:11.5px;color:var(--faint)}
.draftsave .ic{color:var(--green);margin:0}
.draftsave.bad,.draftsave.bad .ic{color:var(--wax)}
.bidpill{display:inline-flex;align-items:center;gap:5px;font-size:11.5px;font-weight:600;padding:3px 10px;
  border-radius:99px;background:var(--brass-tint);color:var(--gold-ink,var(--ink));
  border:1px solid var(--chip-warn-line,var(--line));white-space:nowrap}
.bidpill .ic{margin:0}
.bidpill.ok{background:var(--green-tint);color:var(--green);border-color:var(--chip-ok-line,var(--green-2))}

/* ---- the price sheet ----
   One card per line. On a phone: the line, then the rate beside what the
   line comes to, then all / part / none. From 560px of room the rate and the
   total sit on the line's own row and the number runs down the left. */
.bidtop{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.bidprog{margin-left:auto;position:relative;display:inline-flex;align-items:center;font-size:11.5px;font-weight:600;
  color:var(--muted);padding:3px 10px;border-radius:99px;background:var(--sunk);overflow:hidden;isolation:isolate;
  border:1px solid var(--line)}
.bidprog i{position:absolute;inset:0 auto 0 0;z-index:-1;background:var(--brand-tint);
  transition:width 420ms cubic-bezier(.16,1,.3,1)}
.bidprog.ok{color:var(--green);border-color:var(--chip-ok-line,var(--green-2))}
.bidprog.ok i{background:var(--green-tint)}
.bidlines{display:flex;flex-direction:column;gap:10px;container-type:inline-size}
.bidline{display:grid;grid-template-columns:30px minmax(0,1fr) auto;
  grid-template-areas:"n desc desc" "rate rate tot" "sup sup sup";
  gap:10px 12px;align-items:center;padding:12px 14px;border:1px solid var(--line);border-radius:12px;
  background:var(--card);transition:border-color var(--t) var(--ease),background var(--t) var(--ease)}
.bidline:focus-within{border-color:color-mix(in srgb,var(--brand) 45%,var(--line))}
.bidline.done{border-color:color-mix(in srgb,var(--green-2) 55%,var(--line))}
/* not supplied: set back, but in readable colours rather than faded out */
.bidline.off{background:var(--sunk);border-color:var(--line)}
.bidline.off .biddesc,.bidline.off .bidtot .money{color:var(--muted)}
.bidline.bad{border-color:var(--wax)}
.bidn{grid-area:n;align-self:start;width:26px;height:26px;border-radius:50%;display:inline-flex;align-items:center;
  justify-content:center;font-family:var(--font-mono);font-size:11.5px;font-weight:600;color:var(--muted);
  background:var(--sunk);border:1px solid var(--line);transition:background var(--t) var(--ease),color var(--t) var(--ease)}
.bidn .ic{margin:0}
.bidline.done:not(.off) .bidn{background:var(--green);border-color:var(--green);color:var(--card);animation:dk-press 380ms ease}
.biddesc{grid-area:desc;display:flex;flex-direction:column;gap:3px;min-width:0;font-size:14px;font-weight:550;line-height:1.3}
.bidask{font-size:11.5px;color:var(--muted);font-weight:400}
/* the rate: naira in front, the unit behind, the figure in between */
.moneyin{grid-area:rate;display:flex;align-items:center;min-width:0;border:1px solid var(--field-bd);
  border-radius:var(--field-r);background:var(--field-bg);box-shadow:var(--field-shadow);
  transition:border-color var(--t) var(--ease),box-shadow var(--t) var(--ease)}
.moneyin:focus-within{border-color:var(--brand);box-shadow:0 0 0 3px var(--brand-ring)}
.moneyin .in{flex:1;min-width:0;border:0 !important;box-shadow:none !important;background:transparent !important;
  padding-left:6px !important;padding-right:6px !important;font-family:var(--font-mono);font-size:14px;font-weight:600;
  text-align:left}
.moneyin .cur{padding-left:12px;color:var(--muted);font-weight:600}
.moneyin .per{padding-right:12px;color:var(--muted);font-size:12px;white-space:nowrap}
.moneyin.dis{background:var(--sunk);box-shadow:none}
.bidline.bad .moneyin:has(input[aria-invalid="true"]){border-color:var(--wax)}
.bidtot{grid-area:tot;display:flex;flex-direction:column;align-items:flex-end;gap:2px;text-align:right;min-width:0}
.bidtot .money{font-size:15px;font-weight:650;white-space:nowrap}
.bidline:not(.done) .bidtot .money{color:var(--faint);font-weight:500}
.bidcalc{font-family:var(--font-mono);font-size:10.5px;color:var(--faint);white-space:nowrap}
/* all / part / none, as one control rather than a box that meant "all" when empty */
.bidsupply{grid-area:sup;display:flex;align-items:center;gap:10px;flex-wrap:wrap;min-width:0}
.segs{display:inline-flex;max-width:100%;padding:2px;border-radius:9px;background:var(--sunk);border:1px solid var(--line)}
.seg{position:relative;display:inline-flex;align-items:center;padding:5px 11px;border-radius:7px;font-size:12px;
  color:var(--muted);cursor:pointer;white-space:nowrap;transition:background var(--t) var(--ease),color var(--t) var(--ease)}
.seg input{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:pointer}
.seg:hover{color:var(--ink)}
.seg.on{background:var(--card);color:var(--ink);font-weight:600;box-shadow:0 1px 2px rgba(0,0,0,.08),0 0 0 1px var(--line)}
.seg:has(input:focus-visible){outline:2px solid var(--brand);outline-offset:1px}
.bidline.off .seg.on{color:var(--wax)}
.bidpart{display:inline-flex;align-items:center;gap:8px;font-size:12.5px;animation:dk-in 200ms ease}
.bidpart .in{width:120px;font-family:var(--font-mono);text-align:right}
.bidhelp{grid-column:1 / -1;display:flex;gap:6px;align-items:center;font-size:12px;color:var(--wax)}
.bidhelp .ic{margin:0;flex:0 0 auto}
@container (min-width:560px){
  .bidline{grid-template-columns:30px minmax(0,1fr) minmax(170px,230px) minmax(120px,auto);
    grid-template-areas:"n desc rate tot" ". sup sup sup";row-gap:10px}
  .bidn{align-self:center}
  .bidhelp{grid-column:2 / -1}
}
/* the total, where the eye ends up */
.bidsum{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-top:12px;
  padding:14px 16px;border-radius:12px;background:var(--sunk);border:1px solid var(--line);
  transition:background var(--t) var(--ease),border-color var(--t) var(--ease)}
.bidsum.on{background:var(--brand-tint);border-color:color-mix(in srgb,var(--brand) 30%,var(--line))}
.bidsuml{font-size:12.5px;font-weight:650;color:var(--ink)}
.bidsums{font-size:11.5px;color:var(--muted);margin-top:2px}
.bidsum.on .bidsums{color:color-mix(in srgb,var(--muted) 55%,var(--ink))}
.bidsumv{font-size:22px;font-weight:700;letter-spacing:-.01em;white-space:nowrap}
/* ---- where an open-tender bid stands, line by line ---- */
.rankchip{display:inline-flex;align-items:center;gap:4px;align-self:flex-start;font-size:11px;font-weight:600;
  padding:2px 8px;border-radius:99px;white-space:nowrap;background:var(--brass-tint);color:var(--gold-ink,var(--ink));
  border:1px solid var(--chip-warn-line,var(--line))}
.rankchip.best{background:var(--green-tint);color:var(--green);border-color:var(--chip-ok-line,var(--green-2))}
.rankchip .ic{margin:0}
.standtop{display:flex;align-items:center;gap:16px;flex-wrap:wrap}
.standpos{font-size:34px;font-weight:700;line-height:1;color:var(--gold-ink,var(--ink))}
.standpos.best{color:var(--green)}
.standlines{margin-top:14px;padding-top:12px;border-top:1px solid var(--line)}
.standhead{font-size:11.5px;font-weight:600;color:var(--muted);margin-bottom:4px}
.standline{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:6px 12px;align-items:center;
  padding:8px 0;border-bottom:1px dashed var(--line);font-size:13px}
.standline:last-child{border-bottom:0}
.standline .rankchip{align-self:center}
.standrate{font-size:12.5px;color:var(--muted);white-space:nowrap}
@media(max-width:420px){
  .standline{grid-template-columns:minmax(0,1fr) auto}
  .standline .standrate{grid-column:1;grid-row:2}
  .standline .rankchip{grid-column:2;grid-row:1 / span 2}
}
@media(prefers-reduced-motion:reduce){
  .bidline.done:not(.off) .bidn,.bidpart{animation:none}
  .bidprog i{transition:none}
}
`;
