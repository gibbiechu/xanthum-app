#!/usr/bin/env python3
"""
XANTHUM web UI — the single-page app shell served by server.py.

This is a *persistent* app you open whenever you like at http://localhost:8777
— not a file that pops up once at the end of a terminal run. Everything is
driven by buttons and fetch() calls against server.py's JSON API:

  Dashboard   live portfolio, per-position deep dives, morning scan on demand
  Research    search any ticker → full bull/bear debate + news + levels
  Gold        Kronos deep chart mathematical analysis (gold / crypto)

Nothing here can place an order. Every action is read/analyse only.
"""

PAGE = r"""<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<link rel="manifest" href="/manifest.webmanifest"><meta name="theme-color" content="#0a0c10">
<meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="XANTHUM"><meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<link rel="apple-touch-icon" href="/icon-192.png">
<script>if('serviceWorker' in navigator){navigator.serviceWorker.register('/sw.js').catch(function(){});}</script>
<script>/* 2026-10-31 battery + data: every polling timer (portfolio 30s, quotes 2s, alerts 20s, paper 8s…) pauses while the
   app/tab is in the background, and the important ones refresh once the moment you come back (Moomoo-style). */
(function(){var si=window.setInterval;window.setInterval=function(fn,ms){var a=[].slice.call(arguments,2);
 if(typeof fn!=='function'||!(ms>=1000))return si.apply(window,arguments);
 return si(function(){if(document.hidden)return;fn.apply(null,a);},ms);};
 document.addEventListener('visibilitychange',function(){if(document.hidden)return;
  ['tickQuotes','loadPortfolio','nload','loadHoldVerdicts'].forEach(function(n){try{if(typeof window[n]==='function')window[n]();}catch(e){}});
  try{if(typeof ptTabActive!=='undefined'&&ptTabActive&&typeof loadPaperTrades==='function')loadPaperTrades(true);}catch(e){}});
})();</script>
<title>XANTHUM — AI Investment Terminal</title>
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&display=swap');
/* Reskinned from the old cyan/magenta hacker-terminal look to a clean,
   professional dark + lime palette (matches the reference dashboards the
   user sent). --cyn/--mag/--vio names are kept as-is throughout the file
   to avoid a giant find/replace of every class that references them — only
   the VALUES change here, all pointed at one cohesive lime-accent family
   instead of three unrelated neon hues. */
/* Third pass: off the blue/purple gradient entirely, onto sharp-edged
   monochrome — black/white/grey, no rounded "AI dashboard" softness, no
   gradient fills. --cyn/--mag/--vio names stay (still referenced
   everywhere) but now resolve to white/light-grey/mid-grey instead of a
   color family — the only color left anywhere is green/red for actual
   gains and losses, exactly like the reference mark. */
:root{--bg:#000000;--panel:#0b0b0c;--panel2:#131315;--line:#2a2a2e;--txt:#f5f5f7;--mut:#84848c;
--grn:#22d3a8;--red:#f0475e;--amb:#e0b400;--cyn:#ffffff;--mag:#c9c9d0;--vio:#8b8b94;
--grad:linear-gradient(135deg,var(--cyn),var(--mag))}
[data-theme="light"]{--bg:#fafafa;--panel:#ffffff;--panel2:#f0f0f1;--line:#dcdce0;--txt:#111113;--mut:#6a6a72;
--grn:#0e9e79;--red:#c81e3a;--amb:#8a6a00;--cyn:#111113;--mag:#3f3f46;--vio:#6a6a72;
--grad:linear-gradient(135deg,var(--cyn),var(--mag))}
[data-theme="light"] .panel{border-color:rgba(0,0,0,.08)}
.themeBtn{cursor:pointer;padding:5px 11px;border:1px solid var(--line);border-radius:2px;background:var(--panel2);
color:var(--txt);font-family:inherit;font-size:11px;margin-right:10px}
.themeBtn:hover{border-color:var(--mag)}
#scanCustomFields{display:flex}
#scanCustomFields.hidden{display:none}
#histCustomRange{display:flex;position:relative}
#histCustomRange.hidden{display:none}
#ptCustomRange{display:flex;position:relative}
#ptCustomRange.hidden{display:none}
.ptcols{display:grid;grid-template-columns:1fr 1fr;gap:16px}
/* calendar range picker (Paper Trade / History) */
.calbtn{cursor:pointer;padding:7px 13px;border:1px solid var(--line);border-radius:2px;background:var(--panel2);
color:var(--txt);font-family:inherit;font-size:12px;font-weight:600;display:inline-flex;align-items:center;gap:7px}
.calbtn:hover{border-color:var(--cyn)}
.calpop{position:absolute;top:calc(100% + 8px);left:0;z-index:80;background:var(--panel);border:1px solid var(--line);
border-radius:2px;padding:16px;box-shadow:0 10px 34px rgba(0,0,0,.35);display:flex;gap:20px;flex-wrap:wrap}
.calpop.hidden{display:none}
.calmonth{width:222px}
.calhead{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px}
.calhead b{font-size:12.5px;font-weight:700;color:var(--txt)}
.calnav{cursor:pointer;color:var(--mut);padding:2px 7px;border-radius:2px;font-size:13px;user-select:none}
.calnav:hover{color:var(--txt);background:var(--panel2)}
.calgrid{display:grid;grid-template-columns:repeat(7,1fr);gap:2px}
.caldow{font-size:10.5px;color:var(--mut);text-align:center;padding:3px 0;font-weight:700;letter-spacing:.03em}
.calday{font-size:11.5px;text-align:center;padding:6px 0;border-radius:2px;cursor:pointer;color:var(--txt);user-select:none}
.calday:hover{background:var(--panel2)}
.calday.out{color:var(--mut);opacity:.35}
.calday.sel{background:var(--cyn);color:#0a0b09;font-weight:800}
.calday.inrange{background:rgba(255,255,255,.16)}
.calday.disabled{opacity:.25;cursor:not-allowed;pointer-events:none}
.calfoot{width:100%;display:flex;align-items:center;justify-content:space-between;margin-top:4px;
border-top:1px solid var(--line);padding-top:12px}
.calpresets{display:flex;gap:6px;flex-wrap:wrap}
.calpreset{cursor:pointer;font-size:11px;padding:5px 10px;border-radius:2px;border:1px solid var(--line);
color:var(--mut);background:transparent}
.calpreset:hover{color:var(--txt);border-color:var(--cyn)}
@media (max-width:900px){.ptcols{grid-template-columns:1fr}}
*{box-sizing:border-box}
::-webkit-scrollbar{width:7px;height:7px}::-webkit-scrollbar-track{background:var(--bg)}
::-webkit-scrollbar-thumb{background:var(--line);border-radius:4px}
body{margin:0;background:var(--bg);color:var(--txt);font-family:'Inter',ui-sans-serif,-apple-system,'Segoe UI',sans-serif;
font-size:13px}
.wrap{padding:0 22px 70px;max-width:1640px;margin:0 auto}
a{color:var(--cyn)}
/* nav */
/* app shell — sidebar (left) + main column (topbar + content) */
.appshell{display:flex;align-items:flex-start;min-height:100vh}
.sidebar{position:sticky;top:0;height:100vh;width:216px;flex-shrink:0;background:var(--bg);
border-right:1px solid rgba(255,255,255,.055);display:flex;flex-direction:column;gap:22px;padding:20px 14px;overflow-y:auto}
.main{flex:1;min-width:0}
.topbar{position:sticky;top:0;z-index:60;background:rgba(0,0,0,.94);backdrop-filter:blur(11px);
border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:flex-end;gap:14px;
padding:13px 22px}
[data-theme="light"] .topbar{background:rgba(247,248,243,.94)}
.brand{display:flex;align-items:center;padding:4px 6px 4px 2px}
.brand svg{display:block}
.navtabs{display:flex;flex-direction:column;gap:3px;background:transparent;border:none;border-radius:0;padding:0}
.navtab{padding:9px 12px;border-radius:2px;border-left:2px solid transparent;color:var(--mut);cursor:pointer;
font-size:13px;font-weight:600;letter-spacing:0;text-transform:none;transition:.15s;user-select:none}
.navtab:hover{color:var(--txt);background:rgba(255,255,255,.04)}
.navtab.on{background:rgba(255,255,255,.06);border-left-color:var(--cyn);color:var(--txt)}
.navsp{flex:1}
.navgrp{font-size:10.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--mut);opacity:.9;font-weight:700;
padding:14px 12px 5px}
.navgrp:first-child{padding-top:2px}
@media(max-width:900px){.navgrp{display:none}}
.hzbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.mxseg{display:inline-flex;border:1px solid var(--line);border-radius:6px;overflow:hidden;flex-wrap:wrap}
.mxseg button{background:transparent;border:0;color:var(--mut);padding:7px 13px;font-size:12px;cursor:pointer;font-weight:600}
.mxseg button.on{background:var(--panel2);color:var(--txt)}
body[data-hz="short"] .hz-long, body[data-hz="long"] .hz-short{display:none!important}


/* 2026-10-25 XANTHUM app: quick search + notification bell + inbox drawer + toasts */
.qsWrap{position:relative;margin-right:auto;flex:0 1 380px}
#qsBox{width:100%;box-sizing:border-box;background:rgba(255,255,255,.05);border:1px solid var(--line);border-radius:9px;color:var(--txt);padding:8px 12px;font:inherit;font-size:13px}
#qsBox:focus{outline:none;border-color:var(--cyn)}
.qsSug{position:absolute;left:0;right:0;top:calc(100% + 4px);background:var(--panel,#0d0f12);border:1px solid var(--line);border-radius:10px;padding:4px;z-index:90;max-height:320px;overflow:auto;box-shadow:0 8px 24px rgba(0,0,0,.45)}
.qsOpt{padding:7px 9px;border-radius:7px;cursor:pointer;font-size:13px}.qsOpt:hover,.qsOpt.on{background:rgba(128,128,128,.14)}
.bellBtn{position:relative;background:none;border:0;color:var(--mut);cursor:pointer;padding:6px;border-radius:8px;line-height:0}
.bellBtn:hover{color:var(--txt);background:rgba(255,255,255,.06)}
.bellN{position:absolute;top:0;right:0;min-width:16px;height:16px;border-radius:8px;background:#e5484d;color:#fff;font-size:10px;font-weight:700;line-height:16px;text-align:center;padding:0 4px;box-sizing:border-box}
#inbox{position:fixed;top:0;right:0;bottom:0;width:min(420px,100vw);background:var(--panel,#0d0f12);border-left:1px solid var(--line);z-index:120;display:flex;flex-direction:column;transform:translateX(105%);transition:transform .22s ease;box-shadow:-12px 0 32px rgba(0,0,0,.4)}
#inbox.open{transform:none}
.ibHead{display:flex;align-items:center;gap:8px;padding:14px 16px;border-bottom:1px solid var(--line)}
.ibHead b{font-size:15px;margin-right:auto}
.ibHead button,.ibPush button{background:rgba(255,255,255,.06);border:1px solid var(--line);color:var(--txt);border-radius:7px;padding:5px 9px;font:inherit;font-size:12px;cursor:pointer}
.ibPush{padding:10px 16px;border-bottom:1px solid var(--line);font-size:12px;color:var(--mut);display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.ibF{display:flex;gap:4px;padding:8px 16px;flex-wrap:wrap;border-bottom:1px solid var(--line)}
.ibF span{font-size:11px;padding:3px 8px;border-radius:12px;border:1px solid var(--line);cursor:pointer;color:var(--mut)}.ibF span.on{color:var(--txt);border-color:var(--cyn)}
#ibList{overflow:auto;flex:1;padding:6px 10px 30px}
.ibItem{padding:10px 8px;border-bottom:1px solid var(--line);cursor:pointer;border-radius:6px}
.ibItem:hover{background:rgba(128,128,128,.07)}.ibItem.unread .ibT::before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:#e5484d;margin-right:6px;vertical-align:1px}
.ibMeta{font-size:11px;color:var(--mut);margin-bottom:3px}.ibT{font-weight:600;font-size:13px}.ibB{font-size:12px;color:var(--mut);margin-top:3px}
.ibFull{white-space:pre-wrap;font-size:12px;margin-top:8px;color:var(--txt);display:none;line-height:1.45}.ibItem.x .ibFull{display:block}
.ibAct{display:none;gap:6px;margin-top:8px;flex-wrap:wrap}.ibItem.x .ibAct{display:flex}
.ibAct a,.ibAct button{font-size:11px;padding:4px 8px;border-radius:6px;border:1px solid var(--line);background:none;color:var(--txt);cursor:pointer;text-decoration:none}
#toasts{position:fixed;right:16px;bottom:16px;z-index:130;display:flex;flex-direction:column;gap:8px;max-width:min(360px,92vw)}
.toast{background:var(--panel,#0d0f12);border:1px solid var(--line);border-left:3px solid var(--cyn);border-radius:10px;padding:10px 12px;box-shadow:0 8px 24px rgba(0,0,0,.45);cursor:pointer;font-size:12px;animation:tin .2s ease}
.toast b{display:block;font-size:13px;margin-bottom:2px}@keyframes tin{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
@media (max-width:700px){.qsWrap{flex-basis:auto;min-width:0}#qsBox{font-size:16px}.clock{display:none}}
.clock{font-family:'Inter',sans-serif;font-weight:700;font-size:14px;color:var(--txt)}
@media(max-width:900px){
  .appshell{flex-direction:column}
  .sidebar{position:relative;height:auto;width:100%;flex-direction:row;flex-wrap:wrap;align-items:center;
    border-right:none;border-bottom:1px solid var(--line)}
  .navtabs{flex-direction:row;flex-wrap:nowrap;overflow-x:auto;-webkit-overflow-scrolling:touch;max-width:100%;scrollbar-width:none}
  .navtab{white-space:nowrap;flex:0 0 auto;padding:11px 14px}
  .main,.content,main{padding-left:12px!important;padding-right:12px!important}
  table{display:block;overflow-x:auto;max-width:100%}
  body{padding-bottom:env(safe-area-inset-bottom)}
}
.pill{border:1px solid var(--line);background:var(--panel);border-radius:2px;padding:5px 12px;font-size:10.5px;
font-weight:600;color:var(--mut);letter-spacing:0;text-transform:none;display:inline-flex;align-items:center;gap:6px}
.pill.ok{color:var(--grn);border-color:rgba(34,197,94,.4)}
.pill.warn{color:var(--amb);border-color:rgba(242,185,13,.4)}
.led{width:6px;height:6px;border-radius:50%;background:currentColor;animation:pulse 1.6s ease-in-out infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.4}}
/* generic */
/* Every card used to get its own colored top-bar (cyn/mag/grn/amb/vio) —
   a different neon hue per box, which is exactly the "rainbow of AI-generated
   boxes" look that got called out. Panels are now one flat, quiet surface —
   border barely visible, no per-card color strip — and color is reserved for
   things that actually mean something: gains/losses, buttons, the active tab. */
/* Dropped the floating-card look entirely — no shadow, tighter corners,
   near-invisible border. Real exchange UIs (ZEX etc.) don't drop-shadow
   every box into a "card"; sections just sit flush against the dark page,
   separated by a hairline. That's what was still reading as "AI dashboard". */
.panel{background:var(--panel);border:1px solid rgba(255,255,255,.045);
border-radius:2px;padding:16px 18px;position:relative}
.edge::before{display:none}
select{background:var(--panel2);border:1px solid var(--line);color:var(--txt);padding:8px 11px;
border-radius:2px;font-family:inherit;font-size:11.5px;outline:none;cursor:pointer}
select:focus{border-color:var(--cyn)}
input[type=checkbox]{accent-color:var(--cyn);cursor:pointer}
.lbl{font-size:10px;color:var(--mut);letter-spacing:.06em;text-transform:uppercase;margin-bottom:9px;font-weight:600}
h2{font-size:13px;letter-spacing:0;text-transform:none;color:var(--txt);margin:30px 0 14px;font-weight:700;
display:flex;align-items:center;gap:10px}
h2::after{content:'';flex:1;height:1px;background:linear-gradient(90deg,var(--line),transparent)}
h2 .sub{color:var(--mut);letter-spacing:0;text-transform:none;font-size:11px;font-weight:400}
.big{font-family:'Inter',sans-serif;font-size:32px;font-weight:800;line-height:1.05;letter-spacing:-.01em}
.big.g{color:var(--grn)}.big.r{color:var(--red)}
.sub{font-size:11px;color:var(--mut);margin-top:7px;line-height:1.6}
.kv{display:flex;gap:17px;margin-top:11px;font-size:11px;color:var(--mut);flex-wrap:wrap}
.kv b{color:var(--txt)}
.g{color:var(--grn)}.r{color:var(--red)}.a{color:var(--amb)}.m{color:var(--mut)}
/* Bug fixed 2026-09-25: `.kv b` (class+element) out-ranks a bare `.g`/`.r`
   class, so every green/red number inside a .kv row (Market Review, case
   file, insider flow, scenario instances...) was silently rendering plain
   white. Same specificity + later in the file = the color class wins again. */
.kv b.g,.kv .g b{color:var(--grn)}.kv b.r,.kv .r b{color:var(--red)}.kv b.a{color:var(--amb)}.kv b.m{color:var(--mut)}
.btn{background:var(--cyn);border:1px solid var(--cyn);color:#0a0b09;
padding:9px 18px;border-radius:2px;font-family:inherit;font-size:12px;font-weight:700;letter-spacing:0;
text-transform:none;cursor:pointer;transition:.15s}
.btn:hover:not(:disabled){filter:brightness(1.08);box-shadow:0 4px 16px rgba(255,255,255,.25)}
.btn:disabled{opacity:.45;cursor:not-allowed}
.btn.mag{background:transparent;border-color:var(--line);color:var(--txt)}
.btn.mag:hover:not(:disabled){border-color:var(--mag);color:var(--mag);box-shadow:none}
.btn.grn{background:transparent;border-color:rgba(34,197,94,.5);color:var(--grn)}
.btn.grn:hover:not(:disabled){background:rgba(34,197,94,.12);box-shadow:none}
.btn.red{background:transparent;border-color:rgba(240,71,94,.5);color:var(--red)}
.btn.red:hover:not(:disabled){background:rgba(240,71,94,.12);box-shadow:none}
.btn.sm{padding:6px 12px;font-size:11px}
.btn.sm.on{background:var(--cyn);color:#0a0b09;border-color:var(--cyn)}
.pipe{display:flex;gap:0;margin:15px 0 4px;overflow-x:auto}
.pipe-step{flex:1;min-width:118px;position:relative;padding:12px 14px 12px 16px;border:1px solid var(--line);
border-left:3px solid var(--line);background:var(--panel2);transition:.25s}
.pipe-step+.pipe-step{margin-left:-1px}
.pipe-step .n{font-family:'Inter',sans-serif;font-size:10.5px;color:var(--mut);letter-spacing:.08em;font-weight:700}
.pipe-step .t{font-size:10.5px;color:var(--mut);margin-top:5px;letter-spacing:.02em;line-height:1.35}
.pipe-step .ic{position:absolute;top:10px;right:10px;font-size:11px;color:var(--mut)}
.pipe-step.active{border-left-color:var(--cyn);background:rgba(255,255,255,.06);
box-shadow:inset 0 0 24px rgba(255,255,255,.06)}
.pipe-step.active .t{color:var(--cyn)}
.pipe-step.active .n{color:var(--cyn)}
.pipe-step.active .ic{color:var(--cyn)}
.pipe-step.done{border-left-color:var(--grn)}
.pipe-step.done .t{color:var(--txt)}
.pipe-step.done .n{color:var(--grn)}
.pipe-step.done .ic{color:var(--grn)}
.pipe-step.active::after{content:'';position:absolute;left:0;top:0;bottom:0;width:3px;
background:var(--cyn);animation:pulse 1.4s ease-in-out infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}
.pipe-log{font-family:'JetBrains Mono',monospace;font-size:10px;color:var(--mut);margin-top:9px;
background:#000;border:1px solid var(--line);border-radius:2px;padding:9px 12px;max-height:74px;
overflow-y:auto;line-height:1.7}
.pipe-log .cyn{color:var(--cyn)}.pipe-log .grn{color:var(--grn)}
.tick-up{animation:flashg .6s ease-out}
.tick-dn{animation:flashr .6s ease-out}
@keyframes flashg{0%{color:var(--grn);text-shadow:0 0 12px rgba(34,197,94,.7)}100%{text-shadow:none}}
@keyframes flashr{0%{color:var(--red);text-shadow:0 0 12px rgba(239,68,68,.7)}100%{text-shadow:none}}
.live-dot{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--grn);
margin-right:6px;animation:blink 1s ease-in-out infinite}
@keyframes blink{0%,100%{opacity:1}50%{opacity:.25}}
input[type=text]{background:var(--panel2);border:1px solid var(--line);color:var(--txt);padding:8px 13px;
border-radius:2px;font-family:inherit;font-size:12px;outline:none;min-width:190px}
input[type=text]:focus{border-color:var(--cyn)}
.badge{display:inline-block;font-size:10px;font-weight:800;padding:4px 10px;border-radius:5px;letter-spacing:.06em}
.badge.sbuy,.badge.hold_{background:rgba(34,197,94,.16);color:var(--grn)}
.badge.buy{background:rgba(34,197,94,.09);color:var(--grn)}
.badge.hold,.badge.review{background:rgba(111,120,160,.16);color:var(--mut)}
.badge.sell,.badge.trim{background:rgba(242,185,13,.14);color:var(--amb)}
.badge.ssell,.badge.exitwatch{background:rgba(239,68,68,.16);color:var(--red)}
.badge.conflict{background:rgba(242,185,13,.16);color:var(--amb);border:1px solid rgba(242,185,13,.4)}
table{width:100%;border-collapse:collapse;font-size:11.5px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line)}
th{color:var(--mut);font-size:10.5px;letter-spacing:.1em;text-transform:uppercase}
tbody tr:hover{background:rgba(255,255,255,.04)}
.empty{color:var(--mut);font-size:11.5px;padding:18px 2px;line-height:1.7}
.grid2{display:grid;grid-template-columns:1.3fr 1fr;gap:14px}
.hero{display:grid;grid-template-columns:1fr 1.3fr 1fr 1fr;gap:9px}
/* circular ring/donut widgets — a deliberate break from the all-rectangular-
   panel layout, styled after the AIBots reference's circular chart widgets */
.ringwrap{display:flex;align-items:center;gap:12px}
.ring{width:78px;height:78px;border-radius:50%;flex-shrink:0;display:flex;align-items:center;justify-content:center;position:relative}
.ring::before{content:'';position:absolute;inset:10px;border-radius:50%;background:var(--panel)}
.ring b{position:relative;z-index:1;font-size:14px;font-weight:800;color:var(--txt);text-align:center;line-height:1.15}
.ringlegend{display:flex;flex-direction:column;gap:5px;font-size:11px}
.ringlegend span{display:flex;align-items:center;gap:6px;color:var(--mut)}
.ringlegend i{width:8px;height:8px;border-radius:2px;flex-shrink:0}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(370px,1fr));gap:9px}
.spin{display:inline-block;width:11px;height:11px;border:2px solid var(--line);border-top-color:var(--cyn);
border-radius:50%;animation:sp .7s linear infinite;vertical-align:middle}
@keyframes sp{to{transform:rotate(360deg)}}
.prog{height:4px;background:var(--panel2);border-radius:3px;overflow:hidden;margin:10px 0}
.prog i{display:block;height:100%;background:var(--cyn);
width:0;transition:width .5s}
/* position card */
.pcard{background:var(--panel);border:1px solid var(--line);
border-radius:2px;padding:15px 17px;margin-bottom:12px}
.pcard.HOLD{border-left:3px solid var(--grn)}.pcard.REVIEW{border-left:3px solid var(--mut)}
.pcard.TRIM{border-left:3px solid var(--amb)}.pcard['EXIT-WATCH']{border-left:3px solid var(--red)}
.pcard.EXITWATCH{border-left:3px solid var(--red)}
.phead{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:9px}
.ptk{font-family:'Inter',sans-serif;font-size:17px;font-weight:800}
.reasons{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:13px}
.rbox{background:var(--panel2);border:1px solid var(--line);border-radius:2px;padding:11px 13px}
.rbox h4{margin:0 0 7px;font-size:10px;letter-spacing:.05em;text-transform:uppercase;font-weight:700}
.rbox ul{margin:0;padding-left:15px;font-size:11.5px;line-height:1.65;color:var(--txt)}
.rbox li{margin-bottom:5px}
.lvls{display:flex;gap:9px;flex-wrap:wrap;margin-top:12px}
.lv{background:var(--panel2);border:1px solid var(--line);border-radius:2px;padding:7px 11px;font-size:11px}
.lv b{font-family:'Inter',sans-serif;font-size:12.5px;font-weight:700}
/* debate */
.vs{display:flex;align-items:center;gap:9px;margin:12px 0 9px}
.vsbar{flex:1;height:7px;border-radius:4px;position:relative;
background:linear-gradient(90deg,var(--grn),var(--line) 48%,var(--line) 52%,var(--red))}
.vsknob{position:absolute;top:-4px;width:3px;height:15px;background:var(--txt);border-radius:2px;
box-shadow:0 0 10px var(--txt);left:50%;transition:left 1.4s cubic-bezier(.2,.8,.2,1)}
.vslab{font-size:10.5px;letter-spacing:.1em;font-weight:800}
.dline{margin-bottom:11px;padding-left:12px;border-left:2px solid var(--line)}
.dline.bull{border-color:var(--grn)}.dline.bear{border-color:var(--red)}.dline.judge{border-color:var(--vio)}
.dwho{font-size:10.5px;letter-spacing:.11em;font-weight:800;margin-bottom:4px;cursor:pointer;user-select:none}
.dline.bull .dwho{color:var(--grn)}.dline.bear .dwho{color:var(--red)}.dline.judge .dwho{color:var(--vio)}
.dtxt{color:var(--txt);font-size:11.5px;line-height:1.75;white-space:pre-wrap;margin-top:6px}
details.dline summary::-webkit-details-marker{display:none}
details.dline summary{list-style:none}
details.dline summary:before{content:'▸ ';font-size:10.5px}
details.dline[open] summary:before{content:'▾ '}
.execcard{margin:10px 0 16px;padding:14px 16px;border-radius:2px;background:rgba(255,255,255,.03);border:1px solid var(--line);border-left:3px solid var(--mut)}
.execcard.g{border-left-color:var(--grn)}
.execcard.r{border-left-color:var(--red)}
.execcard.m{border-left-color:var(--mut)}
.execwho{font-size:10.5px;letter-spacing:.11em;font-weight:800;color:var(--mut);margin-bottom:6px}
.execbig{font-size:20px;font-weight:900;letter-spacing:.02em;margin-bottom:6px}
.execbig.g{color:var(--grn)}.execbig.r{color:var(--red)}.execbig.m{color:var(--mut)}
.execwhy{color:var(--txt);font-size:12px;line-height:1.6;margin-bottom:8px}
.execactions{display:flex;flex-direction:column;gap:4px}
.execact{color:var(--txt);font-size:11.5px;line-height:1.55}
.pmreason{margin-top:5px}
.pmreason summary{font-size:10px;color:var(--mut);cursor:pointer;user-select:none;list-style:none}
.pmreason summary::-webkit-details-marker{display:none}
.pmreasonbody{margin-top:5px;display:flex;flex-direction:column;gap:3px}
.pmreasonline{font-size:11px;line-height:1.5}
.pmreasonline.g{color:var(--grn)}
.pmreasonline.r{color:var(--red)}
/* news */
.newsitem{padding:9px 0;border-bottom:1px solid var(--line);font-size:11.5px;line-height:1.6}
.newsitem:last-child{border-bottom:none}
.newsitem .src{font-size:10.5px;color:var(--mut);letter-spacing:.08em;text-transform:uppercase;margin-bottom:3px}
.flagbox{background:rgba(242,185,13,.09);border:1px solid rgba(242,185,13,.3);border-radius:2px;
padding:9px 12px;color:var(--amb);font-size:11px;margin-top:9px}
.note{margin-top:26px;padding:12px 15px;border:1px solid var(--line);border-radius:2px;color:var(--mut);
font-size:10.5px;line-height:1.7;background:var(--panel)}
.note b{color:var(--amb)}
.hidden{display:none}
/* symbol autocomplete */
.sug{position:absolute;top:100%;left:0;right:0;margin-top:4px;background:var(--panel2);
border:1px solid var(--line);border-radius:2px;z-index:80;overflow:hidden;min-width:330px;
box-shadow:0 12px 34px rgba(0,0,0,.6)}
.sugitem{padding:9px 13px;cursor:pointer;border-bottom:1px solid var(--line);font-size:11.5px}
.sugitem:last-child{border-bottom:none}
.sugitem:hover,.sugitem.sel{background:rgba(255,255,255,.12)}
.sugitem b{font-family:'Inter',sans-serif;font-weight:700;letter-spacing:0}
.sugitem .meta{color:var(--mut);font-size:10px;margin-top:2px}
@media(max-width:1100px){.hero,.grid2,.reasons{grid-template-columns:1fr}.cards{grid-template-columns:1fr}}

/* chat bot */
#chatFab{position:fixed;bottom:22px;right:22px;z-index:100;width:54px;height:54px;border-radius:50%;
border:1px solid var(--cyn);background:var(--cyn);
color:#0a0b09;font-size:22px;cursor:pointer;box-shadow:0 4px 20px rgba(255,255,255,.3);
transition:.2s}
#chatFab:hover{transform:scale(1.08);box-shadow:0 4px 26px rgba(255,255,255,.45)}
#chatPanel{position:fixed;bottom:88px;right:22px;z-index:100;width:380px;max-width:92vw;height:520px;
max-height:75vh;background:var(--panel);border:1px solid var(--line);
border-radius:2px;box-shadow:0 20px 60px rgba(0,0,0,.6);display:flex;flex-direction:column;overflow:hidden}
/* .hidden must win over the #chatPanel ID rule above — same specificity
   trick (ID + class) so toggling .hidden actually closes the panel. */
#chatPanel.hidden{display:none}
#chatHead{padding:13px 15px;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;
align-items:center;font-size:12.5px;font-weight:700;letter-spacing:0;background:var(--panel2)}
#chatClose{cursor:pointer;color:var(--mut);font-size:13px}
#chatClose:hover{color:var(--txt)}
#chatHistBtn,#chatNewBtn{color:var(--mut);font-size:14px}
#chatHistBtn:hover,#chatNewBtn:hover{color:var(--txt)}
#chatHistPop{position:absolute;top:44px;right:15px;left:15px;max-height:260px;overflow-y:auto;
background:var(--panel2);border:1px solid var(--line);border-radius:2px;z-index:5;
box-shadow:0 10px 30px rgba(0,0,0,.5)}
#chatHistPop.hidden{display:none}
.chatHistItem{padding:8px 10px;border-bottom:1px solid var(--line);cursor:pointer}
.chatHistItem:last-child{border-bottom:none}
.chatHistItem:hover{background:var(--panel)}
#chatLog{flex:1;overflow-y:auto;padding:13px 15px;display:flex;flex-direction:column;gap:10px}
.cmsg{max-width:88%;padding:9px 12px;border-radius:2px;font-size:12px;line-height:1.55;white-space:pre-wrap}
.cmsg.cuser{align-self:flex-end;background:var(--cyn);color:#0a0b09;
border-bottom-right-radius:3px}
.cmsg.cbot{align-self:flex-start;background:var(--panel2);border:1px solid var(--line);
border-bottom-left-radius:3px}
.cmsg.cerr{border-color:rgba(239,68,68,.4);color:var(--amb)}
#chatInputRow{display:flex;gap:8px;padding:11px;border-top:1px solid var(--line)}
#chatInputRow input{flex:1;min-width:0}
#chatSend{background:var(--mag);border:none;color:#000;width:38px;height:38px;border-radius:2px;
font-size:15px;cursor:pointer;flex-shrink:0}
#chatSend:disabled{opacity:.4;cursor:not-allowed}
/* ---------- Scenarios + Notable Voices (added 2026-09-25) ---------- */
.nvgrid{display:grid;grid-template-columns:minmax(0,1fr) 380px;gap:14px;align-items:start}
.nvgrid>div:last-child{position:sticky;top:12px}
@media(max-width:1100px){.nvgrid{grid-template-columns:1fr}.nvgrid>div:last-child{position:static;order:-1}}
.nvb{border-top:1px solid rgba(255,255,255,.08);padding:10px 0}
.nvb ul{margin:6px 0 0 16px;padding:0;font-size:12.5px;line-height:1.5}
.nvb.buy .nvbh b{color:var(--grn)} .nvb.avoid .nvbh b{color:var(--red,#f66)}

.scnnow{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:9px}
.scnlive{background:var(--panel);border:1px solid var(--line);border-left:3px solid var(--amb);padding:13px 15px;
border-radius:2px;cursor:pointer;transition:.15s}
.scnlive:hover{border-color:var(--cyn);border-left-color:var(--amb)}
.scnlive .k{font-size:10.5px;letter-spacing:.1em;text-transform:uppercase;color:var(--amb);font-weight:800}
.scnlive .t{font-size:14px;font-weight:800;margin-top:5px}
.scnlive .d{font-size:11px;color:var(--mut);margin-top:4px}
.scnread{background:var(--panel);border:1px solid var(--line);padding:13px 15px;border-radius:2px}
.scnread .k{font-size:10.5px;letter-spacing:.1em;text-transform:uppercase;color:var(--mut);font-weight:700}
.scnread .t{font-size:18px;font-weight:800;margin-top:4px}
.scnread .d{font-size:10.5px;color:var(--mut);margin-top:3px}
.scnchips{display:flex;gap:7px;flex-wrap:wrap}
.chip{cursor:pointer;padding:8px 13px;border:1px solid var(--line);border-radius:2px;background:var(--panel2);
color:var(--txt);font-size:12px;font-weight:600;user-select:none;transition:.12s;display:inline-flex;gap:6px;align-items:center}
.chip:hover{border-color:var(--cyn)}
.chip.on{background:var(--cyn);color:#0a0b09;border-color:var(--cyn)}
.chip .x{color:var(--mut);font-weight:800;margin-left:2px}
.chip.on .x{color:#0a0b09}
.scnrow{display:flex;gap:9px;align-items:center;flex-wrap:wrap}
.scnhead{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}
.scnhead .ttl{font-size:20px;font-weight:900}
.scnkpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:9px;margin:14px 0}
.scnkpi{background:var(--panel2);border:1px solid var(--line);padding:12px 14px;border-radius:2px}
.scnkpi .k{font-size:10.5px;letter-spacing:.1em;text-transform:uppercase;color:var(--mut);font-weight:700}
.scnkpi .v{font-size:22px;font-weight:900;margin-top:4px}
.scnkpi .d{font-size:10.5px;color:var(--mut);margin-top:3px;line-height:1.5}
.mdlite{font-size:12.5px;line-height:1.75;color:var(--txt)}
.mdlite .h{font-size:10.5px;letter-spacing:.1em;text-transform:uppercase;font-weight:800;color:var(--cyn);margin:16px 0 4px}
.mdlite .h:first-child{margin-top:0}
.mdlite p{margin:0 0 8px}
.mdlite ul{margin:0 0 8px;padding-left:18px}
.hbar{position:relative;height:6px;background:var(--panel2);border-radius:1px;min-width:90px}
.hbar i{position:absolute;top:0;bottom:0;border-radius:1px}
.hbar .mid{position:absolute;left:50%;top:-2px;bottom:-2px;width:1px;background:var(--line)}
.scngroup td{background:var(--panel2);font-size:10.5px;letter-spacing:.1em;text-transform:uppercase;color:var(--mut);font-weight:800}
.vcard{background:var(--panel);border:1px solid var(--line);border-radius:2px;padding:14px 16px;margin-bottom:9px}
.vcard .who{font-weight:800;font-size:13px}
.vcard .when{font-size:10.5px;color:var(--mut)}
.vcard .quote{margin-top:8px;font-size:12.5px;line-height:1.65;border-left:2px solid var(--line);padding-left:11px}
.vcard .tks{display:flex;gap:6px;flex-wrap:wrap;margin-top:9px}
.tk{font-size:10.5px;font-weight:800;padding:3px 8px;border-radius:2px;border:1px solid var(--line);cursor:pointer}
.tk.g{color:var(--grn);border-color:rgba(34,211,168,.4)}.tk.r{color:var(--red);border-color:rgba(240,71,94,.4)}
.tk.m{color:var(--mut)}
/* Wide tables scroll inside their own panel on narrow screens instead of
   stretching the whole panel (and every card in it) off the right edge. */
.tblwrap{overflow-x:auto;-webkit-overflow-scrolling:touch}
.scnkpis,.scnnow{min-width:0}
@media(max-width:700px){.scnkpis{grid-template-columns:1fr 1fr}.scnnow{grid-template-columns:1fr}
  .scnlive,.scnread{grid-column:auto!important}}
.bl4{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}
@media(max-width:1250px){.bl4{grid-template-columns:repeat(2,1fr)}}
@media(max-width:700px){.bl4{grid-template-columns:1fr}}
.bllist{font-size:11.5px}
.blrow{display:grid;grid-template-columns:1fr auto auto;gap:8px;padding:6px 0;border-bottom:1px solid var(--line);align-items:center;cursor:pointer}
.blrow:last-child{border-bottom:none}
.blrow:hover{background:rgba(255,255,255,.03)}
.blrow .nm{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.blrow .nm b{font-weight:700}
.blrow .cd{color:var(--mut);font-size:10px;margin-left:5px}
.langBtn{cursor:pointer;padding:5px 11px;border:1px solid var(--line);border-radius:2px;background:var(--panel2);
color:var(--txt);font-family:inherit;font-size:11px;margin-right:10px;margin-bottom:8px}
.langBtn:hover{border-color:var(--mag)}
.globe{display:block;width:100%;height:auto;max-height:560px}
.globe .gl-n{font-size:19px;fill:var(--txt);font-weight:500}
.globe .gl-p{font-size:20px;font-weight:700;font-variant-numeric:tabular-nums}
.globe text{paint-order:stroke;stroke:var(--bg);stroke-width:7px;stroke-linejoin:round}
[data-theme="light"] .globe g{fill:#000}
.mktsec{display:flex;gap:22px;flex-wrap:wrap;font-size:12.5px;color:var(--mut);margin-top:6px}
.mktsec b{font-weight:700}
/* 2026-10-11 owner: no description text after section titles, no boxes around the sidebar controls */
h2 .sub:not([id]){display:none}
/* 2026-10-15 free dashboard grid */
#dwGrid.dwFree{position:relative}
#dwGrid.dwFree>section.dw{position:absolute;left:0;top:0;display:flex;flex-direction:column;box-sizing:border-box;overflow:hidden;
 border:1px solid var(--line);border-radius:10px;background:var(--panel);will-change:transform,width,height;
 transition:transform .24s cubic-bezier(.2,.8,.2,1),width .24s cubic-bezier(.2,.8,.2,1),height .24s cubic-bezier(.2,.8,.2,1),box-shadow .2s,border-color .2s}
#dwGrid.dwFree>section.dw.hidden{display:none}
#dwGrid.dwFree>section.dw>h2{margin:0;padding:9px 12px;cursor:grab;user-select:none;-webkit-user-select:none;touch-action:none;flex:none;border-bottom:1px solid var(--line)}
#dwGrid.dwFree>section.dw>h2::after{display:none}
#dwGrid.dwFree>section.dw>.dwBody{flex:1;min-height:0;overflow:auto;padding:10px 12px 12px;overscroll-behavior:contain}
#dwGrid.dwFree>section.dw>.dwBody>.panel{border:0;background:transparent;padding:0;box-shadow:none}
.dwGrip{opacity:.0;color:var(--mut);font-size:14px;letter-spacing:-2px;margin-right:2px;transition:opacity .15s}
#dwGrid.dwFree>section.dw:hover .dwGrip{opacity:.8}
.dwRz{display:none;position:absolute;right:0;bottom:0;width:18px;height:18px;cursor:nwse-resize;touch-action:none;z-index:3;
 background:linear-gradient(135deg,transparent 52%,var(--mut) 52%,var(--mut) 58%,transparent 58%,transparent 70%,var(--mut) 70%,var(--mut) 76%,transparent 76%);opacity:.0;transition:opacity .15s}
#dwGrid.dwFree>section.dw>.dwRz{display:block}
#dwGrid.dwFree>section.dw:hover>.dwRz{opacity:.9}
#dwGrid.dwFree>section.dw:hover{border-color:var(--mut)}
#dwGrid.dwFree>section.dw.dwDragging{transition:none!important;z-index:20;box-shadow:0 14px 40px rgba(0,0,0,.55);border-color:var(--cyn);opacity:.97}
#dwGrid.dwBusy,#dwGrid.dwBusy *{user-select:none!important;-webkit-user-select:none!important}
.dwPh{display:none;position:absolute;left:0;top:0;border:1.5px dashed var(--mut);border-radius:10px;background:rgba(255,255,255,.04);pointer-events:none;z-index:1;
 transition:transform .16s cubic-bezier(.2,.8,.2,1),width .16s,height .16s}

.sbctl{display:flex;align-items:center;gap:4px;flex-wrap:wrap;padding:0 4px}
.sbctl button{background:none;border:0;padding:4px 5px;margin:0;cursor:pointer;font-family:inherit;line-height:1;color:var(--mut);border-radius:4px}
.sbctl button:hover{color:var(--txt);background:rgba(255,255,255,.06)}
.sbctl .mkf{font-size:19px;opacity:.38;filter:grayscale(.6);transition:opacity .15s}
.sbctl .mkf.on{opacity:1;filter:none}
.sbctl .mkf:hover{opacity:.8}
.sbctl .sym{font-size:15px}
.sbctl .sep{flex:1}
/* pipeline scan card (Morning Scan + History) */
.sigcard{--ink:#ececec;color:var(--ink);--hl:rgba(255,255,255,.07);background:var(--panel,#111316);border:1px solid var(--hl);border-radius:14px;padding:20px 22px;margin-bottom:14px;font-variant-numeric:tabular-nums;transition:border-color .2s}
.sigcard:hover{border-color:rgba(255,255,255,.14)}
.cards:has(>.sigcard){grid-template-columns:1fr}
/* 2026-10-25 owner: "cards look AI-generated / kiddy". Institutional ticket style: flat panel, hairline rules,
   small radius, no gradients / glows / accent bars / pills / filled tiles; colour only on the numbers that need it. */
.sigcard{background:#0d0e10;box-shadow:none;border-radius:6px;padding:18px 20px}
.sigcard .ptk{font-size:18px;letter-spacing:.4px}
.sigcard .pval{font-size:15px;font-weight:550}
.sigcard .pall>summary{margin-top:6px}
/* "also flagged today" — same ticket style */
.evh{font-size:15px;font-weight:600;letter-spacing:.2px}.evsub{font-size:12px;color:#8b9096;margin-top:2px}
.evgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:10px}
.evcard{--ink:#e6e7e9;--sub:#8b9096;--hl:rgba(255,255,255,.08);color:var(--ink);background:#0d0e10;border:1px solid var(--hl);border-radius:6px;padding:14px 16px;font-variant-numeric:tabular-nums}
.evcard:hover{border-color:rgba(255,255,255,.16)}
.evtop{display:flex;align-items:baseline;gap:10px}
.evtk{font-size:17px;font-weight:650;letter-spacing:.4px;color:var(--ink)}
.evname{flex:1;font-size:12px;color:var(--sub);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.evpill{font-size:11px;font-weight:650;letter-spacing:1.2px;color:var(--sub)}
.evpill.g{color:#3ccf8e}.evpill.r{color:#ef6461}.evpill.a{color:#d9a441}
.evconv{font-size:12px;color:var(--sub);margin-left:6px}.evconv b{font-size:13px;color:var(--ink);font-weight:600}
.evlane{font-size:11.5px;color:var(--sub);margin:4px 0 12px}
.evtiles{display:grid;grid-template-columns:repeat(4,1fr);border-top:1px solid var(--hl);border-bottom:1px solid var(--hl);margin-bottom:10px}
.evt{padding:9px 0 9px 12px;border-left:1px solid var(--hl)}.evt:first-child{border-left:0;padding-left:0}
.evl{font-size:10px;letter-spacing:1px;text-transform:uppercase;color:var(--sub)}
.evv{font-size:14px;font-weight:550;margin-top:3px;color:var(--ink)}.evv.g{color:#3ccf8e}.evv.r{color:#ef6461}
.evd{font-size:11px;color:var(--sub);margin-top:1px}
.evwhy{margin-top:2px}
.evwhy .evpt{font-size:12.5px;line-height:1.5;color:#b9bdc2;padding:2px 0 2px 14px;position:relative}
.evwhy .evpt:before{content:"";position:absolute;left:2px;top:.75em;width:5px;height:1px;background:#5c6167}
@media(max-width:700px){.evgrid{grid-template-columns:1fr}.evtiles{grid-template-columns:repeat(2,1fr)}.evt:nth-child(3){border-left:0;padding-left:0}.evt:nth-child(n+3){border-top:1px solid var(--hl)}}
.ptop{display:flex;align-items:baseline;gap:16px}.pid{flex:1;min-width:0}.pid .ptk{font-size:19px;font-weight:650;letter-spacing:.2px}
.pname{display:block;margin-top:2px;font-size:12px;opacity:.5;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pverd{font-size:11px;font-weight:650;letter-spacing:1.4px;padding:5px 12px;border-radius:6px;border:1px solid currentColor;opacity:.9}
.pverd.g{color:var(--grn)}.pverd.r{color:var(--red)}.pverd.m{color:inherit;opacity:.5}
.pconv{text-align:right;min-width:56px}.pconv b{font-size:22px;font-weight:600}.pconv span{opacity:.4;font-size:12px;margin-left:1px}
.pgrid{display:grid;grid-template-columns:repeat(5,1fr);margin-top:18px;border-top:1px solid var(--hl);border-bottom:1px solid var(--hl)}
.pcell{padding:12px 0 12px 14px;border-left:1px solid var(--hl)}.pcell:first-child{border-left:0;padding-left:0}
.plab{font-size:10px;opacity:.45;text-transform:uppercase;letter-spacing:1.1px}.pval{font-weight:550;font-size:15px;margin-top:4px}
.pval.g{color:var(--grn)}.pval.r{color:var(--red)}
.ptags{margin-top:12px;display:flex;gap:8px}.ptag{font-size:10.5px;letter-spacing:1px;text-transform:uppercase;opacity:.6}.ptag+.ptag:before{content:"·";margin-right:8px}
.pall{margin-top:6px}.pall>summary,.pstage>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:12px}
.pall>summary::-webkit-details-marker,.pstage>summary::-webkit-details-marker{display:none}
.pall>summary{font-size:12px;opacity:.5;padding:10px 0 2px;transition:opacity .2s}.pall>summary:hover{opacity:.9}
.pall>summary:focus-visible,.pstage>summary:focus-visible{outline:2px solid rgba(255,255,255,.35);outline-offset:3px;border-radius:6px}
.parr{transition:transform .25s ease;opacity:.55;flex:none}details[open]>summary>.parr{transform:rotate(180deg)}
.pstages{margin-top:10px;border-top:1px solid var(--hl)}
.pstage{border-bottom:1px solid var(--hl)}
.pstage>summary{padding:13px 2px;transition:background .15s}.pstage>summary:hover{background:rgba(255,255,255,.02)}
.pnum{font-size:11px;opacity:.35;width:20px;flex:none}
.ptitle{font-weight:550;font-size:13.5px;width:190px;flex:none}.pline{flex:1;font-size:12.5px;opacity:.55;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pbody{padding:2px 2px 18px 34px;font-size:13px;line-height:1.55}
.pnote{font-size:13px;margin:8px 0;padding-left:12px;border-left:2px solid var(--hl)}
.sigcard .ptk,.sigcard .pname,.sigcard .pconv,.sigcard .plab,.sigcard .pval:not(.g):not(.r),.sigcard .ptag,.sigcard .pall>summary{color:var(--ink)}
.sigcard .pstages,.sigcard .pstages *{color:var(--ink)!important;border-color:var(--hl)}
.sigcard .pstages a{text-decoration:underline;text-underline-offset:2px}
.sigcard .pstages .pline{opacity:.55}
@media(prefers-reduced-motion:reduce){.parr,.sigcard,.pall>summary,.pstage>summary{transition:none}}
@media(max-width:700px){.pgrid{grid-template-columns:repeat(3,1fr)}.pcell:nth-child(4){border-left:0;padding-left:0}.ptitle{width:auto}.pline{display:none}.pbody{padding-left:2px}}
</style>
<style id="mobileCss">
/* 2026-10-25 PHONE LAYOUT (owner: "fix the UX/UI for phone"): bottom tab bar, slide-up "More" sheet, compact
   top bar with logo, full-screen inbox, bigger tap targets, iPhone safe areas. Desktop is untouched (>700px). */
#mbar,.tbLogo,#mBanner{display:none}
/* inbox v2 (2026-10-25 owner: "notification UI horrible, can't open the PDF") */
#inbox{background:var(--bg,#000)}
.ibHead{gap:6px;padding:12px 12px}.ibHead b{font-size:18px;margin-right:auto;font-weight:800}
.ibIco{background:none!important;border:0!important;color:var(--txt)!important;padding:6px!important;line-height:0}
.ibTxt{background:none!important;border:0!important;color:var(--cyn)!important;font-weight:600}
.ibPush.compact{padding:8px 14px;font-size:12px}
.ibPush.compact button{padding:4px 9px;font-size:11.5px}
.ibF{gap:6px;padding:8px 12px;overflow-x:auto;flex-wrap:nowrap;scrollbar-width:none}.ibF::-webkit-scrollbar{display:none}
.ibF span{white-space:nowrap;padding:6px 12px;border-radius:16px;font-size:12px;font-weight:600}
.ibF span.on{background:var(--txt);color:var(--bg);border-color:var(--txt)}
#ibList{padding:8px 10px 30px}
.ibCard{display:flex;gap:11px;align-items:flex-start;padding:12px;margin-bottom:8px;border:1px solid var(--line);border-radius:14px;
  background:rgba(255,255,255,.025);cursor:pointer;-webkit-tap-highlight-color:transparent}
.ibCard:active{transform:scale(.99)}
.ibDot{flex:0 0 34px;height:34px;border-radius:10px;display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:800;color:#000}
.ibC{min-width:0;flex:1}
.ibTop{display:flex;gap:8px;align-items:baseline;font-size:11.5px;color:var(--mut)}.ibTop .t{margin-left:auto;white-space:nowrap}
.ibCard .ibT{font-size:14px;font-weight:700;margin:2px 0 3px;line-height:1.3}
.ibCard .ibP{font-size:12.5px;color:var(--mut);line-height:1.4;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.ibCard.unread{border-color:rgba(255,255,255,.18);background:rgba(255,255,255,.05)}
.ibCard.unread .ibT::after{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:#e5484d;margin-left:6px;vertical-align:2px}
.ibCard .ibT::before{display:none!important}
.ibDay{font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--mut);padding:10px 4px 6px}
#ibDetail{position:absolute;inset:0;background:var(--bg,#000);z-index:5;display:none;flex-direction:column;padding-top:env(safe-area-inset-top)}
#ibDetail.on{display:flex}
.ibDH{display:flex;align-items:center;gap:6px;padding:12px;border-bottom:1px solid var(--line)}
.ibDB{overflow:auto;flex:1;padding:16px 16px calc(110px + env(safe-area-inset-bottom))}
.ibDB h3{font-size:20px;line-height:1.3;margin:8px 0 12px}
.ibDB .meta{display:flex;gap:8px;align-items:center;font-size:12px;color:var(--mut)}
.ibDB .chip{font-size:11px;font-weight:700;padding:3px 8px;border-radius:6px;color:#000}
.ibDB p{margin:0 0 9px;font-size:14.5px;line-height:1.55;color:var(--txt)}
.ibDB p.h{font-weight:800;margin-top:14px;font-size:13px;letter-spacing:.04em;text-transform:uppercase;color:var(--mut)}
.ibDB a.tk{display:inline-block;font-weight:700;color:var(--cyn);text-decoration:none;border-bottom:1px dashed var(--cyn)}
.ibDF{position:absolute;left:0;right:0;bottom:0;padding:12px 14px calc(12px + env(safe-area-inset-bottom));background:linear-gradient(transparent,var(--bg,#000) 30%);display:flex;gap:8px;flex-wrap:wrap}
.ibDF a,.ibDF button{flex:1 1 auto;text-align:center;text-decoration:none;border-radius:12px;padding:13px 14px;font:inherit;font-weight:700;font-size:14px;cursor:pointer;border:1px solid var(--line);background:rgba(255,255,255,.06);color:var(--txt)}
.ibDF a.pri{background:var(--cyn);color:#000;border-color:var(--cyn);flex-basis:100%}
.pushCard{display:flex;flex-direction:column;gap:8px;width:100%}
.pushCard .pcRow{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.pushCard .big{background:var(--cyn);color:#000;border:0;border-radius:10px;padding:11px 16px;font-weight:700;font-size:14px;cursor:pointer}
.pushCard ol{margin:2px 0 0 18px;padding:0;line-height:1.6;color:var(--txt)}
@media(max-width:700px){
  body{-webkit-text-size-adjust:100%}
  .sidebar{position:fixed!important;inset:0;z-index:140;width:auto!important;height:auto!important;flex-direction:column!important;
    flex-wrap:nowrap!important;align-items:stretch!important;transform:translateY(102%);transition:transform .24s ease;
    padding:calc(18px + env(safe-area-inset-top)) 18px calc(96px + env(safe-area-inset-bottom))!important;overflow-y:auto;
    background:var(--bg);border:0!important;gap:14px}
  body.sbOpen .sidebar{transform:none}
  .sidebar .navtabs{flex-direction:column!important;flex-wrap:nowrap!important;overflow:visible!important}
  .sidebar .navtab{padding:14px 12px!important;font-size:15px;border-radius:10px;white-space:normal}
  .sidebar .navgrp{display:block!important}
  .sidebar .sbctl{padding:8px 4px}
  .sidebar .themeBtn{min-width:44px;min-height:40px;font-size:16px}
  .topbar{padding:calc(8px + env(safe-area-inset-top)) 12px 8px!important;gap:8px!important;justify-content:flex-start!important}
  .tbLogo{display:block;width:26px;height:26px;object-fit:contain;flex:0 0 auto}
  .qsWrap{flex:1 1 auto!important;margin-right:0!important}
  #qsBox{padding:10px 12px;border-radius:11px}
  .bellBtn{padding:9px}.bellBtn svg{width:22px;height:22px}
  #conn{display:none}
  .wrap{padding-bottom:calc(84px + env(safe-area-inset-bottom))!important}
  .main,.content,main{padding-left:0!important;padding-right:0!important}
  .wrap{padding-left:12px!important;padding-right:12px!important}
  h2{font-size:17px}
  .btn{min-height:40px}
  #mbar{display:flex;position:fixed;left:0;right:0;bottom:0;z-index:150;padding-bottom:env(safe-area-inset-bottom);
    background:rgba(8,9,11,.96);backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);border-top:1px solid var(--line)}
  [data-theme="light"] #mbar{background:rgba(247,248,243,.96)}
  #mbar button{flex:1;height:58px;background:none;border:0;color:var(--mut);display:flex;flex-direction:column;align-items:center;
    justify-content:center;gap:3px;font:inherit;font-size:10.5px;font-weight:600;cursor:pointer;-webkit-tap-highlight-color:transparent}
  #mbar button svg{width:22px;height:22px}
  #mbar button.on{color:var(--cyn)}
  #inbox{width:100vw!important;border-left:0;padding-top:env(safe-area-inset-top)}
  .ibHead{padding:12px 14px}.ibHead b{font-size:17px}
  .ibHead button,.ibPush button{padding:9px 12px;font-size:13px;border-radius:9px}
  .ibPush{font-size:13px;padding:12px 14px}
  .ibF{overflow-x:auto;flex-wrap:nowrap;scrollbar-width:none}.ibF span{white-space:nowrap;padding:6px 11px;font-size:12px}
  #ibList{padding-bottom:calc(30px + env(safe-area-inset-bottom))}
  .ibItem{padding:13px 8px}.ibT{font-size:14px}.ibB{font-size:13px}.ibFull{font-size:13px}
  .ibAct a,.ibAct button{padding:8px 11px;font-size:12.5px}
  #toasts{left:12px;right:12px;bottom:calc(70px + env(safe-area-inset-bottom));max-width:none}
  #chatFab{bottom:calc(76px + env(safe-area-inset-bottom))!important;right:14px!important}
  #mkFlags{font-size:22px;letter-spacing:6px}
  .sidebar .brand{display:none}
  #mBanner{display:flex;gap:10px;align-items:center;margin:10px 12px 0;padding:11px 12px;border:1px solid var(--line);
    border-left:3px solid var(--cyn);border-radius:10px;background:var(--panel2,rgba(255,255,255,.04));font-size:13px}
  #mBanner.hidden{display:none}
  #mBanner b{display:block}#mBanner .x{margin-left:auto;background:none;border:0;color:var(--mut);font-size:18px;padding:4px 6px}
  #mBanner .go{background:var(--cyn);color:#000;border:0;border-radius:8px;padding:8px 11px;font-weight:700;font-size:12.5px;white-space:nowrap}
}
</style>
<style id="cleanCss">
/* 2026-10-25 owner: "notifications + chat look AI, links not clickable, don't fit the phone". Native-app look:
   flat rows split by hairlines (no boxed cards, no coloured letter avatars, no pill chips, no emoji icons),
   tappable source links, rendered chat text, panels above the phone tab bar. */
#inbox{z-index:170}
.ibHead b{font-weight:700;font-size:17px}
.ibF{gap:18px;padding:0 16px;border-bottom:1px solid var(--line)}
.ibF span{border:0!important;border-radius:0;padding:11px 0 9px;background:none!important;color:#8b9096!important;font-size:13px;font-weight:500;border-bottom:2px solid transparent!important}
.ibF span.on{color:#ececec!important;border-bottom-color:#ececec!important}
#ibList{padding:0 0 30px}
.ibDay{padding:16px 16px 6px;font-size:11px;letter-spacing:.08em;color:#8b9096;text-transform:uppercase;font-weight:600}
.ibCard{display:block;margin:0;padding:12px 16px 13px 28px;border:0;border-bottom:1px solid rgba(255,255,255,.07);border-radius:0;background:none;position:relative}
.ibCard.unread{background:none;border-color:rgba(255,255,255,.07)}
.ibCard:active{transform:none;background:rgba(255,255,255,.04)}
.ibCard .ibDot{display:none}
.ibCard.unread:before{content:"";position:absolute;left:12px;top:19px;width:7px;height:7px;border-radius:50%;background:#4f8cff}
.ibCard.unread .ibT::after{display:none}
.ibTop{font-size:12px;color:#8b9096}
.ibCard .ibT{font-size:14.5px;font-weight:500;color:#ececec;margin:3px 0 2px}
.ibCard.unread .ibT{font-weight:650}
.ibCard .ibP{font-size:13px;color:#9aa0a6}
.ibPush.compact{border-bottom:1px solid var(--line)}
#ibDetail{background:var(--bg,#000)}
.ibDB{padding:18px 18px calc(150px + env(safe-area-inset-bottom))}
.ibDB .meta{font-size:12.5px;color:#8b9096;gap:6px}
.ibDB .chip{background:none!important;color:#8b9096!important;padding:0;font-weight:600;font-size:12.5px}
.ibDB .chip:after{content:" ·"}
.ibDB h3{font-size:21px;font-weight:650;margin:6px 0 14px;color:#ececec}
.ibDB p{font-size:15px;line-height:1.55;color:#d4d6d9}
.ibDB a{color:#6ea2ff;text-decoration:none;word-break:break-word}
.ibDB a.src{display:inline-flex;align-items:center;gap:6px;margin:4px 0 10px;padding:9px 12px;border:1px solid rgba(255,255,255,.12);border-radius:8px;color:#ececec;font-size:13.5px}
.ibDB a.tk{border:0;color:#6ea2ff;font-weight:600}
.ibDF{background:var(--bg,#000);border-top:1px solid rgba(255,255,255,.08);flex-direction:column;gap:8px;padding:12px 16px calc(14px + env(safe-area-inset-bottom))}
.ibDF a,.ibDF button{width:100%;border-radius:10px;padding:13px;font-size:15px;font-weight:600;background:none;border:1px solid rgba(255,255,255,.14);color:#ececec}
.ibDF a.pri{background:#ececec;color:#000;border-color:#ececec}
.ibDF .row{display:flex;gap:8px}.ibDF .row button{flex:1}
/* chat */
#chatFab{background:#16181b;border:1px solid rgba(255,255,255,.14);box-shadow:0 6px 20px rgba(0,0,0,.5);color:#ececec;display:flex;align-items:center;justify-content:center}
#chatFab:hover{transform:none;box-shadow:0 6px 20px rgba(0,0,0,.5);border-color:rgba(255,255,255,.3)}
#chatPanel{background:#0d0e10;border:1px solid rgba(255,255,255,.1);border-radius:12px;box-shadow:0 24px 60px rgba(0,0,0,.6)}
#chatHead{background:none;font-size:15px;font-weight:650;padding:12px 14px}
#chatHead .cico{background:none;border:0;color:#8b9096;padding:6px;line-height:0;cursor:pointer;border-radius:6px}
#chatHead .cico:hover{color:#ececec;background:rgba(255,255,255,.06)}
#chatLog{padding:16px;gap:14px}
.cmsg{font-size:14px;line-height:1.55;border-radius:16px;white-space:normal}
.cmsg.cuser{background:#26282c;color:#ececec;border:0;padding:9px 13px;border-bottom-right-radius:5px;white-space:pre-wrap}
.cmsg.cbot{background:none;border:0;padding:0;max-width:100%;color:#dfe1e4}
.cmsg.cbot p{margin:0 0 9px}.cmsg.cbot p:last-child{margin-bottom:0}
.cmsg.cbot ul{margin:4px 0 10px;padding-left:18px}.cmsg.cbot li{margin:3px 0}
.cmsg.cbot b{color:#fff;font-weight:650}
.cmsg.cbot h4{font-size:14px;margin:12px 0 6px;color:#fff}
.cmsg.cbot a{color:#6ea2ff;text-decoration:none;word-break:break-word}
.cmsg.cerr{color:#ef6461}
#chatInputRow{border-top:1px solid rgba(255,255,255,.08);padding:10px 12px}
#chatInputRow input{background:#16181b;border:1px solid rgba(255,255,255,.1);border-radius:20px;padding:10px 14px;font-size:15px;color:#ececec}
#chatSend{background:#ececec;color:#000;border-radius:50%;width:40px;height:40px;display:flex;align-items:center;justify-content:center}
@media(max-width:700px){
  #chatPanel{position:fixed!important;inset:0!important;width:auto!important;max-width:none!important;height:auto!important;max-height:none!important;border-radius:0;border:0;z-index:175;padding-top:env(safe-area-inset-top)}
  #chatInputRow{padding-bottom:calc(10px + env(safe-area-inset-bottom))}
  #chatFab{width:48px;height:48px}
}
</style>
<style id="alertsPage">
/* 2026-10-26 owner: "phone: dedicated Alerts page in the bottom bar with the others, not a one-side popup; too many chunks of words".
   Phone only: the inbox is a normal full page above the tab bar (no slide-in, no overlay on the bar); list rows = title only;
   detail shows the first few lines, the rest sits under "Show all details". Desktop drawer unchanged. */
#mbar button{position:relative}
.mbN{position:absolute;top:6px;left:calc(50% + 6px);min-width:16px;height:16px;padding:0 4px;border-radius:8px;background:#e5484d;color:#fff;font:700 10px/16px system-ui;font-style:normal;text-align:center}
.mbN.hidden{display:none}
.ibDB details.more{margin-top:6px}
.ibDB details.more summary{cursor:pointer;color:#6ea2ff;font-size:14px;padding:10px 0;list-style:none}
.ibDB details.more summary::-webkit-details-marker{display:none}
@media(max-width:700px){
  #inbox{display:none;transform:none!important;transition:none!important;box-shadow:none;border:0;z-index:140;
    top:0;bottom:calc(58px + env(safe-area-inset-bottom));width:100vw!important}
  #inbox.open{display:flex}
  #inbox>.ibHead>.ibIco{display:none}
  .ibHead{padding:14px 16px 10px}.ibHead b{font-size:22px;font-weight:800}
  .ibCard .ibP{display:none}
  .ibCard .ibT{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;font-size:15.5px;line-height:1.35}
  .ibCard .ibTop{font-size:11.5px}
  .ibPush:not(.compact){padding:10px 16px}
  .ibPush .pushCard .m,.ibPush .pushCard ol{font-size:12.5px}
  .ibDB{padding-bottom:calc(130px + env(safe-area-inset-bottom))}
  .ibDB h3{font-size:19px}
  .ibDB p{font-size:14.5px;line-height:1.45;margin:0 0 7px}
  #ibDetail{padding-top:0}
}
</style>
<style id="phoneLite">
@media(max-width:700px){
  /* 2026-10-28 phone fixes: main column was 76px narrower than the screen (top bar ended mid-screen) */
  .appshell>.main{width:100%!important;flex:1 1 100%!important;min-width:0!important}
  /* Paper Trade summary: 2x2 compact grid instead of 4 tall cards */
  #ptSummary .hero{display:grid!important;grid-template-columns:1fr 1fr!important;gap:8px!important}
  #ptSummary .hero>.panel{padding:12px!important;min-width:0}
  #ptSummary .hero .big,#ptSummary .hero .num{font-size:22px!important}
  /* finished scan: hide the 6-step progress strip (only useful while running) */
  #scanPipe:not(:has(.pipe-step:not(.done))){display:none!important}
  /* Paper filters: label | select rows instead of a wrapped jumble; market filter hidden (each market is its own page) */
  #page-paper .panel:has(#ptRange){display:grid!important;grid-template-columns:auto 1fr;gap:8px 10px;align-items:center}
  #page-paper .panel:has(#ptRange) select{min-width:0!important;width:100%}
  #page-paper .panel:has(#ptRange) label:has(+#ptMarket),#ptMarket{display:none!important}
  #ptCustomRange:not(.hidden){grid-column:1/-1}
  #ptCount{grid-column:1/-1;margin-left:0!important}
}
#mBrain{display:none}
/* 2026-10-25 PHONE = ESSENTIALS ONLY (owner: "phone only important things, direct, urgent; everything else is on the laptop").
   Desktop (>700px) unchanged. Everything hidden here is still on the laptop. */
@media(max-width:700px){
  .deskOnly{display:none!important}
  /* Market Brain card on phone Home (2026-10-25 owner: "i want the market brain") */
  #mBrain{display:block!important;background:#0d0e10;border:1px solid rgba(255,255,255,.08);border-radius:6px;padding:14px 16px;margin:4px 0 14px;color:#e6e7e9;cursor:pointer}
  #mBrain:empty{display:none!important}
  #mBrain .mbK{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:#8b9096}
  #mBrain .mbS{font-size:18px;font-weight:700;margin:2px 0 4px}
  #mBrain .mbP{font-size:13.5px;line-height:1.4}
  #mBrain .mbQ{display:flex;gap:16px;margin:10px 0 6px;font-variant-numeric:tabular-nums}
  #mBrain .mbQ i,#mBrain .mbL i{font-style:normal;color:#8b9096;font-size:11px;display:block}
  #mBrain .mbL i{display:inline;margin-right:8px;text-transform:uppercase;letter-spacing:.06em}
  #mBrain .mbR{font-size:12.5px;color:#c9ccd1;margin-bottom:6px}
  #mBrain .mbL{font-size:12.5px;margin-top:3px}
  #mBrain .mbM{font-size:12px;color:#8b9096;margin-top:8px;text-align:right}
  /* menu: no developer / demo / voices pages on the phone */
  .navtab[data-page="voices"],.navtab[data-page="fund"],.navtab[data-page="devlab"],.navtab[data-page="scenario"],.navtab[data-page="strategy"],.navtab[data-page="perf"]{display:none!important}
  #clock,#conn{display:none!important}
  h2 .sub,h2 .m,.evsub{display:none!important}
  /* dashboard: portfolio + positions only */
  #dwBtn,#dwPanel,section.dw[data-w="today"],section.dw[data-w="market"],section.dw[data-w="bench"],section.dw[data-w="rotation"],section.dw[data-w="allocation"]{display:none!important}
  #dwBtn{display:none!important} #page-dash>div:has(>#dwBtn){display:none!important}
  /* position cards: verdict + P&L, no chart, no fine print */
  .pcard>.lbl,.pcard [id^="pchart-"]{display:none!important}
  .pcard [id^="hv-"] .flagbox>.m,.pcard [id^="hv-"] .flagbox>div:last-child{display:none!important}
  .pcard [id^="hv-"] .flagbox>b{display:block;font-size:17px!important;margin-bottom:2px}
  .pcard [id^="hv-"] .flagbox>ol{display:block!important;margin:6px 0 0 16px!important;font-size:13px!important}
  .pcard [id^="hv-"] .flagbox>ol li:nth-child(n+3){display:none}
  .pcard .phead .btn{display:none!important}
  .pcard .phead .m{font-size:12px}
  #hero>.panel:nth-child(n+3){display:none!important}
  .evcard .evr li:nth-child(n+2),.evcard ul li:nth-child(n+2){display:none!important}
  /* Morning Scan: just today's picks (+ Run button) */
  #page-scan>.panel.edge>div:not(#scanProg):not(:has(#scanBtn)){display:none!important}
  #scanCustomFields,#hzBar,#longBox,#scanForming,#scanLog{display:none!important}
  .sigcard details.pall{display:none!important}
  /* Research: Analyse + report only */
  #pcBtn,#bcBtn,#rMeta{display:none!important}
  /* Paper: summary + list, no filter bar */
  #ptBreakdown{display:none!important}
}
</style>
<style id="phoneFlow">
/* 2026-10-28 phone convenience + fluency (ui-ux-pro-max pass) */
@media(max-width:700px){
  /* 2026-10-30 scan cards were 419px wide inside a 359px column (horizontal scroll on the Scan tab) */
  #page-scan [id^="cardwrap-"],#page-scan .sigcard,#page-scan .evcard{box-sizing:border-box;max-width:100%;min-width:0;padding-left:0;padding-right:0}
  #page-scan .ptop,#page-scan .pgrid,#page-scan .pcell,#page-scan .pconv{min-width:0;max-width:100%}
  #page-scan .pgrid{grid-template-columns:repeat(3,minmax(0,1fr))!important}
  #page-scan .pval{overflow-wrap:anywhere}
  html,body{overflow-x:hidden}
  /* touch: no 300ms delay, no grey flash, clear press feedback, iOS never zooms into inputs (<16px triggers zoom) */
  a,button,.btn,.navtab,#mbar button,.pcard,.sigcard,.evcard,.chip{touch-action:manipulation;-webkit-tap-highlight-color:transparent}
  input,select,textarea{font-size:16px!important}
  #mbar button:active,.btn:active,.pcard:active,#tbChat:active{opacity:.6;transition:opacity .08s}
  [id^="page-"]:not(.hidden){animation:pfIn .18s ease-out}
  @keyframes pfIn{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}
  @media(prefers-reduced-motion:reduce){[id^="page-"]:not(.hidden){animation:none}}
  /* top bar: the Alerts tab already carries the badge -> no second bell; chat moves up here (the floating bubble covered numbers) */
  #bellBtn,#chatFab{display:none!important}
  #tbChat{display:flex;align-items:center;justify-content:center;width:40px;height:40px;flex:0 0 40px;border-radius:10px;border:1px solid #2a2c30;background:#0d0e10;color:#e6e7e9}
  /* Home: money first, compact */
  section.dw[data-w="portfolio"]>h2{display:none!important}
  #hero{display:grid!important;grid-template-columns:1fr 1fr!important;gap:8px!important}
  #hero>.panel{padding:12px!important;min-width:0;margin:0!important}
  #hero .big{font-size:24px!important;line-height:1.15}
  #hero .sub{font-size:11px!important}
  #mBrain{margin:12px 0!important}
  #mBrain .mbR,#mBrain .mbL{display:none}
  #mBrain .mbP{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
  section.dw[data-w="positions"]>h2{display:flex;align-items:center;justify-content:space-between;font-size:15px!important;margin:6px 0 8px!important}
  section.dw[data-w="positions"]>h2::after{display:none}
  /* position cards: one glance row; tap to open the plan */
  .pcard{padding:12px 14px!important;cursor:pointer}
  .pcard .phead{display:grid!important;grid-template-columns:1fr auto;align-items:baseline;gap:2px 10px}
  .pcard .phead>div:first-child{min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .pcard .phead .ptk{font-size:16px}
  .pcard .phead .m:not(:last-child){display:none}
  .pcard [id^="hv-"]{margin-top:6px!important}
  .pcard [id^="hv-"] .flagbox{position:relative;padding:8px 26px 8px 10px!important}
  .pcard [id^="hv-"] .flagbox::after{content:"";position:absolute;right:10px;top:13px;width:7px;height:7px;border-right:1.6px solid #8b9096;border-bottom:1.6px solid #8b9096;transform:rotate(45deg);transition:transform .2s}
  .pcard.open [id^="hv-"] .flagbox::after{transform:rotate(-135deg);top:16px}
  .pcard [id^="hv-"] .flagbox>b{display:inline-block!important;font-size:14px!important;margin:0 8px 0 0!important}
  .pcard:not(.open) [id^="hv-"] .flagbox>div{display:none!important}
  .pcard:not(.open) [id^="hv-"] .flagbox>div:first-of-type{display:-webkit-box!important;-webkit-line-clamp:1;-webkit-box-orient:vertical;overflow:hidden;font-size:12.5px;color:#aab0b7;margin-top:2px}
  .pcard:not(.open) [id^="hv-"] .flagbox>ol{display:none!important}
  .pcard.open [id^="hv-"] .flagbox>ol li:nth-child(n+3){display:list-item!important}
  /* Research: one big search + one-tap chips for your stocks */
  #page-research #rTicker{width:100%!important;height:46px}
  #page-research .panel>div:first-child>div:first-child{flex:1 1 100%}
  #page-research #rBtn{flex:1;height:44px}
  #rQuick{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
  #rQuick span{padding:8px 12px;border:1px solid #2a2c30;border-radius:999px;font-size:13px;font-weight:700;color:#e6e7e9;cursor:pointer}
  #rQuick i{width:100%;font-style:normal;font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:#8b9096}
}
@media(max-width:700px){
  #hero .kv{display:none!important}
  #hero .sub{display:-webkit-box!important;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
  #hero .lbl{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  section.dw[data-w="positions"]>h2{justify-content:flex-start!important}
  section.dw[data-w="positions"]>h2 #mhOpen{margin-left:auto!important}
  .pcard [id^="hv-"] .flagbox>b.m{display:inline-block!important;color:#e6e7e9!important}  /* HOLD verdicts were invisible (.flagbox>.m hidden) */
  #page-scan>.panel.edge:has(#scanBtn){background:none!important;border:0!important;padding:0!important;margin:0 0 10px!important;box-shadow:none!important}
  #page-scan>.panel.edge:has(#scanBtn)::before{display:none!important}
  #scanBtn{width:100%;height:42px;justify-content:center}
}
.ibCard:not(.unread) .ibT{font-weight:500;color:#aab0b7}
@media(min-width:701px){#tbChat,#rQuick{display:none!important}}
</style>
<style id="modeCss">
/* 2026-10-27 SIMPLE / PRO modes (desktop). Pro = the full app as before; Simple = one direct "what to do" page. */
.simpleOnly{display:none}
#modeBtn{width:auto;padding:0 8px;font-size:12px;letter-spacing:.02em}
#page-simple{max-width:880px;margin:0 auto;padding:6px 4px 40px}
.sm-mood{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;padding:4px 0 18px;border-bottom:1px solid rgba(255,255,255,.08)}
.sm-mood b{font-size:12px;letter-spacing:.12em;color:#aab0b7}
.sm-mood span{font-size:15px;color:#e6e7e9}
.sm-h{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:#8b9096;margin:26px 0 8px}
.sm-row{display:grid;grid-template-columns:90px 120px 1fr auto;gap:14px;align-items:center;padding:13px 0;border-bottom:1px solid rgba(255,255,255,.07)}
.sm-tk{font-size:18px;font-weight:700;letter-spacing:.01em}
.sm-act{font-size:13px;font-weight:800;letter-spacing:.08em}
.sm-act.sell{color:#ef4444}.sm-act.trim{color:#f2b90d}.sm-act.add{color:#22c55e}.sm-act.hold{color:#aab0b7}
.sm-step{font-size:13.5px;color:#c9ccd1}
.sm-pnl{font-size:14px;font-variant-numeric:tabular-nums;text-align:right}
.sm-pnl small{display:block;color:#8b9096;font-size:11.5px}
.sm-pick{display:grid;grid-template-columns:90px 70px repeat(3,1fr);gap:14px;align-items:center;padding:13px 0;border-bottom:1px solid rgba(255,255,255,.07)}
.sm-pick i{display:block;font-style:normal;font-size:10.5px;letter-spacing:.1em;color:#8b9096;text-transform:uppercase}
.sm-pick b{font-size:15px;font-variant-numeric:tabular-nums}
.sm-urg{padding:12px 0;border-bottom:1px solid rgba(255,255,255,.07);font-size:14.5px;cursor:pointer}
.sm-urg time{color:#8b9096;font-size:12px;margin-right:10px}
.sm-empty{color:#8b9096;font-size:14px;padding:10px 0}
/* terminal */
.trmBar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:0 0 10px;font-size:13px}
.trmBar .sp{flex:1}
.trmBar select,.trmBar button{background:#0d0e10;color:#e6e7e9;border:1px solid #2a2c30;border-radius:6px;padding:5px 9px;font-size:12.5px}
.trmTog{cursor:pointer;padding:4px 10px;border:1px solid #2a2c30;border-radius:6px;color:#8b9096;user-select:none}
.trmTog.on{color:#fff;border-color:#555}
.trmGrid{display:flex;gap:12px;height:calc(100vh - 190px);min-height:520px}
.calChips{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 10px}
.calChips span{cursor:pointer;user-select:none;padding:5px 11px;border:1px solid #2a2c30;border-radius:999px;color:#8b9096;font-size:12.5px}
.calChips span.on{color:#fff;border-color:#6b7076;background:#15171a}
.calChips span i{font-style:normal;color:#6b7076;margin-left:5px;font-size:11px}
.chSearch{position:relative;flex:1;min-width:260px;max-width:520px}
.chSearch input{width:100%;background:#000;color:#fff;border:1px solid #2a2c30;border-radius:6px;padding:7px 10px;font-size:13px}
#chSug{position:absolute;left:0;right:0;top:100%;background:#0d0e10;border:1px solid #2a2c30;border-radius:6px;z-index:50;max-height:300px;overflow:auto;margin-top:2px}
#chSug div{padding:7px 10px;cursor:pointer;font-size:12.5px;color:#aab0b7;border-bottom:1px solid #15171a}
#chSug div:hover,#chSug div.act{background:#15171a}#chSug b{color:#fff;margin-right:6px}
.chHold{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:0 0 10px;font-size:12px;color:#8b9096}
.chHold span.c{cursor:pointer;padding:3px 9px;border:1px solid #2a2c30;border-radius:6px;color:#e6e7e9;font-weight:700}
.chHold span.c:hover{border-color:#6b7076}.chHold span.c.on{background:#15171a;border-color:#6b7076}
.chMain{background:#0d0e10;border:1px solid #1f2125;border-radius:6px;padding:10px}
.trmEv .k.voice{color:#c084fc}.trmEv .k.gov,.trmEv .k.policy{color:#5cc8ff}.trmEv .k.prediction,.trmEv .k.scenario{color:#f2b90d}
.trmP{background:#0d0e10;border:1px solid #1f2125;border-radius:6px;overflow:auto;min-width:0}
.trmP h4{margin:0;padding:9px 12px;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:#8b9096;border-bottom:1px solid #1f2125;position:sticky;top:0;background:#0d0e10;z-index:2}
#trmCal{flex:1}
#trmFeed{width:460px;resize:horizontal;min-width:260px;max-width:60%}
.trmAct{float:right;display:inline-flex;gap:6px}.trmAct button{font-size:11px;padding:3px 8px;background:transparent;border:1px solid rgba(255,255,255,.18);color:inherit;border-radius:5px;cursor:pointer}
.trmDesks{display:flex;flex-wrap:wrap;gap:4px 12px;padding:4px 0 8px;border-bottom:1px solid rgba(255,255,255,.08);margin-bottom:6px}.trmDesks span{font-size:12px;opacity:.6;cursor:pointer;padding:2px 0}.trmDesks span.on{opacity:1;border-bottom:2px solid currentColor}
.trmPrefs{padding:6px 0}.trmFd.unr::before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:#4c8dff;margin-right:6px}.trmFd small{display:block;opacity:.55;font-size:11.5px;margin:2px 0 0 0;line-height:1.35;white-space:normal}
#trmChartGrid{display:grid;gap:10px}
#trmChartGrid.n1{grid-template-columns:1fr}#trmChartGrid.n2{grid-template-columns:1fr 1fr}#trmChartGrid.n2{grid-template-columns:1fr 1fr}#trmChartGrid.n4{grid-template-columns:1fr 1fr}
.trmC{border:1px solid #1f2125;border-radius:6px;padding:8px;background:#0a0b0c;min-width:0}
.trmCH{display:flex;gap:8px;align-items:center;margin-bottom:6px;flex-wrap:wrap}
.trmT{width:92px;background:#000;color:#fff;border:1px solid #2a2c30;border-radius:5px;padding:4px 7px;font-weight:700;text-transform:uppercase}
.trmBias{font-size:11.5px;font-weight:800;letter-spacing:.1em}
.trmBias.LONG{color:#22c55e}.trmBias.SHORT{color:#ef4444}.trmBias.NEUTRAL{color:#aab0b7}
.trmPx{font-size:12.5px;color:#aab0b7;font-variant-numeric:tabular-nums}
.trmEx{font-size:12px;color:#aeb3ba;line-height:1.5;margin-top:6px}
.trmEx li{margin:1px 0}
.trmLeg{font-size:10.5px;color:#8b9096;margin-bottom:2px}
.trmDay{padding:7px 12px 2px;font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:#8b9096}
.trmEv{display:grid;grid-template-columns:48px 1fr;gap:8px;padding:6px 12px;border-bottom:1px solid #15171a;font-size:12.5px}
.trmEv time{color:#8b9096;font-variant-numeric:tabular-nums}
.trmEv .k{font-size:10.5px;letter-spacing:.1em;color:#8b9096;text-transform:uppercase}
.trmEv.mine{background:rgba(242,185,13,.07)}
.trmEv small{display:block;color:#8b9096}
.trmEv{cursor:pointer}.trmEv:hover{background:#121417}
.trmEv .pdf{font-size:10px;color:#5cc8ff;margin-left:6px;letter-spacing:.06em}
.trmDay.past{margin-top:10px;border-top:1px solid #1f2125;padding-top:10px}
.trmDay b{color:#e6e7e9;font-weight:700}
.trmFd .tk{color:#e6e7e9;font-weight:700;margin-right:4px}
#trmTA{margin-top:12px;border-top:1px solid #1f2125;padding-top:10px}
#trmTA h5{margin:0 0 8px;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:#8b9096;font-weight:600}
.taBar{display:flex;gap:6px;margin-bottom:8px}
.taBar select,.taBar input,.taBar button{background:#000;color:#e6e7e9;border:1px solid #2a2c30;border-radius:6px;padding:6px 9px;font-size:12.5px}
.taBar input{flex:1;min-width:0}
.taChips{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px}
.taChips span{cursor:pointer;font-size:11.5px;padding:4px 9px;border:1px solid #2a2c30;border-radius:14px;color:#aab0b7}
.taChips span:hover{color:#fff;border-color:#555}
.taA{border-left:2px solid #2a2c30;padding:2px 0 2px 12px;margin:8px 0;font-size:13px;line-height:1.6;color:#d5d8dc}
.taA b.q{display:block;color:#fff;margin-bottom:2px}
.taA i{display:block;color:#8b9096;font-style:normal;font-size:12px;margin-top:3px}
.taA .g{color:#22c55e}.taA .r{color:#ef4444}.taA .y{color:#f2b90d}

.trmFd{padding:8px 12px;border-bottom:1px solid #15171a;font-size:12.5px;cursor:pointer}
.trmFd time{color:#8b9096;font-size:11px;margin-right:6px}
.trmFd .d{font-size:10px;letter-spacing:.1em;text-transform:uppercase;margin-right:6px}
@media(min-width:701px){
  body.mode-simple .navtab:not([data-page="simple"]):not([data-page="research"]),body.mode-simple .navgrp{display:none!important}
  body.mode-simple .simpleOnly{display:block}
  body:not(.mode-simple) .simpleOnly{display:none!important}
  body.mode-simple .proOnly{display:none!important}
}
@media(max-width:700px){ #modeBtn,.simpleOnly,.proOnly,#page-simple,#page-terminal,#page-charts{display:none!important} }
@media(max-width:700px){
.ibDH{padding:6px 8px!important;gap:4px}
.ibDH .ibIco{min-width:52px;min-height:52px;display:inline-flex;align-items:center;justify-content:center;border-radius:12px}
.ibDH b{font-size:16px!important}
}
</style>
<style id="cockpitCss">
#page-simple{max-width:1220px!important}
.ck{color:#e6e7e9}
.ck-acct{display:grid;grid-template-columns:repeat(4,1fr);gap:0;border:1px solid rgba(255,255,255,.08);border-radius:8px;overflow:hidden;margin:4px 0 14px}
.ck-acct>div{padding:14px 18px;border-right:1px solid rgba(255,255,255,.07)}
.ck-acct>div:last-child{border-right:0}
.ck-acct i{display:block;font-style:normal;font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:#8b9096}
.ck-acct b{display:block;font-size:24px;font-weight:700;font-variant-numeric:tabular-nums;margin-top:4px}
.ck-acct small{color:#8b9096;font-size:12px}
.ck-mood{display:flex;gap:10px;align-items:baseline;padding:2px 2px 14px;border-bottom:1px solid rgba(255,255,255,.08)}
.ck-mood b{font-size:11px;letter-spacing:.14em;color:#8b9096}.ck-mood span{font-size:14.5px}
.ck-grid{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(300px,1fr);gap:28px;margin-top:6px}
.ck-h{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:#8b9096;margin:22px 0 10px;display:flex;justify-content:space-between}
.ck-h span{letter-spacing:.04em;text-transform:none;color:#6b7076}
.ck-todo{display:flex;gap:14px;padding:14px 0;border-bottom:1px solid rgba(255,255,255,.07)}
.ck-n{flex:0 0 26px;height:26px;border-radius:50%;border:1px solid rgba(255,255,255,.18);display:flex;align-items:center;justify-content:center;font-size:12.5px;color:#aab0b7;margin-top:2px}
.ck-body{flex:1;min-width:0}
.ck-top{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
.ck-top b{font-size:16px}
.ck-tag{font-size:10.5px;font-weight:800;letter-spacing:.09em;padding:2px 7px;border-radius:3px;border:1px solid currentColor}
.ck-tag.sell{color:#ef4444}.ck-tag.trim{color:#f2b90d}.ck-tag.add{color:#22c55e}.ck-tag.earn{color:#5cc8ff}.ck-tag.hold{color:#8b9096}
.ck-pos{margin-left:auto;font-size:12.5px;color:#8b9096;font-variant-numeric:tabular-nums}.ck-pos em{font-style:normal}
.ck-why{font-size:13.5px;color:#c9ccd1;margin-top:5px;line-height:1.45}
.ck-mm{margin-top:9px;background:#111316;border:1px solid rgba(255,255,255,.07);border-radius:6px;padding:8px 12px}
.ck-mmh{font-size:10.5px;letter-spacing:.12em;text-transform:uppercase;color:#f59e0b;display:flex;justify-content:space-between;align-items:center}
.ck-mmh button{background:none;border:1px solid rgba(255,255,255,.15);color:#aab0b7;font-size:11px;border-radius:4px;padding:2px 8px;cursor:pointer;text-transform:none;letter-spacing:0}
.ck-mm ol{margin:6px 0 2px 18px;padding:0}.ck-mm li{font-size:13px;color:#e6e7e9;margin:3px 0;font-variant-numeric:tabular-nums}
.ck-links{display:flex;gap:16px;margin-top:8px}.ck-links a{font-size:12.5px;color:#5cc8ff;text-decoration:none}
.ck-fine{display:grid;grid-template-columns:70px 64px 1fr auto;gap:12px;align-items:center;padding:9px 0;border-bottom:1px solid rgba(255,255,255,.06);font-size:13px}
.ck-fine b{cursor:pointer}.ck-fl{color:#aab0b7;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.ck-fine em{font-style:normal;font-variant-numeric:tabular-nums}
.ck-idea{padding:14px 0;border-bottom:1px solid rgba(255,255,255,.07)}
.ck-tk{font-size:17px;cursor:pointer}.ck-nm{color:#8b9096;font-size:13px}.ck-conv{margin-left:auto;font-size:12.5px;color:#aab0b7}
.ck-lv{display:grid;grid-template-columns:repeat(5,1fr);margin-top:10px;border-top:1px solid rgba(255,255,255,.06);border-bottom:1px solid rgba(255,255,255,.06)}
.ck-lv>div{padding:8px 10px;border-right:1px solid rgba(255,255,255,.06)}.ck-lv>div:last-child{border-right:0}
.ck-lv i{display:block;font-style:normal;font-size:10.5px;letter-spacing:.1em;text-transform:uppercase;color:#8b9096}.ck-lv b{font-size:15px;font-variant-numeric:tabular-nums}.ck-lv small{display:block;color:#8b9096;font-size:11px}
.ck-br{color:#8b9096}.ck-warn{font-size:12.5px;color:#f2b90d;margin-top:6px}
.ck-card{border:1px solid rgba(255,255,255,.08);border-radius:8px;padding:14px 16px;margin-top:22px}
.ck-side .ck-card:first-child{margin-top:16px}
.ck-ch{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:#8b9096;margin-bottom:10px}
.ck-ask{display:flex;gap:8px}.ck-ask input{flex:1;min-width:0;background:#111316;border:1px solid rgba(255,255,255,.12);border-radius:6px;padding:9px 11px;color:#e6e7e9;font-size:13.5px}
.ck-ask button{background:#e6e7e9;color:#0b0c0e;border:0;border-radius:6px;padding:0 14px;font-weight:700;cursor:pointer}
.ck-chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}.ck-chips span{font-size:12px;color:#aab0b7;border:1px solid rgba(255,255,255,.12);border-radius:14px;padding:4px 10px;cursor:pointer}
.ck-chips span:hover{color:#fff;border-color:rgba(255,255,255,.3)}
.ck-wk{display:flex;gap:12px;padding:8px 0;border-bottom:1px solid rgba(255,255,255,.06)}.ck-wk:last-child{border-bottom:0}
.ck-d{flex:0 0 66px;font-size:12px;color:#5cc8ff;padding-top:2px}.ck-wk b{display:block;font-size:13px;font-weight:600}.ck-wk small{color:#8b9096;font-size:12px}
.ck-xl{font-size:13px;color:#c9ccd1;padding:6px 0;border-bottom:1px solid rgba(255,255,255,.05);line-height:1.45}.ck-xl:last-child{border-bottom:0}.ck-xl.urg{color:#ff8a8a}
.ck-fix{margin-top:8px;font-size:13px;color:#f2b90d}
.ck-mem{font-size:12.5px;color:#9aa0a6;margin-top:6px;line-height:1.45}.ck-mem b{font-size:10.5px;letter-spacing:.1em;text-transform:uppercase;color:#5cc8ff;margin-right:6px;font-weight:700}
.ck-sub{font-size:11.5px;color:#6b7076;margin-top:6px}
.ck-foot{font-size:11.5px;color:#6b7076;margin-top:26px;padding-top:12px;border-top:1px solid rgba(255,255,255,.06)}
@media(max-width:1000px){.ck-grid{grid-template-columns:1fr}.ck-acct{grid-template-columns:repeat(2,1fr)}.ck-lv{grid-template-columns:repeat(3,1fr)}}
</style>
</head><body>

<div class="appshell">
<aside class="sidebar">
  <div class="brand" title="XANTHUM" role="img" aria-label="XANTHUM">
    <img src="/logo.png" width="30" height="30" alt="XANTHUM" style="display:block;object-fit:contain">
  </div>
  <div class="navtabs">
    <div class="navgrp" data-i18n="nav.grp.decide">Decide</div>
    <div class="navtab" data-page="signals">Signals</div>
    <div class="navtab simpleOnly" data-page="simple">Today</div>
    <div class="navtab on" data-page="dash" data-i18n="nav.dash">Dashboard</div>
    <div class="navtab" data-page="pm">Portfolio Manager</div>
    <div class="navtab" data-page="scan" data-i18n="nav.scan">Morning Scan</div>
    <div class="navtab" data-page="research" data-i18n="nav.research">Research</div>
    <div class="navtab proOnly" data-page="terminal">Calendar</div>
    <div class="navtab proOnly" data-page="charts">Charts</div>
    <div class="navgrp" data-i18n="nav.grp.markets">Markets</div>
    <div class="navtab" data-page="pulse" data-i18n="nav.pulse">Market Pulse</div>
    <div class="navtab" data-page="voices" data-i18n="nav.vps">Voices · Prediction · Scenarios</div>
    <div class="navtab" data-page="bursawatch" data-i18n="nav.bursa">Bursa Watch</div>
    <div class="navgrp" data-i18n="nav.grp.track">Track</div>
    <div class="navtab" data-page="paper" data-i18n="nav.paper">Paper Trade</div>
    <div class="navtab" data-page="history" data-i18n="nav.history">History</div>
    <!-- 2026-10-25 owner: "Chatbots" (Telegram send history) tab removed — the bell inbox shows every alert -->
    <div class="navtab" data-page="fund">🧠 Grok</div>
    <div class="navtab" data-page="devlab">🛠 Developer Lab</div>
  </div>
  <div class="navsp"></div>
  <div class="sbctl"><span id="mkFlags"></span><span class="sep"></span>
    <button class="themeBtn sym" id="modeBtn" data-notr title="Simple = just what to do. Pro = everything." onclick="toggleMode()">Simple</button>
    <button class="themeBtn sym" id="themeBtn" title="Dark / light">☾</button>
    <button class="themeBtn sym" id="fxBtn" data-notr title="Show profit &amp; totals in US dollars or Malaysian ringgit" onclick="fxToggle()" style="display:none">$</button>
    <button class="themeBtn sym" id="langBtn" data-notr title="English / 中文">中文</button>
  </div>
</aside>

<div id="inbox" role="dialog" aria-label="Notifications"><div class="ibHead"><button class="ibIco" onclick="inboxToggle(false)" aria-label="Close"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M15 18l-6-6 6-6"/></svg></button><b>Alerts</b><button class="ibTxt" onclick="inboxReadAll()">Mark all read</button></div>
<div class="ibPush" id="ibPush"></div><div id="ibPrefs" class="hidden" style="padding:10px 14px;border-bottom:1px solid rgba(255,255,255,.08)"></div><div class="ibF" id="ibF"></div><div id="ibList"><div class="m" style="padding:12px">Loading…</div></div>
<div id="ibDetail" aria-live="polite"></div></div>
<div id="toasts"></div>
<nav id="mbar" aria-label="Main">
  <button data-go="dash"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/></svg>Home</button>
  <button data-go="signals"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/></svg>Signals</button>
  <button data-go="research"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>Research</button>
  <button data-go="alerts"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/></svg>Alerts<i id="mbN" class="mbN hidden">0</i></button>
  <button data-go="more"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 7h16M4 12h16M4 17h16"/></svg>More</button>
</nav>
<div class="main">
<header class="topbar">
  <img class="tbLogo" src="/logo.png" alt="XANTHUM" onclick="mGo('dash')">
  <div class="qsWrap"><input id="qsBox" placeholder="Search any stock — e.g. nvidia, 1155, 0700" autocomplete="off" spellcheck="false" aria-label="Search any stock"><div id="qsSug" class="qsSug hidden"></div></div>
  <button id="bellBtn" class="bellBtn" title="Notifications" aria-label="Notifications" onclick="inboxToggle()"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/></svg><span id="bellN" class="bellN hidden">0</span></button>
  <div class="clock" id="clock">--:--:--</div>
  <div id="conn"></div>
</header>

<div id="mBanner" class="hidden"></div>
<div class="wrap">

<!-- ================= SIGNALS (2026-11-10: detected / recommends / reasons) ================= -->
<div id="page-signals" class="hidden">
  <h2>Signals <span class="sub" id="sigSub"></span></h2>
  <div id="sigBox"><div class="empty"><span class="spin"></span> loading…</div></div>
</div>

<!-- ================= DASHBOARD ================= -->
<div id="page-dash">
  <div id="mBrain" onclick="mGo('signals')"></div>
  <div style="display:flex;justify-content:flex-end;margin:-4px 0 -8px"><button class="btn sm" id="dwBtn" title="Customise dashboard">Customise</button></div>
  <div id="dwPanel" class="panel hidden" style="margin:10px 0"></div>
  <div id="dwGrid">
  <section class="dw" data-w="today"><h2>Today </h2>
  <div id="todayStrip" class="scnnow"><div class="empty"><span class="spin"></span> loading today's picture…</div></div></section>
  <section class="dw" data-w="market"><h2>Market Review </h2>
  <div id="mktReview"><div class="empty"><span class="spin"></span> loading…</div></div></section>

  <section class="dw" data-w="bench"><h2>Scoreboard vs the index <span class="m" id="benchSub" style="margin-left:8px;font-weight:400"></span></h2>
  <div id="benchBox" class="panel"><div class="empty"><span class="spin"></span> loading…</div></div></section>

  <section class="dw" data-w="rotation"><h2>Money Rotation <span class="m" id="rotSub" style="margin-left:8px;font-weight:400"></span></h2>
  <div id="rotBox" class="panel"><div class="empty"><span class="spin"></span> loading…</div></div></section>

  <section class="dw" data-w="portfolio"><h2>Portfolio </h2>
  <div class="hero" id="hero"><div class="panel edge cyn"><div class="empty"><span class="spin"></span> loading…</div></div></div></section>

  <section class="dw" data-w="positions"><h2>Your Positions <button class="btn sm" id="mhOpen" style="margin-left:10px;vertical-align:middle">＋ Add holding</button></h2>
  <div id="mhForm" class="panel hidden" style="margin-bottom:10px">
    <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end">
      <div style="position:relative;min-width:260px;flex:1">
        <label class="m">Stock</label>
        <input id="mhTicker" autocomplete="off" placeholder="type a ticker or name — e.g. nv" style="width:100%">
        <div id="mhSug" class="panel hidden" style="position:absolute;z-index:50;left:0;right:0;top:100%;margin-top:2px;padding:4px;max-height:260px;overflow:auto"></div>
      </div>
      <div><label class="m">Shares</label><input id="mhQty" type="number" step="any" placeholder="e.g. 10" style="width:110px"></div>
      <div><label class="m">Average cost</label><input id="mhCost" type="number" step="any" placeholder="price paid" style="width:120px"></div>
      <button class="btn mag" id="mhAdd">Add</button>
      <button class="btn" id="mhCancel">Cancel</button>
    </div>
    <div id="mhMsg" class="m" style="margin-top:6px"></div>
  </div>
  <div id="positions"><div class="empty"><span class="spin"></span> loading…</div></div></section>

  <section class="dw" data-w="allocation"><h2>Asset Allocation &amp; Risk </h2>
  <div id="allocation"><div class="empty"><span class="spin"></span> loading…</div></div></section>
  </div>
</div>

<!-- ================= MORNING SCAN ================= -->
<div id="page-pm" class="hidden">
  <h2>Portfolio Manager</h2>
  <div id="pmHold"><div class="empty"><span class="spin"></span> loading…</div></div>
  <div id="pmSlot" style="margin-top:22px"></div>
</div>
<div id="page-scan" class="hidden">
  <h2>Morning Scan </h2>
  <div class="panel edge mag">
    <div style="display:flex;gap:8px;margin-bottom:11px">
      <button class="btn sm on" id="scanModeGeneral" data-scanmode="general">General</button>
      <button class="btn sm" id="scanModeCustom" data-scanmode="custom">Custom</button>
    </div>
    <div style="display:flex;gap:11px;align-items:center;flex-wrap:wrap">
      <select id="scanMode">
        <option value="buy" selected>Buy ideas only</option>
        <option value="short">Short ideas only</option>
        <option value="both">Both</option>
      </select>
      <label class="m">Market <select id="scanMarket">
        <option value="US" selected>US market</option>
        <option value="HK">Hong Kong market</option>
        <option value="MY">Malaysia market</option>
      </select></label>
    </div>
    <div id="scanCustomFields" class="hidden" style="gap:11px;align-items:center;flex-wrap:wrap;margin-top:10px">
      <label class="m">Risk <select id="scanRisk">
        <option value="low">Low — fewer, higher-conviction setups</option>
        <option value="medium" selected>Medium — default</option>
        <option value="high">High — more, looser setups</option>
      </select></label>
      <label class="m">Max hold <input type="number" id="scanMaxHold" placeholder="days" style="width:70px"></label>
      <label class="m">Sector <input type="text" id="scanSector" placeholder="e.g. Technology" style="width:150px"></label>
    </div>
    <div style="margin-top:10px;display:flex;gap:10px;align-items:center">
      <button class="btn mag" id="scanBtn">▶ Run Morning Scan</button>
      <button class="btn red hidden" id="scanStopBtn">■ Stop</button>
      <button class="btn hidden" id="scanResumeBtn"></button>
    </div>
    <div id="scanProg" class="hidden">
      <div class="pipe" id="scanPipe"></div>
      <div class="pipe-log" id="scanLog"></div>
    </div>
  </div>
  <div class="hzbar" id="hzBar" style="margin-top:13px">
    <span class="m">Show</span>
    <div class="mxseg" id="hzSeg"><button data-hz="all" class="on">All</button><button data-hz="short">Short-term · swing 3–20 days</button><button data-hz="long">Long-term · 3–6 months</button></div>
  </div>
<div class="cards hz-short" id="scanCards" style="margin-top:13px"></div>
  <div id="longBox" class="hz-long" style="margin-top:22px"></div>
  <div id="scanForming" class="hz-short" style="margin-top:16px"></div>
  <div style="margin:26px 0 10px"><div class="evh">Also flagged today</div><div class="evsub">Insider buys, voices you follow, research picks</div><div id="engineEvents" style="margin-top:12px"><div class="empty">loading…</div></div></div>
  <div class="panel deskOnly" style="margin-top:16px">
    <div class="scnrow"><div class="lbl" style="margin:0">Special setups · insider cluster buys + post-earnings drift</div>
      <span style="flex:1"></span><button class="btn sm" id="ssBtn">Find special setups</button></div>
    <div id="ssResult" class="m" style="margin-top:8px">Two idea sources the chart scan misses: several insiders buying their own stock, and strong earnings beats that are holding their gap. Free data, runs only when you click.</div>
  </div>
</div>

<!-- ================= RESEARCH ================= -->
<div id="page-research" class="hidden">
  <h2>Research any ticker</h2>
  <div class="panel edge cyn">
    <div style="display:flex;gap:11px;align-items:center;flex-wrap:wrap">
      <div style="position:relative">
        <input type="text" id="rTicker" placeholder="type a name or ticker — e.g. maybank, apple, NVDA" autocomplete="off">
        <div id="rSug" class="sug hidden"></div>
      </div>
      <button class="btn" id="rBtn">Analyse</button>
      <button class="btn amb" id="ddBtn">📄 Deep Dive Report</button>
      <button class="btn" id="pcBtn">⚖️ Peer comparison</button>
      <button class="btn red" id="bcBtn">🐻 Bear case</button>
      <button class="btn red hidden" id="rStopBtn">■ Stop</button>
      <span class="m" id="rMeta">Takes a few minutes.</span>
    </div>
    <div id="rProg" class="hidden"><div class="prog"><i id="rBar"></i></div>
      <div class="m" id="rStatus"></div></div>
    <div id="ddProg" class="hidden" style="margin-top:10px"><div class="prog"><i id="ddBar"></i></div>
      <div class="m" id="ddStatus"></div></div>
  </div>
  <div id="pbResult" style="margin-top:14px"></div>
  <div id="rResult" style="margin-top:14px"></div>
  <div id="ddResult" style="margin-top:14px"></div>

  <h2 class="deskOnly">Case File </h2>
  <div class="panel edge vio deskOnly">
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
      <div style="position:relative">
        <input type="text" id="cfTicker" placeholder="type a name or ticker — e.g. maybank, apple, NVDA" autocomplete="off" style="min-width:220px">
        <div id="cfSug" class="sug hidden"></div>
      </div>
      <datalist id="cfTickerList"></datalist>
      <button class="btn vio" id="cfBtn">📂 Open Case File</button>
    </div>
  </div>
  <div id="cfResult" class="deskOnly" style="margin-top:14px"></div>

  <h2 class="deskOnly">Portfolio Manager</h2>
  <div class="panel edge cyn deskOnly">
    <div id="pmgr"><div class="empty"><span class="spin"></span> loading…</div></div>
  </div>


</div>

<!-- ================= MARKET PULSE ================= -->
<div id="page-pulse" class="hidden">
  <h2>🧠 Market Brain <span class="m" id="brainSub" style="margin-left:8px;font-weight:400"></span></h2>
  <div id="brainBox" class="panel" style="margin-bottom:18px"><div class="empty"><span class="spin"></span> loading…</div></div>

  <h2>Market Pulse </h2>
  <div id="pulseUrgent"></div>
  <div id="pulseModerate"></div>
  <div id="pulseGeneral"></div>

  <h2 class="deskOnly" style="margin-top:22px">Macro backdrop </h2>
  <div id="macroTracker" class="deskOnly"><div class="empty"><span class="spin"></span> loading…</div></div>
</div>

<!-- ================= PAPER TRADE ================= -->
<div id="page-simple" class="hidden"><div id="smBox"><div class="sm-empty">Loading…</div></div></div>
<div id="page-terminal" class="hidden">
  <div class="trmBar">
    <b>Calendar</b>
    <span class="sp"></span>
    <span class="trmTog on" data-p="trmFeed">Live feed</span>
    <label><input type="checkbox" id="trmMine"> only my stocks (feed)</label>
  </div>
  <div class="calChips" id="calChips"></div>
  <div class="trmGrid" id="trmGrid">
    <section class="trmP" id="trmCal"><h4>Events · filings · voices · predictions</h4><div id="trmCalBody"></div></section>
    <section class="trmP" id="trmFeed"><h4>Alerts <span class="trmAct"><button onclick="inboxReadAll();trmFeed()">Mark all read</button><button onclick="prefsToggle('trmPrefs')">Choose</button><button onclick="pushTest()">Test</button><button id="trmPushBtn" onclick="trmPush()">Notifications</button></span></h4><div id="trmPrefs" class="hidden trmPrefs"></div><div id="trmDesks" class="trmDesks"></div><div id="trmFeedBody"></div></section>
  </div>
</div>
<div id="page-charts" class="hidden">
  <div class="trmBar">
    <b>Charts</b>
    <div class="chSearch"><input id="chQ" placeholder="Search any stock or ETF — name or ticker (e.g. nvidia, TSLA, 1155.KL)" autocomplete="off"><div id="chSug" class="hidden"></div></div>
    <span class="sp"></span>
    <label>Charts <select id="trmN"><option>1</option><option selected>2</option><option>4</option></select></label>
    <label>Range <select id="trmPer"><option value="3mo">3M</option><option value="6mo">6M</option><option value="1y" selected>1Y</option><option value="2y">2Y</option><option value="5y">5Y</option></select></label>
    <button id="trmReset">Reset</button>
  </div>
  <div class="chHold" id="chHold"></div>
  <div class="chMain" id="trmCharts"><div id="trmChartGrid" class="n2"></div><div id="trmTA"><h5>Technical analysis — ask in plain words</h5><div class="taBar"><select id="taTk"></select><input id="taQ" placeholder="Ask: is it overbought? where is support? should I buy?"><button id="taGo">Ask</button></div><div class="taChips" id="taChips"></div><div id="taOut"></div></div></div>
</div>
<div id="page-paper" class="hidden">
  <h2>Paper Trade </h2>
  <div class="panel edge grn deskOnly">
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
      <div style="position:relative">
        <input type="text" id="ptTicker" aria-label="Stock" placeholder="Stock — e.g. apple, NVDA" autocomplete="off" style="min-width:170px">
        <div id="ptSug" class="sug hidden"></div>
      </div>
      <label class="ptF"><span class="m">Entry $</span><input type="text" id="ptEntry" placeholder="auto-fills if left blank" style="min-width:110px"></label>
      <label class="ptF"><span class="m">Qty</span><input type="text" id="ptQty" value="10" inputmode="numeric" style="width:70px;min-width:70px"></label>
      <label class="ptF"><span class="m">Note</span><input type="text" id="ptNote" placeholder="e.g. from morning scan" style="min-width:160px"></label>
      <button class="btn grn" id="ptAddBtn">＋ Add Paper Trade</button>
    </div>
      </div>
  <div id="ptSummary" style="margin-top:14px"></div>
  <div id="ptBreakdown" style="margin-top:14px"></div>
  <div class="panel edge cyn" style="margin-top:14px;display:flex;gap:10px;align-items:center;flex-wrap:wrap">
    <label class="m">Show</label>
    <select id="ptRange" style="min-width:140px">
      <option value="all" selected>All time</option>
      <option value="month">This month</option>
      <option value="30">Last 30 days</option>
      <option value="90">Last 90 days</option>
      <option value="custom">Custom range…</option>
    </select>
    <span id="ptCustomRange" class="hidden" style="gap:8px;align-items:center">
      <button class="calbtn" id="ptCalBtn">📅 <span id="ptCalLabel">Pick dates</span></button>
      <input type="date" id="ptFrom" class="hidden"> <input type="date" id="ptTo" class="hidden">
      <div id="ptCalPop" class="calpop hidden"></div>
    </span>
    <label class="m">Conviction</label>
    <select id="ptConviction" style="min-width:140px">
      <option value="all" selected>All convictions</option>
      <option value="9-10">9-10 (high conviction)</option>
      <option value="8">8</option>
      <option value="7">7</option>
      <option value="6">6</option>
      <option value="1-5">1-5</option>
    </select>
    <label class="m">Market</label>
    <select id="ptMarket" style="min-width:150px">
      <option value="all" selected>All markets</option>
      <option value="US">🇺🇸 US market</option>
      <option value="MY">🇲🇾 Malaysia (Bursa)</option>
      <option value="HK">🇭🇰 Hong Kong</option>
    </select>
    <label class="m">Category</label>
    <select id="ptLane" style="min-width:170px">
      <option value="all" selected>All categories</option>
      <option value="b52">Bursa 52-week high (short-term)</option>
      <option value="b52lt">Bursa long-term (6 months)</option>
      <option value="bins">Bursa director buying</option>
      <option value="edge">US edge (all tested setups)</option>
      <option value="wide">Whole-market setups (untested)</option>
      <option value="zone">🧪 Buy zone (TRIAL)</option>
      <option value="data">Swing data lane</option>
      <option value="wire">Press wire news</option>
      <option value="miss">Missed movers next day</option>
      <option value="follow">Insider / followed top 3</option>
      <option value="daytrade">Insider &amp; catalyst day trade</option>
      <option value="pre">Pre-earnings (Bursa Watch)</option>
      <option value="swing">Swing (Morning Scan)</option>
      <option value="insider">Insider</option>
      <option value="news">News / catalyst</option>
      <option value="voices">Notable Voices</option>
      <option value="search">Strategy Search</option>
      <option value="grok">Grok analyst</option>
    </select>
    <label class="m">Horizon</label>
    <select id="ptHorizon" style="min-width:170px">
      <option value="SHORT" selected>Short-term swing (3–20d)</option>
      <option value="LONG">Long-term (3–6 months)</option>
    </select>
    <span id="ptCount" class="m" style="margin-left:auto"></span>
  </div>
  <div id="ptList" style="margin-top:14px"><div class="empty"><span class="spin"></span> loading…</div></div>
</div>

<!-- ================= STRATEGY LAB ================= -->
<!-- ================= DEVELOPER LAB (2026-10-19): Strategy Lab + Track Record & Risk as tabs — evidence the engine logs and grades itself ================= -->
<div id="page-devlab" class="hidden">
  <h2>🛠 Developer Lab</h2>
  <div class="scnrow" style="margin-bottom:12px">
    <button class="btn sm dlTab" data-dl="strategy">Strategy Lab</button>
    <button class="btn sm dlTab" data-dl="perf">Track Record &amp; Risk</button>
  </div>
</div>
<div id="page-strategy" class="hidden">
  <h2>Strategy Lab </h2>
  <div class="panel edge cyn">
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
      <div style="position:relative">
        <input type="text" id="slTicker" placeholder="type a name or ticker — e.g. apple, NVDA" autocomplete="off" style="min-width:170px">
        <div id="slSug" class="sug hidden"></div>
      </div>
      <select id="slStrategy" style="min-width:200px"><option value="all">All strategies (rank &amp; compare)</option></select>
      <select id="slPeriod" style="min-width:110px">
        <option value="1y">1 year</option>
        <option value="2y" selected>2 years</option>
        <option value="5y">5 years</option>
        <option value="max">Max history</option>
      </select>
      <span class="m">Stop %</span><input type="text" id="slStop" value="3" style="width:56px">
      <span class="m">Target %</span><input type="text" id="slTarget" value="6" style="width:56px">
      <label class="m" style="display:flex;align-items:center;gap:4px"><input type="checkbox" id="slShort" checked style="width:auto"> allow shorts</label>
      <button class="btn cyn" id="slBtn">▶ Run Backtest</button>
    </div>
  </div>
  <div id="slProg" class="hidden" style="margin-top:12px"><div class="prog"><i id="slBar"></i></div>
    <div class="m" id="slStatus"></div></div>
  <div id="slResult" style="margin-top:14px"></div>

  <h2 style="margin-top:26px">Quant Rank </h2>
  <div class="panel edge amb">
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
      <button class="btn cyn" id="qrBtn">▶ Run Quant Rank</button>
      <span class="m" id="qrMeta"></span>
    </div>
  </div>
  <div id="qrProg" class="hidden" style="margin-top:12px"><div class="prog"><i id="qrBar"></i></div>
    <div class="m" id="qrStatus"></div></div>
  <div id="qrResult" style="margin-top:14px"></div>

  <h2 style="margin-top:26px">Exit Review </h2>
  <div class="panel edge amb">
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
      <button class="btn cyn" id="erBtn">▶ Run Exit Review</button>
      <span class="m" id="erMeta"></span>
    </div>
  </div>
  <div id="erProg" class="hidden" style="margin-top:12px"><div class="prog"><i id="erBar"></i></div>
    <div class="m" id="erStatus"></div></div>
  <div id="erResult" style="margin-top:14px"></div>

  <h2 style="margin-top:26px">Conviction Calibration </h2>
  <div id="calibResult"><div class="empty"><span class="spin"></span> loading…</div></div>
</div>

<!-- ================= HISTORY ================= -->
<div id="page-perf" class="hidden">
  <h2>Track Record &amp; Risk </h2>
  <div class="scnrow" style="margin-bottom:10px"><button class="btn sm" id="perfRefresh">Re-grade now</button>
    <a class="btn sm" href="/api/export/signals.csv">⬇ Signals CSV</a> <a class="btn sm" href="/api/export/trades.csv">⬇ Paper trades CSV</a></div>
  <h2 style="margin-top:6px">Model accuracy</h2>
  <div class="panel" id="accBox" style="margin-bottom:16px"><div class="empty">Loading…</div></div>
  <div id="ssBox" style="margin-bottom:14px"></div>
  <div id="perfBox"><div class="panel"><div class="empty">Loading…</div></div></div>
  <h2 style="margin-top:26px">Alternative data</h2>
  <div class="panel" id="altBox" style="margin-bottom:14px"><div class="empty">Loading…</div></div>
  <div class="panel" id="bkBox" style="margin-bottom:14px"><div class="empty">Loading…</div></div>
  <h2 style="margin-top:26px">Why each trade won or lost </h2>
  <div class="panel" id="pmPanel" style="margin-bottom:14px"><div class="m">Loading post-mortems…</div></div>
  <h2 style="margin-top:26px">Portfolio Risk </h2>
  <div id="riskBox"><div class="panel"><div class="empty">Loading…</div></div></div>
</div>

<div id="page-history" class="hidden">
  <h2>Scan History </h2>
  <div class="panel edge cyn" style="margin-bottom:12px;display:flex;gap:10px;align-items:center;flex-wrap:wrap">
    <label class="m">Show</label>
    <select id="histRange" style="min-width:140px">
      <option value="7">Last 7 days</option>
      <option value="30" selected>Last 30 days</option>
      <option value="90">Last 90 days</option>
      <option value="all">All time</option>
      <option value="custom">Custom range…</option>
    </select>
    <span id="histCustomRange" class="hidden" style="gap:8px;align-items:center">
      <button class="calbtn" id="histCalBtn">📅 <span id="histCalLabel">Pick dates</span></button>
      <input type="date" id="histFrom" class="hidden"> <input type="date" id="histTo" class="hidden">
      <div id="histCalPop" class="calpop hidden"></div>
    </span>
    <span id="histCount" class="m" style="margin-left:auto"></span>
  </div>
  <div id="histTrace" class="hidden"></div>
  <div id="histDays"><div class="empty"><span class="spin"></span> loading…</div></div>
  <div id="histDetail" style="margin-top:14px"></div>
</div>

<!-- ================= SCENARIOS ================= -->
<div id="page-scenario" class="hidden">
  <div class="mxseg vpsSeg" style="margin-bottom:12px"><button data-vps="voices">Voices + Prediction</button><button data-vps="scenario" class="on">Scenarios</button></div>
  <h2>Scenarios </h2>
  <div id="scnNow" class="scnnow"><div class="empty"><span class="spin"></span> checking what's happening right now…</div></div>

  <div class="panel" style="margin-top:12px">
    <div class="lbl">Pick a scenario</div>
    <div id="scnEvents" class="scnchips"></div>
    <div class="scnrow">
      <div style="flex:1;min-width:220px">
        <div class="lbl" style="margin:14px 0 6px">Your stocks </div>
        <input type="text" id="scnExtra" placeholder="e.g. MDB, NVDA, 1155.KL" autocomplete="off" style="width:100%">
      </div>
    </div>
    <div class="lbl" style="margin:16px 0 6px">Or ask any "what if"</div>
    <div class="scnrow">
      <input type="text" id="scnAsk" placeholder='e.g. "What if the Fed hikes again in November?" or "Trump puts 100% tariffs on chips"' autocomplete="off" style="flex:1;min-width:260px">
      <button class="btn" id="scnAskBtn">Ask</button>
    </div>
  </div>
  <div id="scnResult" style="margin-top:14px"></div>
</div>

<!-- ================= NOTABLE VOICES ================= -->
<div id="page-voices" class="hidden">
  <div class="mxseg vpsSeg" style="margin-bottom:12px"><button data-vps="voices" class="on">Voices + Prediction</button><button data-vps="scenario">Scenarios</button></div>
  <h2>Voices + Prediction </h2>
  <div id="nvStatus"></div>
  <div class="panel" style="margin-bottom:12px">
    <div class="lbl">Who to watch</div>
    <div id="nvPeople" class="scnchips"></div>
    <div class="scnrow" style="margin-top:12px">
      <input type="text" id="nvAdd" placeholder="add an X handle, e.g. elonmusk" autocomplete="off" style="width:220px">
      <button class="btn mag sm" id="nvAddBtn">+ Add</button>
      <span style="flex:1"></span>
      <select id="nvWindow"><option value="1">last 24h</option><option value="3" selected>last 3 days</option><option value="7">last 7 days</option></select>
      <button class="btn" id="nvRunBtn">Scan now</button>
    </div>
  </div>
  <div id="nvResult"></div>
</div>

<!-- ================= FUND (Grok = fund owner) ================= -->
<div id="page-fund" class="hidden">
  <div id="gkDemo">
  <style>
  #gkDemo{background:#000;border-radius:14px;padding:18px 22px 26px;margin-bottom:16px;color:#e8e8ea;position:relative;overflow:hidden;min-height:78vh}
  #gkDemo .gkTabs{display:flex;gap:6px;justify-content:center;margin-bottom:8px}
  #gkDemo .gkTab{background:transparent;border:1px solid #222;color:#9a9aa2;padding:7px 16px;border-radius:999px;font-size:12.5px;cursor:pointer;letter-spacing:.02em}
  #gkDemo .gkTab.on{background:#fff;color:#000;border-color:#fff;font-weight:600}
  #gkDemo .gkPane{display:none}#gkDemo .gkPane.on{display:block}
  #gkDemo .gkTag{position:absolute;top:16px;right:20px;font-size:10px;letter-spacing:.14em;color:#555;text-transform:uppercase}
  #gkDemo .gkBrand{position:absolute;top:14px;left:22px;font-weight:700;letter-spacing:.02em;font-size:15px;color:#fff}
  .gkStage{display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:62vh}
  .gkOrbWrap{position:relative;width:230px;height:230px;margin:10px 0 22px}
  .gkOrb{position:absolute;inset:25px;border-radius:50%;background:radial-gradient(circle at 34% 30%,#3a3a3f 0,#111 32%,#000 62%);
    box-shadow:0 0 60px rgba(255,255,255,.08),inset -18px -22px 40px rgba(0,0,0,.9),inset 10px 12px 30px rgba(255,255,255,.06);transition:transform .25s}
  .gkOrb::before,.gkOrb::after{content:"";position:absolute;background:#fff;border-radius:6px;opacity:.85;top:22%;transform:rotate(-12deg)}
  .gkOrb::before{left:30%;width:7px;height:22px}.gkOrb::after{left:39%;width:7px;height:16px;top:24%;opacity:.6}
  .gkRing{position:absolute;inset:0;border-radius:50%;border:1px solid rgba(255,255,255,.07);animation:gkSpin 14s linear infinite}
  .gkRing.r2{inset:10px;border-color:rgba(255,255,255,.04);animation-duration:22s;animation-direction:reverse}
  .gkRing::after{content:"";position:absolute;top:-3px;left:50%;width:6px;height:6px;border-radius:50%;background:#fff;opacity:.5}
  .gkGlow{position:absolute;inset:-30px;border-radius:50%;background:radial-gradient(circle,rgba(255,255,255,.10),transparent 60%);opacity:0;transition:opacity .4s}
  .gkOrbWrap.listen .gkGlow{opacity:.9;animation:gkPulse 1.2s ease-in-out infinite}
  .gkOrbWrap.speak .gkOrb{animation:gkTalk .5s ease-in-out infinite alternate}
  .gkOrbWrap.think .gkRing{animation-duration:2.5s}
  @keyframes gkSpin{to{transform:rotate(360deg)}}@keyframes gkPulse{50%{transform:scale(1.08)}}@keyframes gkTalk{to{transform:scale(1.045)}}
  .gkWave{display:flex;gap:4px;height:34px;align-items:center;margin-bottom:14px;opacity:.25;transition:opacity .3s}
  .gkWave.on{opacity:1}.gkWave i{width:4px;height:6px;background:#fff;border-radius:3px;transition:height .08s}
  .gkSay{min-height:52px;max-width:720px;text-align:center;font-size:17px;line-height:1.55;color:#f2f2f4}
  .gkHeard{min-height:20px;color:#7d7d86;font-size:13px;margin-bottom:6px;text-align:center}
  .gkMic{width:62px;height:62px;border-radius:50%;border:1px solid #333;background:#0d0d0f;color:#fff;font-size:24px;cursor:pointer;margin:18px 0 12px;transition:all .2s}
  .gkMic.on{background:#fff;color:#000;box-shadow:0 0 0 8px rgba(255,255,255,.08)}
  .gkChips{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;max-width:760px}
  .gkChip{border:1px solid #262628;background:#0b0b0d;color:#c9c9cf;border-radius:999px;padding:7px 13px;font-size:12.5px;cursor:pointer}
  .gkChip:hover{border-color:#555;color:#fff}
  .gkChatBox{max-width:820px;margin:8px auto 0;display:flex;flex-direction:column;height:66vh}
  .gkMsgs{flex:1;overflow:auto;padding:6px 4px 12px}
  .gkM{max-width:78%;padding:10px 14px;border-radius:16px;margin:8px 0;font-size:14px;line-height:1.55;white-space:pre-wrap}
  .gkM.u{margin-left:auto;background:#1c1c1f;border-bottom-right-radius:4px}
  .gkM.g{background:#0c0c0e;border:1px solid #1f1f22;border-bottom-left-radius:4px}
  .gkM.g b{color:#fff}
  .gkIn{display:flex;gap:8px;border:1px solid #262628;border-radius:999px;padding:6px 6px 6px 16px;background:#09090a}
  .gkIn input{flex:1;background:transparent;border:0;color:#fff;font-size:14px;outline:none}
  .gkIn button{background:#fff;color:#000;border:0;border-radius:999px;padding:8px 16px;font-weight:600;cursor:pointer}
  .gkGrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px;margin-top:10px}
  .gkCard{background:#070708;border:1px solid #1b1b1e;border-radius:12px;padding:16px 18px}
  .gkCard h4{margin:0 0 10px;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:#8a8a93;font-weight:600}
  .gkBig{font-size:22px;font-weight:700;color:#fff;margin-bottom:4px}
  .gkRow{display:flex;justify-content:space-between;gap:10px;padding:6px 0;border-bottom:1px solid #141416;font-size:13px}
  .gkRow:last-child{border-bottom:0}.gkRow span:first-child{color:#9d9da5}
  .gkBar{height:5px;background:#18181b;border-radius:3px;overflow:hidden;margin:4px 0 9px}.gkBar i{display:block;height:100%;background:#fff}
  .gkPos{color:#5fd38d}.gkNeg{color:#ff6b6b}.gkAmb{color:#f0c56b}
  .gkStep{display:flex;gap:10px;align-items:flex-start;padding:7px 0;font-size:13px}
  .gkDot{width:10px;height:10px;border-radius:50%;margin-top:4px;flex:none;border:1px solid #555}.gkDot.done{background:#fff;border-color:#fff}.gkDot.now{background:#000;border-color:#fff;box-shadow:0 0 0 3px rgba(255,255,255,.15)}
  </style>
  <div class="gkBrand">Grok · your trading agent</div>
  <div class="gkTabs" style="margin-top:28px">
    <button class="gkTab on" data-gk="live">Live engine</button><button class="gkTab" data-gk="brain">AI brain</button>
  </div>
  <div class="gkPane" data-gkp="brain"><div style="max-width:880px;margin:0 auto">
    <div style="text-align:center;color:#9a9aa2;font-size:13px;margin:4px 0 16px">Choose the AI that runs the live analyst. Same tools, same journal, same grading — only the brain changes. Bring your own key; paper only, it can never place a real order.</div>
    <div id="brainCards" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:12px"></div>
    <div id="brainNote" style="text-align:center;color:#6f6f78;font-size:12px;margin-top:14px"></div>
  </div></div>
  </div>
  <div id="gkLive">
  <h2>🧠 Fund </h2>
  <div id="fundBanner"></div>
  <div class="panel" style="margin-bottom:14px"><div id="fundStats"><span class="spin"></span></div></div>
  <div class="panel" style="margin-bottom:14px">
    <h3 style="margin-top:0">Talk to the fund owner</h3>
    <div id="fundChat" style="max-height:340px;overflow:auto;margin-bottom:10px"></div>
    <div style="display:flex;gap:8px"><input type="text" id="fundMsg" placeholder="e.g. what are you buying and why? / turn down the movers lane / what did you learn today?" style="flex:1">
      <button class="btn grn" id="fundSend">Send</button></div>
    <div class="m" style="margin-top:6px">Same thing on Telegram: start a message with <b>grok</b> (e.g. "grok what's your book?"). Paper only — you place any real trade yourself.</div>
  </div>
  <div class="panel" style="margin-bottom:14px"><h3 style="margin-top:0">Positions</h3><div id="fundPos"></div></div>
  <div class="panel" style="margin-bottom:14px"><h3 style="margin-top:0">Levers it controls </h3><div id="fundCtl"></div><div id="fundCtlLog" class="m" style="margin-top:8px"></div></div>
  <div class="panel" style="margin-bottom:14px"><h3 style="margin-top:0">Decisions &amp; desk notes</h3><div id="fundDec"></div></div>
  <div class="panel"><h3 style="margin-top:0">Its notebook <span class="sub">· its own memory</span></h3><pre id="fundNote" style="white-space:pre-wrap;font-size:12px"></pre></div>
  </div>
</div>

<!-- ================= CHATBOTS ================= -->
<div id="page-chatbots" class="hidden">
  <h2>Chatbots </h2>
  <div class="panel" style="margin-bottom:14px">
    
  </div>

  <h2>Support / Resistance Bot <span class="sub" id="cbLevelsStatus"></span></h2>
  <div class="panel" id="cbLevels" style="margin-bottom:18px"><div class="empty"><span class="spin"></span> loading…</div></div>

  <h2>Top 5 Scan Bot <span class="sub" id="cbTop5Status"></span></h2>
  <div class="panel" id="cbTop5"><div class="empty"><span class="spin"></span> loading…</div></div>
</div>

<!-- ================= BURSA WATCH ================= -->
<div id="page-bursawatch" class="hidden">
  <h2>Bursa Right Now <span class="sub" id="blMeta"></span></h2>
  <div id="blTop" class="scnnow"><div class="empty"><span class="spin"></span> loading Bursa…</div></div>
  <div class="panel" style="margin-top:10px">
    <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px">
      <div class="lbl" style="margin:0">Live Bursa prices</div>
      <span class="sub" id="blLiveMeta"></span>
      <input id="blLiveSearch" type="search" placeholder="Find ticker or company" autocomplete="off" style="margin-left:auto;width:220px;max-width:100%">
    </div>
    <div style="overflow:auto;max-height:360px">
      <table style="width:100%;border-collapse:collapse;font-size:12px">
        <thead><tr class="m"><th style="text-align:left;padding:6px">Ticker</th><th style="text-align:left;padding:6px">Company</th><th style="text-align:right;padding:6px">Price (RM)</th><th style="text-align:right;padding:6px">Change</th><th style="text-align:right;padding:6px">Updated</th></tr></thead>
        <tbody id="blLiveRows"><tr><td colspan="5" class="empty">Waiting for live Bursa ticks…</td></tr></tbody>
      </table>
    </div>
  </div>
  <div class="bl4" id="blMovers" style="margin-top:10px"></div>
  <div class="panel" style="margin-top:10px"><div class="lbl">Bursa headlines</div><div id="blNews"><div class="empty"><span class="spin"></span></div></div></div>

  <h2>Bursa Pre-Earnings Watch <a class="btn sm" href="/report/bursa-watch" target="_blank" rel="noopener" style="margin-left:10px;text-decoration:none">⬇ Export PDF</a> </h2>
  <div class="panel" style="margin-bottom:14px">
    <div class="m" style="line-height:1.6">
      Each of the 25 tickers in the mid-cap universe gets checked once a scan: refresh its earnings date, and fire only
      if today's volume is ≥2x its trailing 20-day average AND the bar closes up, AND it's within 30 days of the report
      (the "near-report, confirmed" rule — the only version that's shown any real signal in backtesting; the looser
      "any spike anywhere in 60 days" version tested net <b>negative</b> vs. buy&amp;hold). This is watch-only, never
      auto-traded. The win rate below is the real, measured result from resolved fires — not a target, not a backtest
      assumption. No backtest run on this project has shown anywhere near 80-90%; treat any number here under ~30
      resolved trades as not yet statistically meaningful.
    </div>
    
  </div>

  <h2>Real Track Record <span class="sub" id="bwTrackStatus"></span></h2>
  <div class="panel edge amb" id="bwTrack" style="margin-bottom:18px"><div class="empty"><span class="spin"></span> loading…</div></div>

  <h2>Manual Earnings Date </h2>
  <div class="panel edge cyn" style="margin-bottom:18px">
    <div style="display:flex;gap:11px;align-items:center;flex-wrap:wrap">
      <input type="text" id="peTicker" placeholder="ticker, e.g. 8907.KL" autocomplete="off" style="width:140px">
      <input type="date" id="peDate" style="width:160px">
      <input type="text" id="peQuarter" placeholder="quarter, e.g. Q3 2026 (optional)" autocomplete="off" style="width:180px">
      <button class="btn amb" id="peSaveBtn">Save earnings date</button>
      <button class="btn" id="peScanBtn">🔍 Run watch scan</button>
      <span class="m" id="peMeta"></span>
    </div>
  </div>

  <h2>Live Agent Status </h2>
  <div id="peResult"><div class="empty"><span class="spin"></span> loading…</div></div>
</div>


</div>
</div><!-- /.main -->
</div><!-- /.appshell -->

<!-- ================= CHAT BOT (floating, on every tab) ================= -->
<button id="chatFab" aria-label="Open assistant"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8 8 0 0 1-11.5 7.2L4 20l1-4.3A8 8 0 1 1 21 12z"/></svg></button>
<div id="chatPanel" class="hidden">
  <div id="chatHead">
    <span>Assistant</span>
    <span style="display:flex;gap:12px;align-items:center">
      <button id="chatHistBtn" class="cico" title="Past chats" aria-label="Past chats"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg></button>
      <button id="chatNewBtn" class="cico" title="New chat" aria-label="New chat"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 5v14M5 12h14"/></svg></button>
      <button id="chatClose" class="cico" title="Close" aria-label="Close"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
    </span>
  </div>
  <div id="chatHistPop" class="hidden"></div>
  <div id="chatLog">
    <div class="cmsg cbot">Ask a question or tell me what to do — "run the morning scan",
      "should I sell NVDA", "backtest AAPL with supertrend", "what does R:R mean".</div>
  </div>
  <div id="chatInputRow">
    <input type="text" id="chatInput" placeholder="Type a message…" autocomplete="off">
    <button id="chatSend" aria-label="Send"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5M5 12l7-7 7 7"/></svg></button>
  </div>
</div>

<script>window.__MKT="__MKT__";window.__CUR=({MY:'RM ',HK:'HK$'})[window.__MKT]||'$';
// 2026-10-11: one front page, three markets. When this page is served at /mk/my/ or /mk/hk/ (proxied by the US
// terminal), every API call / export link goes to that market's own terminal, so its data never mixes with US.
window.__MKP=(location.pathname.match(/^\/mk\/(my|hk)(?=\/|$)/)||[''])[0];
if(window.__MKP){
  const _f=window.fetch.bind(window);
  window.fetch=(u,o)=>{ if(typeof u==='string'&&u.startsWith('/')&&!u.startsWith('/mk/')) u=window.__MKP+u; return _f(u,o); };
  document.addEventListener('click',e=>{ const a=e.target.closest&&e.target.closest('a[href^="/"]'); if(!a) return;
    const h=a.getAttribute('href'); if(h&&!h.startsWith('/mk/')&&!h.startsWith('//')) a.setAttribute('href',window.__MKP+h); },true);
  const _wo=window.open; window.open=(u,...r)=>_wo.call(window,(typeof u==='string'&&u.startsWith('/')&&!u.startsWith('/mk/'))?window.__MKP+u:u,...r);
}
(function(){
  const saved=localStorage.getItem('xanthum_theme')||'dark';
  document.documentElement.setAttribute('data-theme',saved);
})();
document.addEventListener('DOMContentLoaded',()=>{
  const btn=document.getElementById('themeBtn');
  const apply=t=>{document.documentElement.setAttribute('data-theme',t);btn.textContent=t==='dark'?'☾':'☀';localStorage.setItem('xanthum_theme',t);};
  apply(localStorage.getItem('xanthum_theme')||'dark');
  btn.onclick=()=>apply(document.documentElement.getAttribute('data-theme')==='dark'?'light':'dark');
});
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];

// ================= English / 中文 (added 2026-09-25) =================
// Two layers, so literally everything on screen can switch language:
//   1. Dictionary (i18n_zh.json, injected below by webui.page()) — every
//      fixed UI label, instant and free.
//   2. Live translation (/api/translate) — anything the dictionary doesn't
//      know: AI debate text, signal-card reasons, headlines, dynamic
//      sentences. Batched, cached server-side forever per unique string,
//      and client-side for the session.
// Works on the live DOM (a MutationObserver re-runs it after every render),
// so no render function had to be rewritten. Each text node keeps its
// English original, so switching back to English is exact. Tickers,
// numbers and prices are never sent for translation.
const I18N = /*__I18N__*/null;
function t(key){
  const L=curLang(), k=(I18N&&I18N.keys)||{};
  return (k[L]&&k[L][key]) || (k.en&&k.en[key]) || key;
}
const _PH=(I18N&&I18N.phrases)||{};
const _PAT=((I18N&&I18N.patterns)||[]).map(([re,rep])=>[new RegExp(re),rep]);
const _trCache=new Map();      // en -> zh, this session
const _trPending=new Set();    // en strings waiting on /api/translate
const SKIP_SEL='script,style,textarea,code,pre.nolang,[data-notr],.tk,.clock,#clock,.ptk,svg';
function _dictTr(s){
  const n=s.replace(/\s+/g,' ').trim();
  if(!n) return null;
  let out=_PH[n];
  if(out==null){ for(const [re,rep] of _PAT){ if(re.test(n)){ out=n.replace(re,rep); break; } } }
  if(out==null) return null;
  return s.match(/^\s*/)[0]+out+s.match(/\s*$/)[0];
}
// Worth an LLM translation? Real English words, not a ticker/number/code.
function _needsLLM(s){
  const n=s.trim();
  if(n.length<3 || !/[a-z]{2}/.test(n) || !/[A-Za-z]{3}/.test(n)) return false;
  if(/^[A-Z0-9.\-^=$%+:,/ ]+$/.test(n)) return false;          // tickers, prices
  if(/^(https?:|www\.|[\w.-]+\.(py|json|md|env)\b)/.test(n)) return false;
  return true;
}
function _applyNode(node, zh){
  const v=node.nodeValue;
  let src;
  if(node.__zh!==undefined && v===node.__zh) src=node.__en;   // still showing our translation
  else { src=v; node.__en=v; node.__zh=undefined; }            // app wrote new text
  if(!zh){
    if(node.__zh!==undefined){ node.nodeValue=node.__en; node.__zh=undefined; }
    return;
  }
  let out=_dictTr(src);
  if(out==null){
    const n=src.trim();
    if(_trCache.has(n)) out=src.replace(n,_trCache.get(n));
    else if(_needsLLM(src)) _trPending.add(n);
  }
  if(out!=null && out!==v){ node.__zh=out; node.nodeValue=out; }
}
let _i18nBusy=false;
function applyLang(){
  if(_i18nBusy) return;
  _i18nBusy=true;
  const zh=curLang()==='zh';
  document.documentElement.lang=zh?'zh-CN':'en';
  try{
    const w=document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {acceptNode:n=>
      (n.parentElement && !n.parentElement.closest(SKIP_SEL)) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT});
    let n; while((n=w.nextNode())) _applyNode(n, zh);
    $$('[placeholder],[title]').forEach(el=>{
      for(const a of ['placeholder','title']){
        if(!el.hasAttribute(a)) continue;
        const key='en_'+a, cur=el.getAttribute(a);
        if(el.dataset[key]===undefined || (el.dataset['zh_'+a]!==cur && el.dataset[key]!==cur)) el.dataset[key]=cur;
        const en=el.dataset[key];
        if(zh){ const tr=_dictTr(en)||(_trCache.get(en.trim())); if(tr&&tr!==cur){ el.setAttribute(a,tr); el.dataset['zh_'+a]=tr; }
                else if(!tr && _needsLLM(en)) _trPending.add(en.trim()); }
        else if(cur!==en){ el.setAttribute(a,en); }
      }
    });
  } finally { _i18nBusy=false; }
  if(zh && _trPending.size) _flushTr();
  // Only write when it actually changes — an unconditional write here is a
  // DOM mutation, which would re-trigger the observer forever.
  const lb=$('#langBtn'), want=zh?'EN':'中文';
  if(lb && lb.textContent!==want) lb.textContent=want;
}
let _trTimer=null, _trInflight=false;
function _flushTr(){
  clearTimeout(_trTimer);
  _trTimer=setTimeout(async()=>{
    if(_trInflight) return _flushTr();
    const batch=[..._trPending].filter(s=>!_trCache.has(s)).slice(0,120);
    batch.forEach(s=>_trPending.delete(s));
    if(!batch.length) return;
    _trInflight=true;
    try{
      const r=await (await fetch('/api/translate',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({texts:batch,lang:'zh'})})).json();
      (r.out||[]).forEach((zh,i)=>{ if(zh && zh!==batch[i]) _trCache.set(batch[i],zh); else _trCache.set(batch[i],batch[i]); });
    }catch(e){ batch.forEach(s=>_trCache.set(s,s)); }
    finally{ _trInflight=false; }
    if(curLang()==='zh') applyLang();
    if(_trPending.size) _flushTr();
  },350);
}
let _i18nRaf=null;
new MutationObserver(()=>{
  if(_i18nBusy || curLang()!=='zh') return;
  if(_i18nRaf) return;
  _i18nRaf=setTimeout(()=>{ _i18nRaf=null; applyLang(); },120);
}).observe(document.documentElement,{childList:true,subtree:true,characterData:true});
document.addEventListener('DOMContentLoaded',()=>{
  const lb=$('#langBtn');
  if(lb) lb.onclick=()=>{
    localStorage.setItem('xanthum_lang', curLang()==='zh'?'en':'zh');
    applyLang();
    // Panels whose AI text is generated server-side re-fetch in the new
    // language next time they load; the Today strip is cheap, refresh now.
    try{ loadToday(); }catch(e){}
  };
  applyLang();
});
const fmt=(n,d=2)=>n==null?'—':Number(n).toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d});
// 2026-10-20 currency button (US terminal): show P&L / totals in USD or MYR. Prices per share stay in the stock's own currency.
(function(){var b=document.getElementById('fxBtn');if(b&&window.__MKT==='US'){b.style.display='';b.textContent=(localStorage.getItem('xFx')==='MYR')?'RM':'$';}})();
window.__FXM=(window.__MKT==='US'&&localStorage.getItem('xFx')==='MYR')?'MYR':'USD'; window.__RATE=1;
window.__fxReady=(window.__FXM==='MYR')?fetch('/api/fx').then(r=>r.json()).then(j=>{window.__RATE=+j.usd_myr||4.1;}).catch(()=>{window.__RATE=4.1;}):Promise.resolve();
const cv=n=>(window.__FXM==='MYR'&&n!=null)?n*window.__RATE:n;
const fmc=(n,d)=>fmt(cv(n),d);
const DC=()=>window.__FXM==='MYR'?'RM ':window.__CUR;
const SM=(n,d)=>(n<0?'\u2212':n>0?'+':'')+DC()+fmc(Math.abs(n||0),d);   // 2026-11-14: −RM 1,410.46 (sign before the currency)
function fxToggle(){ try{localStorage.setItem('xFx',window.__FXM==='MYR'?'USD':'MYR');}catch(e){} location.reload(); }
const esc=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

function tick(){const d=new Date();$('#clock').textContent=
 [d.getHours(),d.getMinutes(),d.getSeconds()].map(x=>String(x).padStart(2,'0')).join(':');}
tick();setInterval(tick,1000);

// nav
// ---------- 2026-10-19 Developer Lab: Strategy Lab + Track Record & Risk live inside one page as tabs ----------
(function(){ const dl=$('#page-devlab'); if(!dl) return;
  ['page-strategy','page-perf'].forEach(id=>{ const el=document.getElementById(id); if(el){ dl.appendChild(el); const h=el.querySelector(':scope>h2'); if(h) h.style.display='none'; } });
})();
function devlabShow(tab){
  if(tab!=='perf') tab='strategy';
  try{ localStorage.setItem('xDevTab',tab); }catch(e){}
  $$('.dlTab').forEach(b=>{ const on=b.dataset.dl===tab; b.classList.toggle('on',on); b.style.opacity=on?'1':'.55'; });
  $('#page-strategy').classList.toggle('hidden',tab!=='strategy');
  $('#page-perf').classList.toggle('hidden',tab!=='perf');
  if(tab==='perf'){ loadPerf(); loadPostMortems(); loadRisk(); loadAltData(); loadBerkshire(); }
  if(tab==='strategy' && !slLoaded){ slLoaded=true; loadStrategyList(); loadQuantRank(); loadExitReview(); loadCalibration(); }
}
$$('.dlTab').forEach(b=>b.onclick=()=>devlabShow(b.dataset.dl));
$$('.navtab').forEach(t=>t.onclick=()=>{
  $$('.navtab').forEach(x=>x.classList.remove('on'));t.classList.add('on');
  ['dash','signals','pm','simple','terminal','charts','scan','research','pulse','scenario','voices','paper','strategy','history','chatbots','bursawatch','perf','risk','fund','devlab'].forEach(p=>{const el=$('#page-'+p); if(el) el.classList.toggle('hidden',p!==t.dataset.page);});
  if(t.dataset.page==='simple' && window.loadSimple) loadSimple();
  if(t.dataset.page==='signals' && window.loadSignals) loadSignals();
  if(t.dataset.page==='pm'){ if(window.loadPmHold) loadPmHold(); loadPmgr(); }
  if(t.dataset.page==='terminal' && window.loadTerminal) loadTerminal();
  if(t.dataset.page==='charts' && window.loadChartsPage) loadChartsPage();
  if(t.dataset.page==='perf'){ loadPerf(); loadPostMortems(); loadRisk(); loadAltData(); loadBerkshire(); }
  if(t.dataset.page==='scenario' && !scnLoaded){scnLoaded=true;loadScenarioCatalog();}
  if(t.dataset.page==='voices' && !nvLoaded){nvLoaded=true;loadVoices();}
  ptTabActive=(t.dataset.page==='paper');
  if(t.dataset.page==='paper'){loadPaperTrades();loadBreakdown();}
  if(t.dataset.page==='history' && !histLoaded)loadHistory();
  if(t.dataset.page==='pulse' && !pulseLoaded){pulseLoaded=true;loadPulse();loadMacroTracker();loadMarketBrain();}
  if(t.dataset.page==='research' && !researchLoaded){researchLoaded=true;loadPmgr();}
  if(t.dataset.page==='strategy' && !slLoaded){slLoaded=true;loadStrategyList();loadQuantRank();loadExitReview();loadCalibration();}
  if(t.dataset.page==='chatbots')loadChatbots();
  if(t.dataset.page==='fund')loadFund();
  if(t.dataset.page==='devlab'){ let tab='strategy'; try{ tab=localStorage.getItem('xDevTab')||'strategy'; }catch(e){} devlabShow(tab); }
  if(t.dataset.page==='bursawatch'){loadBursaLive(false);loadBursaLivePrices();runPreEarningsWatch();}
});
let pulseLoaded=false;
let researchLoaded=false;
let scnLoaded=false;
let nvLoaded=false;

// ---------- badges ----------
function ratingBadge(sig,conv){
  conv=conv||0;
  if(sig==='LONG')return conv>=8?['STRONG BUY','sbuy']:['BUY','buy'];
  if(sig==='SHORT')return conv>=8?['STRONG SELL','ssell']:['SELL','sell'];
  return ['HOLD','hold'];
}
const tiltOf=r=>({Buy:18,Overweight:32,Hold:50,Underweight:68,Sell:82}[r]??50);

// A card's badge shouldn't say "BUY" when the AI debate actually came back
// bearish on it — that's exactly what was happening (chart-technical signal
// froze the badge as LONG/BUY before the debate ran, and never got
// corrected even when TradingAgents/confluence disagreed afterward, so a
// card could show a green BUY badge while every other block on it — AI
// Debate, Executor's Call — said SELL). This wraps ratingBadge() and
// downgrades the badge to an explicit amber "conflict" state whenever the
// trading_agents confluence lens actively disagrees with the chart signal,
// so a contested pick never LOOKS like a clean buy.
function cardBadge(c){
  // Keep the corner badge consistent with the BOTTOM LINE banner — a card
  // that's below the bar (or has no setup) must never also say "STRONG BUY"
  // in its corner, which is exactly what showed up in testing 2026-09-25.
  if(c.below_bar || c.signal==='NO TRADE') return ['NO BUY','hold'];
  const base=ratingBadge(c.signal,c.conviction);
  const taLens=c.confluence&&c.confluence.lenses&&c.confluence.lenses.trading_agents;
  if(taLens&&taLens.vote&&taLens.agrees===false){
    return [base[0]+' ⚠ AI disagrees','conflict'];
  }
  return base;
}

// ---------- sparkline ----------
function spark(series,w=300,h=54,color){
  if(!series||series.length<2)return '';
  const lo=Math.min(...series),hi=Math.max(...series),sp=(hi-lo)||1;
  const X=i=>i*w/(series.length-1), Y=v=>h-2-(v-lo)/sp*(h-6);
  const up=series[series.length-1]>=series[0];
  const c=color||(up?'#22c55e':'#ef4444');
  const p=series.map((v,i)=>(i?'L':'M')+X(i).toFixed(1)+','+Y(v).toFixed(1)).join(' ');
  return `<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" preserveAspectRatio="none">
    <defs><linearGradient id="sg${Math.random().toString(36).slice(2,7)}" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="${c}" stop-opacity=".3"/><stop offset="100%" stop-color="${c}" stop-opacity="0"/>
    </linearGradient></defs>
    <path d="${p} L${w},${h} L0,${h} Z" fill="${c}" opacity=".12"/>
    <path d="${p}" fill="none" stroke="${c}" stroke-width="1.8"/></svg>`;
}

// Plain-English translation of TradingAgents' analyst-speak ratings — "Overweight"/
// "Underweight" is portfolio-manager jargon (means "own more of this than a
// neutral portfolio would" / "own less"), confusing outside that context.
const RATING_PLAIN = {
  "Buy": "BUY", "Overweight": "BUY (moderate)", "Hold": "HOLD",
  "Underweight": "SELL (moderate)", "Sell": "SELL",
};
function plainRating(r){ return RATING_PLAIN[r] || r || '—'; }

// ---------- debate block ----------
// Pulls a "**Label**: value" style field out of the risk manager's judge
// text (TradingAgents formats its output this way — Recommendation:,
// Rationale:, Strategic Actions:) so the executor card can show the actual
// final call instead of dumping the whole essay on screen.
function extractField(text,label){
  if(!text)return '';
  const re=new RegExp('\\*\\*'+label+'\\*\\*:?\\s*([\\s\\S]*?)(?=\\n\\s*\\*\\*[A-Z][a-zA-Z ]+\\*\\*:|$)','i');
  const m=text.match(re);
  return m?m[1].trim():'';
}
const EXEC_ACTION_CLS={
  'STRONG BUY':'g','BUY':'g','OVERWEIGHT':'g','HOLD':'m','NEUTRAL':'m',
  'UNDERWEIGHT':'r','SELL':'r','STRONG SELL':'r'
};
function executorVerdict(ta){
  // Derive a plain BUY / HOLD / SELL call the exec would actually act on —
  // prefer the risk manager's explicit "Recommendation" field, fall back to
  // the debate's overall bull/bear rating if that field isn't present.
  const j=ta.judge_decision||ta.final_trade_decision||'';
  let rec=extractField(j,'Recommendation')||plainRating(ta.rating)||'HOLD';
  rec=rec.replace(/\.$/,'').replace(/\*/g,'').trim();
  // "HOLD" answers a question a buyer isn't asking — reframed 2026-09-25 per
  // direct feedback into the two answers people actually need: should I buy
  // it now (no), and what if I already own it (keep it). Same underlying
  // rating; nothing is forced into a fake BUY.
  const recU=rec.toUpperCase().split(/[\s—\-(]/)[0];
  let sub='';
  if(recU==='HOLD'||recU==='NEUTRAL'){ rec='NO BUY — WAIT'; sub='Not a buy at today\'s price. Already own it? Keep it — nothing here says sell.'; }
  const cls=EXEC_ACTION_CLS[recU]||(rec.startsWith('NO BUY')?'m':'m');
  const rationale=extractField(j,'Rationale');
  const actionsRaw=extractField(j,'Strategic Actions');
  const actions=actionsRaw
    ? actionsRaw.split(/\n?\s*\d+\.\s*/).map(s=>s.trim()).filter(Boolean).slice(0,3)
    : [];
  // If there was no structured "Rationale" field, fall back to the first
  // couple sentences of the judge text so there's still a "why" shown.
  const why=rationale || (j.split(/(?<=[.!?])\s+/).slice(0,2).join(' '));
  let h=`<div class="execcard ${cls}">
    <div class="execwho">🧭 EXECUTOR'S CALL</div>
    <div class="execbig ${cls}">${esc(rec.toUpperCase())}</div>
    ${sub?`<div class="execwhy" style="font-weight:600">${esc(sub)}</div>`:''}`;
  if(why)h+=`<div class="execwhy">${esc(why)}</div>`;
  if(actions.length)h+=`<div class="execactions">${actions.map(a=>`<div class="execact">→ ${esc(a)}</div>`).join('')}</div>`;
  h+=`</div>`;
  return h;
}
// Turns TradingAgents' raw debate paragraphs into a readable bullet list
// instead of one dense wall of text — added 2026-09-16 after direct
// feedback that the bull/bear text "so messy like i wouldnt wanna read
// that". Splits on the model's own paragraph/numbered-point breaks first
// (it usually already writes in a few distinct points); falls back to
// sentence-splitting only when the whole thing is one unbroken paragraph.
// Pure client-side text reshaping — no data changes, nothing invented.
function readableDebateText(txt){
  if(!txt)return '';
  let parts=txt.split(/\n+|(?=\d\.\s)/).map(s=>s.trim()).filter(Boolean);
  if(parts.length<=1){
    parts=txt.split(/(?<=[.!?])\s+(?=[A-Z])/).map(s=>s.trim()).filter(Boolean);
  }
  parts=parts.map(p=>p.replace(/^\d+\.\s*/,'').replace(/^[-•]\s*/,''));
  if(parts.length<=1) return `<p style="margin:0">${esc(txt)}</p>`;
  return `<ul style="margin:0;padding-left:18px;line-height:1.6">${
    parts.map(p=>`<li>${esc(p)}</li>`).join('')}</ul>`;
}
function debateHTML(ta){
  if(!ta) return '<div class="empty">No debate has been run for this ticker yet.</div>';
  if(ta.error) return `<div class="empty a">Debate failed: ${esc(ta.error)}</div>`;
  const t=tiltOf(ta.rating);
  let h=`<div class="vs"><span class="vslab g">BULL</span>
    <div class="vsbar"><div class="vsknob" style="left:${t}%"></div></div>
    <span class="vslab r">BEAR</span>
    <span class="vslab" style="min-width:80px;text-align:right;color:${t<45?'var(--grn)':t>55?'var(--red)':'var(--mut)'}">
    ${esc(ta.rating==='Hold'?'NEUTRAL':plainRating(ta.rating))} <span class="m" style="font-size:10.5px">(${esc(ta.rating||'—')})</span></span></div>`;
  // Executor's call goes first — the actual "will he buy or not" answer,
  // above the fold, before any of the raw debate text.
  h+=executorVerdict(ta);
  // Bull/bear/risk-manager full text still available, just collapsed by
  // default now instead of always dumping the whole essay on screen.
  if(ta.bull_case)h+=`<details class="dline bull"><summary class="dwho">🐂 BULL RESEARCHER — full case</summary><div class="dtxt">${readableDebateText(ta.bull_case)}</div></details>`;
  if(ta.bear_case)h+=`<details class="dline bear"><summary class="dwho">🐻 BEAR RESEARCHER — full case</summary><div class="dtxt">${readableDebateText(ta.bear_case)}</div></details>`;
  const j=ta.judge_decision||ta.final_trade_decision;
  if(j)h+=`<details class="dline judge"><summary class="dwho">⚖️ RISK MANAGER — full verdict</summary><div class="dtxt">${readableDebateText(j)}</div></details>`;
  // Transparency: exactly what XANTHUM fed into this debate (scenario base
  // rates, notable-voices posts, insider/congress/analyst flows).
  if(ta.xanthum_context)h+=`<details class="dline"><summary class="dwho">🧩 WHAT XANTHUM FED INTO THIS DEBATE</summary><div class="dtxt">${esc(ta.xanthum_context)}</div></details>`;
  return h;
}

// ---------- news block (full text, readable) ----------
function newsHTML(intel){
  if(!intel)return '<div class="empty">No news or social data pulled yet.</div>';
  let h='';
  const sent=intel.reddit_sentiment;
  const sc=sent==='bullish'?'g':sent==='bearish'?'r':'m';
  h+=`<div class="lbl" style="margin-bottom:6px">Reddit sentiment ·
      <span class="${sc}" style="font-weight:800">${esc(sent||'n/a')}</span></div>`;
  // Posts/headlines are {title,url,...} now — render them as real links you
  // can click through to read, falling back to plain text for old data.
  const item=(x,src)=>{
    const t=(x&&typeof x==='object')?x.title:x;
    const u=(x&&typeof x==='object')?x.url:'';
    const meta=(x&&typeof x==='object')?(x.publisher||x.sub||''):'';
    const body=u?`<a href="${esc(u)}" target="_blank" rel="noopener">${esc(t)} ↗</a>`:esc(t);
    return `<div class="newsitem"><div class="src">${esc(src)}${meta?' · '+esc(meta):''}</div>${body}</div>`;
  };
  const posts=intel.reddit_top_posts||[];
  h+= posts.length ? posts.map(p=>item(p,'reddit')).join('')
                   : '<div class="newsitem m">No Reddit mentions in the last 6 months.</div>';
  const heads=intel.news_headlines||[];
  if(heads.length){
    h+=`<div class="lbl" style="margin:14px 0 6px">Headlines</div>`;
    h+=heads.map(x=>item(x,'news')).join('');
  }
  (intel.flags||[]).forEach(f=>h+=`<div class="flagbox">${esc(f)}</div>`);
  const ins=intel.insider;
  if(ins && (ins.insider_buys||ins.insider_sells||ins.pct_institutions_held!=null)){
    const net=ins.net_insider_shares||0;
    const netCls=net>0?'g':net<0?'r':'m';
    h+=`<div class="lbl" style="margin:14px 0 6px">Insider &amp; institutional flow</div>
      <div class="kv" style="font-size:12.5px">
        <span>Buy filings <b class="g">${ins.insider_buys||0}</b></span>
        <span>Sell filings <b class="r">${ins.insider_sells||0}</b></span>
        <span>Net shares <b class="${netCls}">${net>0?'+':''}${net.toLocaleString()}</b></span>
        ${ins.pct_institutions_held!=null?`<span>Institutional ownership <b>${ins.pct_institutions_held}%</b></span>`:''}
      </div>
      ${ins.recent_insiders&&ins.recent_insiders.length?`<div class="m" style="font-size:10px;margin-top:4px">Recent: ${ins.recent_insiders.map(esc).join(', ')}</div>`:''}`;
  }
  const of=intel.options_flow;
  if(of){
    const pcr=of.put_call_ratio;
    const pcrCls = pcr==null?'m':pcr>1.2?'r':pcr<0.7?'g':'m';
    h+=`<div class="lbl" style="margin:14px 0 6px">Options flow <span class="m" style="font-weight:400;font-size:10px">· nearest expiry ${esc(of.expiry||'')}</span></div>
      <div class="kv" style="font-size:12.5px">
        <span>Call volume <b class="g">${(of.call_volume||0).toLocaleString()}</b></span>
        <span>Put volume <b class="r">${(of.put_volume||0).toLocaleString()}</b></span>
        ${pcr!=null?`<span>P/C ratio <b class="${pcrCls}">${pcr}</b></span>`:''}
      </div>
      ${(of.unusual_activity&&of.unusual_activity.length)?of.unusual_activity.map(u=>
        `<div class="newsitem"><div class="src">${u.side==='CALL'?'🟢':'🔴'} unusual ${esc(u.side)} @ $${u.strike}</div>${u.volume.toLocaleString()} vol vs ${u.open_interest.toLocaleString()} OI (${u.ratio}x)</div>`
      ).join(''):'<div class="m" style="font-size:10px;margin-top:4px">No unusual strike-level activity flagged.</div>'}`;
  }
  return h;
}

// ---------- levels ----------
function levelsHTML(lv){
  if(!lv)return '';
  const r=(lv.resistance||[]).map(x=>`<div class="lv"><span class="m">RESISTANCE</span><br>
    <b class="r">${window.__CUR}${fmt(x.price)}</b> <span class="m">${x.dist_pct>0?'+':''}${x.dist_pct}%
    · ${x.touches} touch${x.touches>1?'es':''}</span></div>`).join('');
  const s=(lv.support||[]).map(x=>`<div class="lv"><span class="m">SUPPORT</span><br>
    <b class="g">${window.__CUR}${fmt(x.price)}</b> <span class="m">${x.dist_pct}% · ${x.touches} touch${x.touches>1?'es':''}</span></div>`).join('');
  if(!r&&!s)return `<div class="empty">${esc(lv.note||'No clear levels.')}</div>`;
  return `<div class="lvls">${r}${s}</div>`;
}

// ---------- circular widgets (win/loss ring + allocation donut) ----------
function ringWL(pos){
  const w=pos.filter(p=>p.pnl_dollar>=0).length, l=pos.filter(p=>p.pnl_dollar<0).length, tot=w+l;
  const wDeg=tot?Math.round(w/tot*360):0;
  const bg=tot?`conic-gradient(var(--grn) 0deg ${wDeg}deg, var(--red) ${wDeg}deg 360deg)`:'var(--line)';
  return `<div class="ringwrap">
    <div class="ring" style="background:${bg}"><b>${w}<span style="opacity:.5">/</span>${l}</b></div>
    <div class="ringlegend">
      <span><i style="background:var(--grn)"></i>${w} winning</span>
      <span><i style="background:var(--red)"></i>${l} losing</span>
    </div></div>`;
}
function ringWinLoss(winRate,wins,losses){
  const deg=winRate!=null?Math.round(winRate/100*360):0;
  const bg=winRate!=null?`conic-gradient(var(--grn) 0deg ${deg}deg, var(--red) ${deg}deg 360deg)`:'var(--line)';
  return `<div class="ringwrap">
    <div class="ring" style="background:${bg}"><b>${winRate!=null?winRate+'%':'—'}</b></div>
    <div class="ringlegend">
      <span><i style="background:var(--grn)"></i>${wins}W</span>
      <span><i style="background:var(--red)"></i>${losses}L</span>
    </div></div>`;
}
const ALLOC_PALETTE=['var(--cyn)','var(--mag)','var(--vio)','var(--grn)','var(--amb)','var(--red)'];
function ringAllocation(pos){
  const withVal=pos.map(p=>({ticker:p.ticker,val:(p.current_price||p.cost_price||0)*(p.qty||0)})).filter(p=>p.val>0);
  if(!withVal.length)return `<div class="ring" style="background:var(--line)"><b style="font-size:11px">n/a</b></div>`;
  const total=withVal.reduce((a,p)=>a+p.val,0);
  withVal.sort((a,b)=>b.val-a.val);
  const top=withVal.slice(0,5);
  const rest=withVal.slice(5).reduce((a,p)=>a+p.val,0);
  if(rest>0)top.push({ticker:'Other',val:rest});
  let deg=0, stops=[];
  top.forEach((p,i)=>{
    const share=p.val/total*360;
    stops.push(`${ALLOC_PALETTE[i%ALLOC_PALETTE.length]} ${deg.toFixed(1)}deg ${(deg+share).toFixed(1)}deg`);
    deg+=share;
  });
  return `<div class="ringwrap">
    <div class="ring" style="background:conic-gradient(${stops.join(',')})"><b>${withVal.length}<br><span style="font-size:10.5px;font-weight:600;opacity:.6">holdings</span></b></div>
    <div class="ringlegend">${top.map((p,i)=>`<span><i style="background:${ALLOC_PALETTE[i%ALLOC_PALETTE.length]}"></i>${esc(p.ticker)} ${Math.round(p.val/total*100)}%</span>`).join('')}</div></div>`;
}

function ringGeneric(rows,valKey,labelKey){
  // Generic version of ringAllocation() for any {label,value} list — used
  // by the sector breakdown below so it doesn't need its own color logic.
  const withVal=rows.map(r=>({label:r[labelKey],val:r[valKey]})).filter(r=>r.val>0);
  if(!withVal.length)return `<div class="ring" style="background:var(--line)"><b style="font-size:11px">n/a</b></div>`;
  const total=withVal.reduce((a,p)=>a+p.val,0);
  const top=withVal.slice(0,6);
  let deg=0, stops=[];
  top.forEach((p,i)=>{
    const share=p.val/total*360;
    stops.push(`${ALLOC_PALETTE[i%ALLOC_PALETTE.length]} ${deg.toFixed(1)}deg ${(deg+share).toFixed(1)}deg`);
    deg+=share;
  });
  return `<div class="ringwrap">
    <div class="ring" style="background:conic-gradient(${stops.join(',')})"><b>${top.length}<br><span style="font-size:10.5px;font-weight:600;opacity:.6">sectors</span></b></div>
    <div class="ringlegend">${top.map((p,i)=>`<span><i style="background:${ALLOC_PALETTE[i%ALLOC_PALETTE.length]}"></i>${esc(p.label)} ${Math.round(p.val/total*100)}%</span>`).join('')}</div></div>`;
}

// ---------- portfolio asset allocation & risk (last section on dashboard) ----------
async function loadAllocation(){
  const el=$('#allocation');
  let d;
  try{
    d=await (await fetch('/api/portfolio-allocation')).json();
  }catch(e){
    el.innerHTML='<div class="empty">Could not load allocation data.</div>';
    return;
  }
  if(!d.connected){
    el.innerHTML='<div class="empty">Connect MooMoo to see your allocation breakdown.</div>';
    return;
  }
  if(!d.positions){
    el.innerHTML='<div class="empty">No open positions to break down yet.</div>';
    return;
  }
  const flagsHTML = d.concentration_flags && d.concentration_flags.length
    ? `<div class="panel edge" style="border-color:var(--red);margin-top:11px">
        <div class="lbl" style="color:var(--red)">⚠ Concentration risk</div>
        ${d.concentration_flags.map(f=>`<div class="sub" style="margin-top:4px">${esc(f)}</div>`).join('')}
       </div>`
    : `<div class="sub" style="margin-top:11px">No concentration flags right now — no single position ≥25% or sector ≥40% of your book.</div>`;
  el.innerHTML = `
    <div class="hero">
      <div class="panel edge vio">
        <div class="lbl">By position</div>
        ${ringGeneric(d.by_ticker,'value','ticker')}
        <div class="sub">by market value · ${d.positions} position${d.positions===1?'':'s'}</div>
      </div>
      <div class="panel edge cyn">
        <div class="lbl">By sector</div>
        ${ringGeneric(d.by_sector,'value','sector')}
        <div class="sub">GICS sector, from live fundamentals lookup</div>
      </div>
    </div>
    ${flagsHTML}
    <details style="margin-top:11px"><summary class="m" style="cursor:pointer;font-size:10.5px">Full breakdown ▾</summary>
      <table class="tbl" style="margin-top:9px"><thead><tr><th>Ticker</th><th>Value</th><th>% of book</th><th>Direction</th></tr></thead>
      <tbody>${d.by_ticker.map(r=>`<tr><td>${esc(r.ticker)}</td><td>${fmt(r.value)}</td><td>${r.pct}%</td><td>${esc(r.direction)}</td></tr>`).join('')}</tbody></table>
    </details>`;
}

// ---------- portfolio ----------
async function loadPortfolio(){
  await window.__fxReady;
  const d=await (await fetch('/api/portfolio')).json();
  const conn=$('#conn');
  const isStale = d.connected && d.summary && d.summary.stale;
  conn.innerHTML = !d.connected
    ? '<span class="pill warn">MooMoo offline</span>'
    : d.manual_only
      ? '<span class="pill ok" title="Holdings you added by hand — live prices from market data">✍ Manual holdings</span>'
    : isStale
      ? '<span class="pill warn" title="OpenD is not answering right now — showing your last known real numbers, not live">⏸ MooMoo stale</span>'
      : '<span class="pill ok"><span class="led"></span>MooMoo live</span>';
  if(!d.connected){
    $('#hero').innerHTML=`<div class="panel edge cyn"><div class="lbl">Portfolio</div>
      <div class="empty">No holdings yet. Click <b>＋ Add holding</b> under Your Positions, or connect MooMoo (read-only).</div></div>`;
    $('#positions').innerHTML='<div class="empty">Add a holding by hand, or connect MooMoo to see your positions.</div>';
    return;
  }
  const s=d.summary||{},c=(window.__FXM==='MYR')?'MYR':(s.currency||'USD');
  const pos=d.positions||[];
  const totPnl=pos.reduce((a,p)=>a+(p.pnl_dollar||0),0);
  $('#hero').innerHTML=`
   <div class="panel edge cyn" data-priv="total"><div class="lbl"><span class="live-dot"></span>Total assets · ${esc(c)} · ${esc(s.trd_env||'')} <button class="privEye" data-k="total" onclick="togglePriv('total')" title="Hide / show">👁</button></div>
     <div class="big" id="heroTotal">${fmc(s.total_assets)}</div>
     <div class="sub">Cash ${fmc(s.cash)} · Market value <span id="heroMktVal">${fmc(s.market_val)}</span></div>
     <div class="kv"><span>Buying power <b>${fmc(s.power,0)}</b></span>
       <span>${pos.length} position${pos.length===1?'':'s'}</span></div></div>
   <div class="panel edge mag" data-priv="pnl"><div class="lbl">Open P&amp;L <button class="privEye" data-k="pnl" onclick="togglePriv('pnl')" title="Hide / show">👁</button></div>
     <div class="big ${totPnl>=0?'g':'r'}" id="heroPnl">${totPnl>=0?'+':''}${fmc(totPnl)}</div>
     <div class="sub">across ${pos.length} holding${pos.length===1?'':'s'} · figures in ${esc(c)}</div>
     <div class="kv">${pos.map(p=>`<span title="${esc(p.name||p.ticker)}">${esc(p.ticker)}
       <b class="${p.pnl_pct>=0?'g':'r'}" id="pnlpct-${esc(p.ticker)}">${p.pnl_pct>=0?'+':''}${fmt(p.pnl_pct,1)}%</b></span>`).join('')}</div></div>
   <div class="panel edge grn" data-priv="wl">
     <div class="lbl">Winners / Losers <button class="privEye" data-k="wl" onclick="togglePriv('wl')" title="Hide / show">👁</button></div>
     ${ringWL(pos)}
     <div class="sub">green vs red right now · ticks live every ~2s</div></div>
   <div class="panel edge vio">
     <div class="lbl">Allocation</div>
     ${ringAllocation(pos)}
     <div class="sub">by market value</div></div>`;
  applyPriv();
  renderPositions(pos);
  // Cache for the fast quote-tick loop below — real broker sync stays on its
  // own slower cadence, but price/P&L math re-runs every ~2s off live quotes.
  CUR_SUMMARY={cash:s.cash||0,currency:c,trd_env:s.trd_env||'',power:s.power};
  CUR_POS=pos.map(p=>({ticker:p.ticker,name:p.name,qty:p.qty,cost_price:p.cost_price}));
  addTickerSuggestions(CUR_POS.map(p=>p.ticker));
}

// ---------- 2026-10-13: manual holdings (no broker needed) ----------
let MH_PICK=null, MH_T=null;
function mhShow(on){ $('#mhForm').classList.toggle('hidden',!on); if(on){ $('#mhTicker').focus(); } $('#mhMsg').textContent=''; }
document.addEventListener('click',e=>{
  if(e.target.id==='mhOpen') mhShow(true);
  if(e.target.id==='mhCancel') mhShow(false);
  if(!e.target.closest('#mhSug') && e.target.id!=='mhTicker'){ const sg=$('#mhSug'); if(sg) sg.classList.add('hidden'); }
});
document.addEventListener('input',e=>{
  if(e.target.id!=='mhTicker') return;
  MH_PICK=null; clearTimeout(MH_T);
  const q=e.target.value.trim(), sg=$('#mhSug');
  if(!q){ sg.classList.add('hidden'); return; }
  MH_T=setTimeout(async()=>{
    let r=[]; try{ r=(await (await fetch('/api/symbol-search?q='+encodeURIComponent(q))).json()).results||[]; }catch(_){}
    if(!r.length){ sg.innerHTML='<div class="m" style="padding:6px">No match — you can still add the exact ticker.</div>'; sg.classList.remove('hidden'); return; }
    sg.innerHTML=r.map((x,i)=>`<div class="mhOpt" data-i="${i}" style="padding:6px 8px;cursor:pointer;border-radius:6px"><b>${esc(x.symbol)}</b> <span class="m">${esc(x.name)}${x.exchange?' · '+esc(x.exchange):''}</span></div>`).join('');
    sg.classList.remove('hidden');
    sg.querySelectorAll('.mhOpt').forEach(el=>{
      el.onmouseenter=()=>el.style.background='rgba(128,128,128,.12)'; el.onmouseleave=()=>el.style.background='';
      el.onclick=async()=>{ const x=r[+el.dataset.i]; MH_PICK=x; $('#mhTicker').value=x.symbol+' — '+x.name; sg.classList.add('hidden');
        try{ const q2=(await (await fetch('/api/quotes?t='+encodeURIComponent(x.symbol))).json()).quotes||{}; if(q2[x.symbol]&&!$('#mhCost').value) $('#mhCost').placeholder='now '+q2[x.symbol]; }catch(_){}
        $('#mhQty').focus(); };
    });
  },220);
});
document.addEventListener('click',async e=>{
  if(e.target.id!=='mhAdd') return;
  const raw=$('#mhTicker').value.trim();
  const ticker=(MH_PICK?MH_PICK.symbol:raw.split(/\s|—/)[0]).toUpperCase();
  const qty=parseFloat($('#mhQty').value), cost=parseFloat($('#mhCost').value);
  if(!ticker||!qty||!cost){ $('#mhMsg').textContent='Pick a stock, then enter shares and average cost.'; return; }
  const r=await (await fetch('/api/manual-holdings/add',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({ticker,qty,cost_price:cost,name:MH_PICK?MH_PICK.name:null})})).json();
  if(!r.ok){ $('#mhMsg').textContent='⚠️ '+(r.error||'could not add'); return; }
  $('#mhTicker').value=''; $('#mhQty').value=''; $('#mhCost').value=''; MH_PICK=null; mhShow(false);
  lastPosKey=''; loadPortfolio();
});
async function mhDel(id,tk){ if(!confirm('Remove '+tk+' from your manual holdings?')) return;
  await fetch('/api/manual-holdings/delete/'+encodeURIComponent(id),{method:'POST'}); lastPosKey=''; loadPortfolio(); }
async function mhEdit(id,tk,qty,cost){
  const q=prompt(tk+' — shares',qty); if(q===null) return; const c=prompt(tk+' — average cost',cost); if(c===null) return;
  await fetch('/api/manual-holdings/update',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id,qty:q,cost_price:c})});
  lastPosKey=''; loadPortfolio(); }

// ---------- 2026-10-15: free dashboard grid — drag by the header, resize from the corner, snap, auto-push (TradingView style) ----------
const DW_NAMES={today:'Today',market:'Market Review',rotation:'Money Rotation',bench:'Scoreboard vs the index',portfolio:'Portfolio',positions:'Your Positions',allocation:'Asset Allocation & Risk'};
const DW_COLS=12, DW_ROW=36, DW_GAP=14, DW_MINW=3, DW_MINH=3;
const DW_DEF={today:{w:12,h:4},market:{w:12,h:10},portfolio:{w:12,h:7},bench:{w:6,h:9},rotation:{w:6,h:13},positions:{w:12,h:14},allocation:{w:12,h:9}};
let DW={items:[],byId:{},drag:null,ph:null,ready:false};
function dwGet(){ try{ return JSON.parse(localStorage.getItem('xanthum_dash2')||'{}'); }catch(e){ return {}; } }
function dwSet(c){ try{ localStorage.setItem('xanthum_dash2',JSON.stringify(c)); }catch(e){} }
const dwHit=(a,b)=>a!==b&&a.x<b.x+b.w&&a.x+a.w>b.x&&a.y<b.y+b.h&&a.y+a.h>b.y;
function dwFree(){ const g=$('#dwGrid'); return g&&g.classList.contains('dwFree'); }
function dwColW(){ const g=$('#dwGrid'); return (g.clientWidth-(DW_COLS-1)*DW_GAP)/DW_COLS; }
function dwPx(it){ const cw=dwColW(); return {x:it.x*(cw+DW_GAP),y:it.y*(DW_ROW+DW_GAP),w:it.w*cw+(it.w-1)*DW_GAP,h:it.h*DW_ROW+(it.h-1)*DW_GAP}; }
function dwCompact(fixed){
  const rest=DW.items.filter(i=>i!==fixed&&!i.hidden).sort((a,b)=>a.y-b.y||a.x-b.x), placed=fixed?[fixed]:[];
  for(const it of rest){
    while(it.y>0){ it.y--; if(placed.some(p=>dwHit(it,p))){ it.y++; break; } }
    while(placed.some(p=>dwHit(it,p))) it.y++;
    placed.push(it);
  }
}
function dwPlace(it,skipSize){
  const p=dwPx(it), el=it.el;
  el.style.transform=`translate(${p.x}px,${p.y}px)`;
  if(!skipSize){ el.style.width=p.w+'px'; el.style.height=p.h+'px'; }
}
function dwPlaceAll(except){
  const g=$('#dwGrid'); if(!g||!dwFree()||g.clientWidth<100) return;
  DW.items.forEach(it=>{ if(!it.hidden&&it!==except) dwPlace(it); });
  const bottom=Math.max(1,...DW.items.filter(i=>!i.hidden).map(i=>i.y+i.h));
  g.style.height=(bottom*(DW_ROW+DW_GAP))+'px';
}
function dwSave(){
  const c=dwGet(); c.layout={}; DW.items.forEach(i=>c.layout[i.id]={x:i.x,y:i.y,w:i.w,h:i.h,a:i.auto?1:0}); dwSet(c);
}
function dwNeededH(it){
  const b=it.body, h2=it.el.querySelector('h2');
  const sf=b.style.flex, so=b.style.overflow, sh=b.style.height;
  b.style.flex='none'; b.style.overflow='visible'; b.style.height='auto';
  const need=(h2?h2.offsetHeight:36)+b.offsetHeight+10;
  b.style.flex=sf; b.style.overflow=so; b.style.height=sh;
  return Math.max(DW_MINH,Math.ceil((need+DW_GAP)/(DW_ROW+DW_GAP)));
}
function dwFit(it,save){
  if(!dwFree()||it.hidden) return false;
  const nh=dwNeededH(it); if(nh===it.h) return false;
  it.h=nh; dwCompact(it); dwPlaceAll(); if(save) dwSave(); return true;
}
function dwInit(){
  const g=$('#dwGrid'); if(!g||DW.ready) return;
  DW.ready=true;
  const c=dwGet(), saved=c.layout||{};
  if(!c._rotOff){ c.hidden=c.hidden||{}; c.hidden.rotation=true; c._rotOff=1; dwSet(c); }  // 2026-10-19 owner: Money Rotation off by default (⚙ Customise brings it back)
  let y=0;
  [...g.querySelectorAll('section.dw')].forEach(sec=>{
    const id=sec.dataset.w, h2=sec.querySelector(':scope>h2');
    let body=sec.querySelector(':scope>.dwBody');
    if(!body){ body=document.createElement('div'); body.className='dwBody'; [...sec.children].forEach(ch=>{ if(ch!==h2) body.appendChild(ch); }); sec.appendChild(body); }
    if(h2&&!h2.querySelector('.dwGrip')){ const gr=document.createElement('span'); gr.className='dwGrip'; gr.textContent='⠿'; h2.insertBefore(gr,h2.firstChild); }
    const rz=document.createElement('div'); rz.className='dwRz'; sec.appendChild(rz);
    const d=DW_DEF[id]||{w:12,h:8}, s=saved[id];
    const it={id,el:sec,body,h2,rz,x:s?s.x:0,y:s?s.y:y,w:s?s.w:d.w,h:s?s.h:d.h,auto:s?!!s.a:true,hidden:!!(c.hidden||{})[id]};
    if(!s){ y+=d.h; }
    DW.items.push(it); DW.byId[id]=it;
  });
  // widgets added after the layout was saved go to the bottom (no overlap)
  if(Object.keys(saved).length){ const bot=Math.max(0,...DW.items.filter(i=>saved[i.id]).map(i=>i.y+i.h)); let yy=bot;
    DW.items.forEach(it=>{ if(!saved[it.id]){ it.x=0; it.y=yy; yy+=it.h; } }); }
  // default placement for items without a saved spot: pack left-to-right, then down
  if(!Object.keys(saved).length){
    let cx=0,cy=0,rowH=0;
    DW.items.forEach(it=>{ if(it.w>DW_COLS-cx){ cx=0; cy+=rowH; rowH=0; } it.x=cx; it.y=cy; cx+=it.w; rowH=Math.max(rowH,it.h); });
  }
  DW.items.forEach(it=>it.el.classList.toggle('hidden',it.hidden));
  dwMode();
  new ResizeObserver(()=>{ dwMode(); dwPlaceAll(); }).observe(g);
  // content loads after first paint: keep never-touched widgets fitted to their content
  setInterval(()=>{ if(!dwFree()||DW.drag) return; let ch=false; DW.items.forEach(it=>{ if(it.auto&&!it.hidden) ch=dwFit(it,false)||ch; }); if(ch) dwSave(); },2500);
}
function dwMode(){
  const g=$('#dwGrid'); if(!g) return;
  const wide=g.parentElement&&g.parentElement.clientWidth>=760;
  g.classList.toggle('dwFree',wide);
  if(!wide){ g.style.height=''; DW.items.forEach(it=>{ it.el.style.transform=''; it.el.style.width=''; it.el.style.height=''; }); }
}
function dwApply(){
  const g=$('#dwGrid'); if(!g) return;
  if(!DW.ready) dwInit();
  const c=dwGet();
  DW.items.forEach(it=>{ it.hidden=!!(c.hidden||{})[it.id]; it.el.classList.toggle('hidden',it.hidden); });
  dwCompact(null); dwPlaceAll();
  return DW.items.filter(i=>!i.hidden).map(i=>i.id);
}
// --- interactions (pointer events: mouse, pen, touch) ---
document.addEventListener('pointerdown',e=>{
  const g=$('#dwGrid'); if(!g||!dwFree()||e.button>0) return;
  const rz=e.target.closest&&e.target.closest('.dwRz'), h2=e.target.closest&&e.target.closest('#dwGrid section.dw>h2');
  if(!rz&&!h2) return;
  if(h2&&e.target.closest('button,input,select,a,.tk,label,textarea')) return;
  const sec=(rz||h2).closest('section.dw'), it=DW.byId[sec.dataset.w]; if(!it) return;
  e.preventDefault();
  const p=dwPx(it);
  DW.drag={it,mode:rz?'resize':'move',sx:e.clientX,sy:e.clientY,p0:p,x0:it.x,y0:it.y,w0:it.w,h0:it.h,moved:false};
  sec.classList.add('dwDragging'); g.classList.add('dwBusy');
  if(!DW.ph){ DW.ph=document.createElement('div'); DW.ph.className='dwPh'; g.appendChild(DW.ph); }
  dwPh(it); DW.ph.style.display='block';
  try{ sec.setPointerCapture&&sec.setPointerCapture(e.pointerId); }catch(_){}
});
function dwPh(it){ const p=dwPx(it), ph=DW.ph; ph.style.transform=`translate(${p.x}px,${p.y}px)`; ph.style.width=p.w+'px'; ph.style.height=p.h+'px'; }
document.addEventListener('pointermove',e=>{
  const d=DW.drag; if(!d) return;
  const it=d.it, cw=dwColW(), dx=e.clientX-d.sx, dy=e.clientY-d.sy;
  if(Math.abs(dx)+Math.abs(dy)>3) d.moved=true;
  if(d.mode==='move'){
    it.el.style.transform=`translate(${d.p0.x+dx}px,${d.p0.y+dy}px)`;
    const gx=Math.max(0,Math.min(DW_COLS-it.w,Math.round((d.p0.x+dx)/(cw+DW_GAP)))), gy=Math.max(0,Math.round((d.p0.y+dy)/(DW_ROW+DW_GAP)));
    if(gx!==it.x||gy!==it.y){ it.x=gx; it.y=gy; dwCompact(it); dwPlaceAll(it); dwPh(it); }
  } else {
    const pw=Math.max(DW_MINW*cw,d.p0.w+dx), ph=Math.max(DW_MINH*DW_ROW,d.p0.h+dy);
    it.el.style.width=Math.min(pw,DW_COLS*cw+(DW_COLS-1)*DW_GAP-d.p0.x)+'px'; it.el.style.height=ph+'px';
    const gw=Math.max(DW_MINW,Math.min(DW_COLS-it.x,Math.round((pw+DW_GAP)/(cw+DW_GAP)))), gh=Math.max(DW_MINH,Math.round((ph+DW_GAP)/(DW_ROW+DW_GAP)));
    if(gw!==it.w||gh!==it.h){ it.w=gw; it.h=gh; dwCompact(it); dwPlaceAll(it); dwPh(it); }
  }
});
function dwEnd(){
  const d=DW.drag; if(!d) return; DW.drag=null;
  const it=d.it; it.el.classList.remove('dwDragging'); $('#dwGrid').classList.remove('dwBusy');
  if(DW.ph) DW.ph.style.display='none';
  if(d.moved&&d.mode==='resize') it.auto=false;
  dwCompact(null); dwPlaceAll(); if(d.moved) dwSave();
}
document.addEventListener('pointerup',dwEnd); document.addEventListener('pointercancel',dwEnd);
document.addEventListener('dblclick',e=>{      // double-click a header = fit that widget to its content
  const h2=e.target.closest&&e.target.closest('#dwGrid section.dw>h2'); if(!h2||e.target.closest('button,input,a,.tk')) return;
  const it=DW.byId[h2.closest('section.dw').dataset.w]; if(it){ it.auto=true; dwFit(it,true); }
});
function dwRender(){
  const c=dwGet(), p=$('#dwPanel');
  p.innerHTML=`<div class="lbl">Customise dashboard</div>
   <div class="m" style="margin-bottom:8px">Drag a widget by its header · resize from the bottom-right corner · double-click a header to fit it to its content</div>
   <div style="display:flex;flex-wrap:wrap;gap:6px 18px">`+
   Object.keys(DW_NAMES).map(k=>`<label><input type="checkbox" data-dwshow="${k}" ${(c.hidden||{})[k]?'':'checked'}> ${esc(DW_NAMES[k])}</label>`).join('')+
   `</div><div style="margin-top:10px;display:flex;gap:8px;align-items:center"><button class="btn sm" data-dwfitall="1">Fit all to content</button><button class="btn sm" data-dwreset="1">Reset layout</button></div>`;
}
document.addEventListener('click',e=>{
  const t=e.target; if(!t.closest) return;
  if(t.id==='dwBtn'){ const p=$('#dwPanel'); p.classList.toggle('hidden'); if(!p.classList.contains('hidden')) dwRender(); return; }
  if(t.dataset.dwfitall){ DW.items.forEach(it=>{ it.auto=true; }); DW.items.forEach(it=>dwFit(it,false)); dwCompact(null); dwPlaceAll(); dwSave(); return; }
  if(t.dataset.dwreset){ try{ localStorage.removeItem('xanthum_dash2'); }catch(_){} location.reload(); }
});
document.addEventListener('change',e=>{
  const t=e.target; if(!t.dataset||!t.dataset.dwshow) return;
  const c=dwGet(); c.hidden=c.hidden||{}; c.hidden[t.dataset.dwshow]=!t.checked; dwSet(c); dwApply(); dwSave();
});
document.addEventListener('DOMContentLoaded',dwApply); setTimeout(dwApply,0);


// ---------- 2026-10-14: money rotation panel (sector ETFs vs S&P, 5 days) ----------
async function loadRotation(refresh){
  const box=$('#rotBox'); if(!box) return;
  let d; try{ d=await (await fetch('/api/rotation'+(refresh?'?refresh=1':''))).json(); }catch(e){ return; }
  if(d.error){ box.innerHTML='<div class="empty">'+esc(d.error)+'</div>'; return; }
  const sn=d.snapshot||{}, rows=(sn.rows||[]).slice().sort((a,b)=>b.rs5-a.rs5);
  if(!rows.length){ box.innerHTML='<div class="empty">No data yet.</div>'; return; }
  const mx=Math.max(4,...rows.map(r=>Math.abs(r.rs5)));
  const spy=sn.spy||{};
  $('#rotSub').textContent='S&P '+(spy['5d']>=0?'+':'')+fmt(spy['5d'],1)+'% · 5d';
  const bar=r=>{ const w=Math.round(Math.abs(r.rs5)/mx*50), pos=r.rs5>=0;
    return `<div style="display:flex;align-items:center;gap:8px;padding:3px 0;font-size:12.5px">
      <div style="width:150px;white-space:nowrap">${esc(r.group)} <span class="m">${esc(r.etf)}</span></div>
      <div style="flex:1;display:flex;height:14px;position:relative"><div style="width:50%;display:flex;justify-content:flex-end">${pos?'':`<div style="width:${w*2}%;background:var(--red);border-radius:2px"></div>`}</div>
        <div style="width:50%">${pos?`<div style="width:${w*2}%;background:var(--grn);border-radius:2px"></div>`:''}</div></div>
      <div style="width:64px;text-align:right" class="${pos?'g':'r'}"><b>${r.rs5>=0?'+':''}${fmt(r.rs5,1)}%</b></div>
      <div style="width:54px">${r.state==='OUT'?'<span class="badge" style="background:rgba(239,68,68,.16);color:var(--red)">OUT</span>':r.state==='IN'?'<span class="badge" style="background:rgba(34,197,94,.16);color:var(--grn)">IN</span>':''}</div></div>`; };
  const warns=(sn.out||[]).flatMap(r=>(r.warnings||[]).map(w=>`<div class="m" style="font-size:12px">⚠ ${esc(r.group)}: ${esc(w)}</div>`)).join('');
  const dr=sn.defensive_minus_cyclical_5d, ew=sn.equal_vs_cap_5d;
  box.innerHTML=`<div class="m" style="margin-bottom:6px">5-day return vs the S&P — red = money leaving, green = money arriving</div>`+rows.map(bar).join('')+
    (warns?`<div style="margin-top:8px">${warns}</div>`:'')+
    `<div class="m" style="margin-top:8px;font-size:12px">Defensives vs cyclicals ${dr>=0?'+':''}${fmt(dr,1)}% · Equal-weight vs cap-weight S&P ${ew>=0?'+':''}${fmt(ew,1)}% · updated ${esc((sn.at||'').slice(5,16).replace('T',' '))}</div>`;
}
loadRotation(); setInterval(loadRotation,300000);

// ---------- 2026-10-18: market brain — regime + tested playbook + economist note ----------
// 2026-11-14: one shared request (the page used to ask twice at once on load; each call can take ~12 s)
let _mbP=null,_mbT=0; window.mbGet=function(refresh){ if(refresh||!_mbP||Date.now()-_mbT>60000){ _mbT=Date.now(); _mbP=fetch('/api/market-brain'+(refresh?'?refresh=1':'')).then(r=>r.json()).catch(e=>{_mbP=null; throw e;}); } return _mbP; };
async function loadMarketBrain(refresh){
  const box=$('#brainBox'); if(!box) return;
  let d; try{ d=await mbGet(refresh); }catch(e){ return; }
  if(d.error||!d.brain){ box.innerHTML='<div class="empty">'+esc(d.error||'No read yet.')+'</div>'; return; }
  const b=d.brain, st=b.stance||{}, S=b.series||{};
  $('#brainSub').textContent=Object.values(b.tags||{}).join(' · ');
  const tile=(k,lbl,f,unit)=>{ const x=S[k]; if(!x) return ''; const v=x[f]; const c=(f==='last')?'':(v>=0?'g':'r');
    return `<div style="min-width:108px"><div class="m" style="font-size:11px">${esc(lbl)}</div><b class="${c}">${unit==='$'?'$':''}${fmt(v,f==='last'?2:1)}${unit==='%'?'%':''}</b></div>`; };
  const col={'FAVOURED NOW':'var(--grn)','WORKS, NORMAL STRENGTH':'var(--mut,#888)','NO EDGE IN THIS REGIME':'var(--red)','NO TESTED EDGE':'var(--red)'};
  const pb=(b.playbook&&b.playbook.rows||[]).map(x=>`<div style="display:flex;justify-content:space-between;gap:10px;font-size:13px;padding:5px 0;border-bottom:1px solid rgba(255,255,255,.07)"><span>${esc(x.label)}</span><b style="color:${col[x.verdict]||'inherit'};font-size:11.5px;letter-spacing:.04em">${esc(x.verdict.replace('WORKS, NORMAL STRENGTH','WORKS').replace('NO TESTED EDGE','NO EDGE').replace('NO EDGE IN THIS REGIME','NO EDGE'))}</b></div>`).join('');
  const pbDetail=(b.playbook&&b.playbook.rows||[]).map(x=>{ const tr=(x.cells||[]).find(c=>c.tag==='trend')||{};
    return tr.value?`<div class="m" style="font-size:11.5px">• ${esc(x.label)}: ${esc(tr.value)} market ${(tr.edge>=0?'+':'')+fmt(tr.edge,2)}% vs avg stock (±${fmt(tr.band,2)}, n=${tr.n})</div>`:''; }).join('');
  const L=d.live||{}, Q=L.quotes||{};
  const lq=(k,lbl)=>{ const x=Q[k]; if(!x) return ''; const c=x.stale?'':(x.chg_pct>=0?'g':'r');
    return `<div style="min-width:96px"><div class="m" style="font-size:11px">${esc(lbl)}${x.stale?' · last close':''}</div><b class="${c}">${x.chg_pct>=0?'+':''}${fmt(x.chg_pct,2)}%</b> <span class="m" style="font-size:11px">${fmt(x.last,2)}</span></div>`; };
  const liveHTML=Object.keys(Q).length?`<div class="lbl">⚡ Right now — ${esc(L.session||'')} <span class="m">(${esc((L.at||'').slice(11,16))})</span></div>
    <div style="display:flex;flex-wrap:wrap;gap:8px 16px;margin-bottom:6px">${lq('ES=F','S&P fut')}${lq('NQ=F','Nasdaq fut')}${lq('YM=F','Dow fut')}${lq('RTY=F','Russell fut')}${lq('^VIX','VIX')}${lq('CL=F','Oil')}${lq('GC=F','Gold')}${lq('BTC-USD','Bitcoin')}${lq('^N225','Nikkei')}${lq('^HSI','Hang Seng')}${lq('^KLSE','KLCI')}</div>
    <div style="font-size:13px;margin-bottom:4px"><b>${esc(L.read||'')}</b></div>
    ${(L.narrative||[]).slice(0,4).map(n=>`<div class="m" style="font-size:12px">🗞 ${n.url?`<a href="${esc(n.url)}" target="_blank">${esc(n.title)}</a>`:esc(n.title)} <span style="opacity:.7">${esc(n.src||'')}</span></div>`).join('')}
    <div style="height:10px"></div>`:'';
  box.innerHTML=liveHTML+`<div style="font-size:15px;margin-bottom:4px"><b>${esc(st.label||'')}</b> — ${esc(st.plan||'')}</div>
    <div class="m" style="margin-bottom:8px">Sizing: ${esc(st.sizing||'')}</div>
    <div style="display:flex;flex-wrap:wrap;gap:10px 18px;margin-bottom:10px">${tile('SPY','S&P vs high','off_high','%')}${tile('QQQ','Nasdaq vs high','off_high','%')}${tile('IWM','Small caps vs high','off_high','%')}
      ${tile('^VIX','VIX','last','')}${tile('^TNX','10-year yield','last','%')}${tile('CL=F','Oil','last','$')}${tile('HYG','Junk bonds 20d','20d','%')}${tile('^KLSE','KLCI vs high','off_high','%')}</div>
    <div class="lbl">What has worked in this kind of market</div>${pb}
    <details style="margin-top:6px"><summary class="m" style="cursor:pointer;font-size:12px">Show the numbers behind it</summary>${pbDetail}${(b.playbook&&b.playbook.notes||[]).map(n=>`<div class="m" style="font-size:11.5px">• ${esc(n)}</div>`).join('')}</details>
    <div class="lbl" style="margin-top:12px">In plain words</div>
    <div style="font-size:13.5px;line-height:1.6">${(b.note||'').split('\n').filter(x=>x.trim()).map(x=>`<p style="margin:0 0 8px">${esc(x.replace(/^\d\)\s*/,''))}</p>`).join('')}</div>
    <div class="m" style="margin-top:4px;font-size:11.5px">Updated ${esc((b.at||'').slice(5,16).replace('T',' '))} · <a href="#" onclick="loadMarketBrain(1);return false">refresh</a></div>`;
}
function mBrainRender(d){ const el=document.getElementById('mBrain'); if(!el||!d||!d.brain) return;
  const b=d.brain, st=b.stance||{}, L=d.live||{}, Q=L.quotes||{};
  const q=(k,l)=>{ const x=Q[k]; if(!x) return ''; return `<span><i>${esc(l)}</i><b class="${x.stale?'':(x.chg_pct>=0?'g':'r')}">${x.chg_pct>=0?'+':''}${fmt(x.chg_pct,1)}%</b></span>`; };
  const vix=(b.series||{})['^VIX'];
  const rows=(b.playbook&&b.playbook.rows)||[];
  const fav=rows.filter(x=>x.verdict==='FAVOURED NOW').map(x=>x.label), bad=rows.filter(x=>/NO /.test(x.verdict||'')).map(x=>x.label);
  el.innerHTML=`<div class="mbK">Market Brain</div><div class="mbS">${esc(st.label||'')}</div>
   <div class="mbP">${esc(st.plan||'')}</div>
   <div class="mbQ">${q('ES=F','S&P fut')}${q('NQ=F','Nasdaq fut')}${vix?`<span><i>VIX</i><b>${fmt(vix.last,1)}</b></span>`:''}</div>
   ${L.read?`<div class="mbR">${esc(L.read)}</div>`:''}
   ${fav.length?`<div class="mbL"><i>Do</i>${esc(fav.join(' · '))}</div>`:''}${bad.length?`<div class="mbL"><i>Avoid</i>${esc(bad.join(' · '))}</div>`:''}
   <div class="mbM">Full read ›</div>`; }
(async()=>{ try{ mBrainRender(await mbGet()); }catch(e){} })();
setInterval(async()=>{ try{ mBrainRender(await mbGet()); }catch(e){} },600000);
loadMarketBrain(); setInterval(loadMarketBrain,600000);

// ---------- 2026-10-15: scoreboard vs the index (same money, same dates, in SPY / KLCI / Hang Seng instead) ----------
async function loadBenchmark(){
  const box=$('#benchBox'); if(!box) return;
  let d; try{ d=await (await fetch('/api/benchmark')).json(); }catch(e){ return; }
  if(d.error){ box.innerHTML='<div class="empty">'+esc(d.error)+'</div>'; return; }
  const cur=window.__CUR||'$', a=d.all;
  if(!a){ box.innerHTML='<div class="empty">No paper trades yet.</div>'; return; }
  const sg=x=>(x>=0?'+':'')+fmt(x,0), pc=x=>(x>=0?'+':'')+fmt(x,2)+'%', cl=x=>x>=0?'g':'r';
  $('#benchSub').textContent='vs '+d.benchmark;
  const verdict=a.alpha>=0?`<span class="g">Ahead of the index by ${cur}${fmt(Math.abs(a.alpha),0)}</span>`:`<span class="r">Behind the index by ${cur}${fmt(Math.abs(a.alpha),0)}</span>`;
  const row=(lbl,x)=>x?`<tr><td>${esc(lbl)}</td><td>${x.n}</td><td class="${cl(x.pnl)}">${sg(x.pnl)}</td><td class="${cl(x.bench_pnl)}">${sg(x.bench_pnl)}</td><td class="${cl(x.alpha)}"><b>${sg(x.alpha)}</b></td><td>${x.beat_pct}%</td></tr>`:'';
  box.innerHTML=`<div style="font-size:15px;margin-bottom:6px">${verdict}</div>
   <div class="m" style="margin-bottom:8px">Your paper trades made <b class="${cl(a.pnl)}">${cur}${sg(a.pnl)}</b> (${pc(a.ret_pct)} on the money used). The same money in ${esc(d.benchmark)} over the same days: <b class="${cl(a.bench_pnl)}">${cur}${sg(a.bench_pnl)}</b> (${pc(a.bench_pct)}).</div>
   <div class="tblwrap"><table><thead><tr><th></th><th>Trades</th><th>Made</th><th>Index would have</th><th>Difference</th><th>Beat index</th></tr></thead><tbody>
   ${row('All trades',d.all)}${row('Closed',d.closed)}${row('Still open',d.open)}
   ${(d.lanes||[]).map(l=>row(l.label,l)).join('')}</tbody></table></div>
   <div class="m" style="font-size:11.5px;margin-top:8px">Same money, same dates, in the index instead. Daily-bar estimate; open trades use the last price. Paper trades only — your Moomoo holdings have no buy dates to compare.</div>`;
}
loadBenchmark(); setInterval(loadBenchmark,600000);

// ---------- engine events (2026-10-06): every lane, one list, final verdict shown ----------
async function loadEngineEvents(){
  const el=$('#engineEvents'); if(!el)return;
  try{ const d=await (await fetch('/api/engine-events?days=1')).json();
    const ev=d.events||[];
    if(!ev.length){el.innerHTML='<div class="empty">Nothing yet today.</div>';return;}
    const col=v=>/^(BUY|LONG)/.test(v)?'g':/WAIT/.test(v)?'a':/NO|SKIP/.test(v)?'r':'m';
    const cur=window.__CUR||'$', f=x=>x==null?'—':cur+Number(x).toFixed(Number(x)<1?4:2);
    const tile=(l,v,c)=>`<div class="evt"><div class="evl">${l}</div><div class="evv ${c||''}">${v}</div></div>`;
    // reason: split the sentence blob into short points (· / ; / . ), max 3, each trimmed
    const pts=s=>String(s||'').replace(/[“”"]/g,'').split(/ · |; |\. (?=[A-Z])/).map(x=>x.trim()).filter(Boolean).slice(0,3).map(x=>x.length>95?x.slice(0,92)+'…':x);
    const pct=(x,e)=>(x==null||!e)?'':`<div class="evd">${(x/e-1)>=0?'+':'−'}${Math.abs((x/e-1)*100).toFixed(1)}%</div>`;
    const junk=x=>/^(all you need to know|entry ~|stop |read more|click|see more)/i.test(x)||x.length<6;
    el.innerHTML='<div class="evgrid">'+ev.map(e=>{
      const l=e.levels, c=col(e.verdict), why=pts(e.detail).filter(x=>!junk(x));
      const t=(lab,v,cl,d)=>`<div class="evt"><div class="evl">${lab}</div><div class="evv ${cl||''}">${v}</div>${d||''}</div>`;
      return `<div class="evcard ${c}">
        <div class="evtop"><span class="evtk">${esc(e.ticker)}</span><span class="evname">${esc(e.name||'')}</span><span class="evpill ${c}">${esc(e.verdict)}</span>
          ${e.conviction!=null?`<span class="evconv"><b>${e.conviction}</b>/10</span>`:''}</div>
        <div class="evlane">${esc(e.lane)} · ${esc(fmtSigTime(Date.parse(e.at.length<=16?e.at+':00':e.at)/1000)||e.at.slice(11,16))}</div>
        ${l?`<div class="evtiles">${t('Entry',f(l.entry))}${t('Stop',f(l.stop),'r',pct(l.stop,l.entry))}${t('Target 1',f(l.t1),'g',pct(l.t1,l.entry))}${t('Target 2',f(l.t2),'g',pct(l.t2,l.entry))}</div>`:''}
        ${why.length?`<div class="evwhy">${why.map(x=>`<div class="evpt">${esc(x)}</div>`).join('')}</div>`:''}
      </div>`}).join('')+'</div>';
  }catch(_){ setTimeout(loadEngineEvents,5000); }
}
loadEngineEvents(); setInterval(loadEngineEvents,120000);

// ---------- privacy eyes (2026-10-06): hide Total assets / Open P&L / Winners-Losers; remembered per browser ----------
function _privGet(){try{return JSON.parse(localStorage.getItem('xanthum_priv')||'{}')}catch(e){return {}}}
function togglePriv(k){const p=_privGet();p[k]=!p[k];try{localStorage.setItem('xanthum_priv',JSON.stringify(p))}catch(e){}applyPriv();}
function applyPriv(){const p=_privGet();
  document.querySelectorAll('[data-priv]').forEach(el=>{const on=!!p[el.dataset.priv];el.classList.toggle('privHidden',on);
    const b=el.querySelector('.privEye');if(b){b.textContent=on?'🙈':'👁';b.title=on?'Show':'Hide';}});}
(function(){const st=document.createElement('style');st.textContent=`
 .privEye{background:none;border:0;cursor:pointer;font-size:13px;opacity:.55;padding:0 2px;margin-left:4px;vertical-align:middle}
 .privEye:hover{opacity:1}
 .privHidden .big,.privHidden .sub,.privHidden .kv,.privHidden svg,.privHidden canvas,.privHidden .ring,.privHidden .ringwrap,.privHidden .ringlegend,.privHidden .wl{filter:blur(9px);user-select:none;pointer-events:none}`;
 document.head.appendChild(st);})();

// ---------- ticker suggestions for Case File / Research inputs ----------
// Seeded with a static baseline of common large-cap tickers so the
// autocomplete has something to show from a cold start (previously it was
// empty until MooMoo positions loaded, so typing the first letter showed
// nothing if you hadn't opened the Positions panel yet). Scan results and
// MooMoo holdings both top this up as they load.
const KNOWN_TICKERS=new Set(["AAPL","MSFT","GOOGL","GOOG","AMZN","NVDA","META","TSLA","AVGO","AMD",
  "NFLX","INTC","CRM","ORCL","ADBE","QCOM","TXN","MU","PYPL","UBER","SHOP","SQ","COIN","PLTR",
  "SOFI","RIVN","LCID","F","GM","BA","DIS","NKE","SBUX","MCD","KO","PEP","WMT","COST","TGT",
  "JPM","BAC","WFC","GS","MS","V","MA","AXP","XOM","CVX","JNJ","PFE","MRNA","UNH","ABBV",
  "T","VZ","TMUS","CSCO","IBM","HPQ","DELL","GME","AMC","SPY","QQQ","DIA","IWM"]);
function addTickerSuggestions(tickers){
  let changed=false;
  (tickers||[]).forEach(t=>{ if(t && !KNOWN_TICKERS.has(t)){KNOWN_TICKERS.add(t);changed=true;} });
  if(!changed)return;
  const html=[...KNOWN_TICKERS].sort().map(t=>`<option value="${esc(t)}">`).join('');
  const cf=$('#cfTickerList'); if(cf)cf.innerHTML=html;
}
function renderTickerSuggestions(){
  const html=[...KNOWN_TICKERS].sort().map(t=>`<option value="${esc(t)}">`).join('');
  const cf=$('#cfTickerList'); if(cf)cf.innerHTML=html;
}
document.addEventListener('DOMContentLoaded',renderTickerSuggestions);

// ---------- fast quote tick: real prices, flickering numbers, ~2s cadence ----------
let CUR_POS=[],CUR_SUMMARY={},LAST_PX={};
function flash(el,dir){
  if(!el)return;
  el.classList.remove('tick-up','tick-dn');
  void el.offsetWidth; // restart animation
  el.classList.add(dir>0?'tick-up':'tick-dn');
}
async function tickQuotes(){
  if(!CUR_POS.length)return;
  const tickers=CUR_POS.map(p=>p.ticker).join(',');
  let quotes;
  try{ quotes=(await (await fetch('/api/quotes?t='+encodeURIComponent(tickers))).json()).quotes||{}; }
  catch(e){ return; }
  // THE BUG: this used to recompute heroTotal/heroPnl from whatever subset
  // of tickers /api/quotes happened to return THIS tick, then overwrite the
  // display unconditionally. openbb_bridge.get_quote() does one real
  // network call per ticker every 2s — any single one failing or getting
  // rate-limited (common with 8-10 positions) meant that ticker silently
  // dropped out of the total, so "Open P&L" would flicker toward $0 or a
  // wrong partial number every time a quote hiccupped, which reads as
  // "just not updating" / stuck on a bad value. Fix: fall back to the last
  // known-good price for any ticker missing from this tick's response, so
  // a flaky quote never corrupts the total — it just reuses the last real
  // price for that one name until the feed recovers.
  let mktVal=0,totPnl=0,missing=0;
  CUR_POS.forEach(p=>{
    const px=quotes[p.ticker]||LAST_PX[p.ticker];
    if(!px){missing++;return;}
    const prev=LAST_PX[p.ticker];
    mktVal+=px*p.qty;
    const pnlD=(px-p.cost_price)*p.qty;
    const pnlP=p.cost_price?((px-p.cost_price)/p.cost_price*100):0;
    totPnl+=pnlD;
    if(prev!==undefined&&px!==prev){
      const dir=px>prev?1:-1;
      const pxEl=document.querySelector(`#px-${CSS.escape(p.ticker)}`);
      const pnlEl=document.querySelector(`#pnl-${CSS.escape(p.ticker)}`);
      const pctEl=document.querySelector(`#pnlpct-${CSS.escape(p.ticker)}`);
      if(pxEl){pxEl.textContent=fmt(px,2);flash(pxEl,dir);}
      if(pnlEl){
        pnlEl.className=pnlD>=0?'g':'r';
        pnlEl.style.fontWeight='800';
        pnlEl.textContent=`${pnlD>=0?'+':''}${fmt(pnlD)} (${pnlP>=0?'+':''}${fmt(pnlP,1)}%)`;
        flash(pnlEl,dir);
      }
      if(pctEl){pctEl.className=pnlP>=0?'g':'r';pctEl.textContent=`${pnlP>=0?'+':''}${fmt(pnlP,1)}%`;flash(pctEl,dir);}
    }
    LAST_PX[p.ticker]=px;
  });
  // If every single position missed both a fresh quote AND a cached last-good
  // price (e.g. right after page load, before LAST_PX has ever been filled,
  // and the feed happens to fail on the very first tick), leave the hero
  // numbers exactly as they are — loadPortfolio()'s real server-computed
  // total is still correct on screen; better to show a beat-late number than
  // a fabricated $0.00.
  if(missing>=CUR_POS.length)return;
  const heroTotal=$('#heroTotal'),heroPnl=$('#heroPnl'),heroMkt=$('#heroMktVal');
  if(heroTotal){
    const newTotal=(CUR_SUMMARY.cash||0)+mktVal;
    if(heroTotal.textContent!==fmc(newTotal)){
      const dir=newTotal>=parseFloat(heroTotal.textContent.replace(/[^0-9.-]/g,''))?1:-1;
      heroTotal.textContent=fmc(newTotal);flash(heroTotal,dir);
    }
  }
  if(heroMkt)heroMkt.textContent=fmc(mktVal);
  if(heroPnl){
    heroPnl.className='big '+(totPnl>=0?'g':'r');
    heroPnl.textContent=(totPnl>=0?'+':'')+fmc(totPnl);
  }
}

// Tracks tickers with a deep-dive running or rendered. THE BUG: loadPortfolio()
// re-runs on a 60s timer and used to rebuild this whole section, wiping out any
// in-flight "Full analysis" — which takes minutes. That's exactly why it showed
// "running… fetching…" and then went blank. Never clobber those cards.
const openDives=new Set();
let lastPosKey='';

function renderPositions(pos){
  if(!pos.length){$('#positions').innerHTML='<div class="empty">No open positions.</div>';lastPosKey='';return;}
  const posKey=pos.map(p=>p.ticker).sort().join(',');
  // THE ACTUAL BUG: this used to only guard against a rebuild while a deep-dive
  // was open. But loadPortfolio() re-runs on every re-sync (now every 30s) and
  // called renderPositions() every time — which rebuilt #positions' innerHTML
  // from scratch, tearing out the chart <div> that renderLeveledChart() had
  // already drawn into. renderedCharts still said "already rendered" so the
  // chart never got redrawn into the new DOM → it flashed once, then vanished
  // on the very next refresh. Fix: only do the full (chart-destroying) rebuild
  // when the actual set of held tickers changes; otherwise just patch numbers.
  if(openDives.size || posKey===lastPosKey){
    // Refresh only the P&L numbers in place; leave the analysis panes + charts alone.
    pos.forEach(p=>{
      const el=document.querySelector(`#pnl-${CSS.escape(p.ticker)}`);
      if(el){
        el.className=p.pnl_dollar>=0?'g':'r';
        el.style.fontWeight='800';
        el.textContent=`${p.pnl_dollar>=0?'+':''}${fmc(p.pnl_dollar)} (${p.pnl_pct>=0?'+':''}${fmt(p.pnl_pct,1)}%)`;
      }
    });
    return;
  }
  lastPosKey=posKey;
  $('#positions').innerHTML=pos.map(p=>`
    <div class="pcard" id="pc-${esc(p.ticker)}">
      <div class="phead">
        <div><span class="ptk">${esc(p.ticker)}</span>
          ${p.name&&p.name!==p.ticker?`<span class="m" style="margin-left:7px">${esc(p.name)}</span>`:''}
          ${p.source==='manual'?`<span class="pill" style="margin-left:8px;font-size:10.5px" title="Added by hand">✍ manual</span>`:''}
          <span class="m" style="margin-left:9px">${fmt(p.qty,4)} @ ${fmt(p.cost_price)}</span>
          <span class="m" style="margin-left:9px">live <b id="px-${esc(p.ticker)}" style="color:var(--txt)">${fmt(p.current_price)}</b></span></div>
        <div style="display:flex;gap:11px;align-items:center">
          <span id="pnl-${esc(p.ticker)}" class="${p.pnl_dollar>=0?'g':'r'}" style="font-weight:800">
            ${p.pnl_dollar>=0?'+':''}${fmc(p.pnl_dollar)} (${p.pnl_pct>=0?'+':''}${fmt(p.pnl_pct,1)}%)</span>
          <button class="btn sm mag" onclick="holdCheck('${esc(p.ticker)}')">Hold or sell?</button>
          <button class="btn sm" onclick="deepDive('${esc(p.ticker)}')">Full analysis</button>
          ${p.source==='manual'?`<button class="btn sm" title="Edit shares / cost" onclick="mhEdit('${esc(p.id)}','${esc(p.ticker)}',${p.qty},${p.cost_price})">✏</button>
          <button class="btn sm" title="Remove this holding" onclick="mhDel('${esc(p.id)}','${esc(p.ticker)}')">✕</button>`:''}
        </div>
      </div>
      <div id="hv-${esc(p.ticker)}" style="margin-top:8px"></div>
      <div class="lbl" style="margin-top:8px">Live chart · support/resistance/entry/stop/target labeled</div>
      <div id="pchart-${esc(p.ticker)}"></div>
      <div id="pd-${esc(p.ticker)}"></div>
    </div>`).join('');
  loadHoldVerdicts();
  // Chart shows immediately for every holding — no click needed, like the
  // Gold/Crypto tab. Guarded so a 60s portfolio refresh doesn't tear down
  // and rebuild charts you're already looking at.
  // 2026-10-31 perf: charts load only when the card scrolls into view (8 × 40 KB + 1–2.5 s each at page open before),
  // and never on the phone, where the position chart is hidden anyway.
  const phone=window.matchMedia('(max-width:700px)').matches;
  pos.forEach(p=>{
    if(renderedCharts.has(p.ticker)||phone)return;
    const el=document.getElementById('pchart-'+p.ticker); if(!el)return;
    const go=()=>{ if(renderedCharts.has(p.ticker))return; renderedCharts.add(p.ticker); renderLeveledChart('pchart-'+p.ticker, p.ticker); };
    if(!('IntersectionObserver' in window)){ go(); return; }
    const io=new IntersectionObserver(es=>{ if(es.some(e=>e.isIntersecting)){ io.disconnect(); go(); } },{rootMargin:'300px'});
    io.observe(el);
  });
}
const renderedCharts=new Set();

// Hold / sell / DCA verdict shown on every position automatically — kept
// fresh server-side (holdings_review.py), no tap needed.
async function loadHoldVerdicts(){
  let d; try{ d=await (await fetch('/api/holdings-review')).json(); }catch(e){ return; }
  Object.entries(d||{}).forEach(([tk,r])=>{
    if(tk.startsWith('_')) return;
    const box=document.getElementById('hv-'+tk); if(!box||!r) return;
    if(r.error){ box.innerHTML=`<div class="m" style="font-size:12px">Hold/sell read unavailable: ${esc(r.error)}</div>`; return; }
    const act=r.action||r.verdict;
    const col=/SELL/.test(act)?'r':/TRIM/.test(act)?'a':/DCA|ADD/.test(act)?'g':'m';
    box.innerHTML=`<div class="flagbox" style="margin:0;border-color:rgba(255,255,255,.14);background:rgba(255,255,255,.03);color:var(--txt)">
      <b class="${col}" style="font-size:15px">${esc(act)}</b> <span class="m">· engine ${esc(r.verdict)} ${r.score>=0?'+':''}${r.score} · updated ${esc((d._at||'').replace('T',' '))}</span>
      ${r.why?`<div style="margin-top:3px">${esc(r.why)}</div>`:''}
      ${(r.risk||[]).map(x=>`<div class="a" style="font-size:12px">${esc(x)}</div>`).join('')}
      ${(r.steps||[]).length?`<ol style="margin:4px 0 0 18px;font-size:12.5px;line-height:1.6">${r.steps.map(x=>`<li>${esc(x)}</li>`).join('')}</ol>`:''}
      <div style="font-size:12px;margin-top:4px">${(r.top_for||[]).slice(0,2).map(x=>`<span class="g">▲ ${esc(x)}</span>`).join(' · ')} ${(r.top_against||[]).slice(0,2).map(x=>`<span class="r">▼ ${esc(x)}</span>`).join(' · ')}</div></div>`;
  });
}

async function deepDive(tk){
  const box=$('#pd-'+tk);
  openDives.add(tk);
  const t0=Date.now();
  const el=()=>Math.round((Date.now()-t0)/1000);
  box.innerHTML='<div class="empty"><span class="spin"></span> Starting…</div>';
  let job;
  try{
    job=await (await fetch('/api/position/'+encodeURIComponent(tk),{method:'POST'})).json();
  }catch(e){
    openDives.delete(tk);
    box.innerHTML=`<div class="empty a">Couldn't reach the server: ${esc(e.message)}.
      Is <code>python server.py</code> still running in your terminal?</div>`;
    return;
  }
  poll(job.id,(st)=>{
    box.innerHTML=`<div class="empty"><span class="spin"></span> ${esc(st.status)}
      <span class="m">· ${el()}s elapsed</span></div>`;
  },(res)=>{
    openDives.delete(tk);
    if(!res){box.innerHTML='<div class="empty a">No result came back from the server.</div>';return;}
    if(res.error){box.innerHTML=`<div class="empty a">${esc(res.error)}</div>`;return;}
    const st=(res.stance||'').replace('-','');
    box.innerHTML=`
      <div style="display:flex;gap:11px;align-items:center;margin:13px 0 4px;flex-wrap:wrap">
        ${res.name&&res.name!==res.ticker?`<span class="m">${esc(res.name)} (${esc(res.ticker)})</span>`:''}
        <span class="badge ${st.toLowerCase()}">${esc(res.stance)}</span>
        <span>${esc(res.headline)}</span></div>
      <div class="lbl" style="margin-top:6px">Live chart · support/resistance/entry/stop/target labeled</div>
      <div id="chart-${esc(tk)}" style="margin-bottom:12px"></div>
      ${levelsHTML(res.levels)}
      <div class="reasons">
        <div class="rbox"><h4 class="g">Reasons to hold</h4>
          <ul>${(res.keep||[]).map(x=>`<li>${esc(x)}</li>`).join('')||'<li class="m">Nothing strongly supportive right now.</li>'}</ul></div>
        <div class="rbox"><h4 class="r">Reasons to sell / trim</h4>
          <ul>${(res.concern||[]).map(x=>`<li>${esc(x)}</li>`).join('')||'<li class="m">No major concerns flagged.</li>'}</ul></div>
      </div>
      <h2 style="margin-top:20px">News &amp; Sentiment </h2>${newsHTML(res.intel)}
      <div style="margin-top:20px">
        <h2 style="display:inline-block;margin:0">AI Bull/Bear Debate</h2>
        <span class="m" style="margin-left:8px">· runs on demand</span>
        <div id="debate-${esc(tk)}" style="margin-top:8px">
          <button class="btn sm" onclick="runDebate('${esc(tk)}')">🥊 Run Bull/Bear Debate</button>
        </div>
      </div>`;
    renderLeveledChart('chart-'+tk, tk);
  });
}

async function runDebate(tk){
  const box=$('#debate-'+tk);
  box.innerHTML='<div class="empty"><span class="spin"></span> Running the bull/bear debate…</div>';
  let job;
  try{
    job=await (await fetch('/api/position-debate/'+encodeURIComponent(tk),{method:'POST'})).json();
  }catch(e){
    box.innerHTML=`<div class="empty a">Couldn't reach the server: ${esc(e.message)}.</div>`;
    return;
  }
  poll(job.id,(st)=>{
    box.innerHTML=`<div class="empty"><span class="spin"></span> ${esc(st.status)}</div>`;
  },(res)=>{
    if(!res||res.error){box.innerHTML=`<div class="empty a">${esc((res&&res.error)||'No result came back.')}</div>`;return;}
    box.innerHTML=debateHTML(res.ta);
  });
}

// ---------- job polling ----------
function poll(id,onProg,onDone){
  let misses=0;
  const iv=setInterval(async()=>{
    try{
      const r=await fetch('/api/job/'+id);
      if(!r.ok)throw new Error('HTTP '+r.status);
      const st=await r.json();
      misses=0;
      if(st.state==='done'){clearInterval(iv);onDone(st.result);}
      else if(st.state==='error'){clearInterval(iv);onDone({error:st.error});}
      else onProg(st);
    }catch(e){
      // Don't die on one hiccup — but don't hang forever silently either.
      if(++misses>=5){
        clearInterval(iv);
        onDone({error:'Lost contact with the server ('+e.message+
          '). Check the terminal running python server.py.'});
      }
    }
  },2000);
}

// ---------- morning scan : execution pipeline ----------
const SCAN_STAGES=[
  {t:'Build Universe',ic:'◆'},
  {t:'Fetch Chart Data',ic:'▤'},
  {t:'Score & Rank',ic:'≡'},
  {t:'TradingAgents Debate',ic:'⚔'},
  {t:'News & Sentiment',ic:'◎'},
  {t:'Auto Paper-Trade',ic:'✎'}
];
function renderPipe(activeIdx,done){
  $('#scanPipe').innerHTML=SCAN_STAGES.map((s,i)=>{
    let cls='pipe-step';
    if(done||i<activeIdx)cls+=' done';
    else if(i===activeIdx)cls+=' active';
    const mark=(done||i<activeIdx)?'✓':(i===activeIdx?s.ic:s.ic);
    return `<div class="${cls}"><span class="ic">${mark}</span>
      <div class="n">STEP ${i+1}/6</div><div class="t">${s.t}</div></div>`;
  }).join('');
}
function pipeLog(line,cls){
  const el=$('#scanLog');
  el.innerHTML+=`<div class="${cls||''}">› ${esc(line)}</div>`;
  el.scrollTop=el.scrollHeight;
}
let scanModeType='general';
let _scanJobId=null;
$('#scanModeGeneral').onclick=()=>{scanModeType='general';$('#scanModeGeneral').classList.add('on');$('#scanModeCustom').classList.remove('on');$('#scanCustomFields').classList.add('hidden');};
$('#scanModeCustom').onclick=()=>{scanModeType='custom';$('#scanModeCustom').classList.add('on');$('#scanModeGeneral').classList.remove('on');$('#scanCustomFields').classList.remove('hidden');};

function scanBody(){
  const mode=$('#scanMode').value;
  const market=$('#scanMarket').value;
  const body={mode,market};
  if(scanModeType==='custom'){
    body.risk=$('#scanRisk').value;
    const sector=$('#scanSector').value.trim();
    if(sector)body.sector=sector;
    const maxHold=$('#scanMaxHold').value;
    if(maxHold)body.max_hold_days=parseInt(maxHold,10);
  }
  return body;
}

function finishScan(res,mode,b,fromCache){
  window.__scanBrain=res.brain||null;window.__scanRot=res.rotation||null;
  b.disabled=false;b.textContent='Run market research';
  $('#scanStopBtn').classList.add('hidden');
  _scanJobId=null;
  renderPipe(0,true);
  if(res.cancelled){
    const {done,total}=res.progress||{};
    pipeLog(`Stopped — ${done!=null?done+'/'+total+' tickers read before stopping':'stopped'} `+
            `(${res.cancelled_at_stage||'checkpoint'}). Nothing further ran.`,'a');
    checkScanResumable();
    return;
  }
  if(res.error){pipeLog(res.error,'a');return;}
  pipeLog((fromCache?'Already scanned today for this mode/market — showing that result instantly, no repeat debate run. '
                    :'Done — ')+`${res.cards.length} signals, ${res.universe} tickers scanned.`
          +(res.resumed?' (resumed from a stopped scan)':''),'grn');
  if(res.paper_added){pipeLog(`✓ ${res.paper_added} signal(s) auto-added to Paper Trade at today's prices.`,'grn');}
  checkScanResumable();
  renderForming(res.forming||[]);
  renderScanExtras(res);
  renderLong(res.long_cards||[]);
  if(document.body.dataset.hz==='long' && res.long_mode!=='berkshire') runLongBerkshire();
  if(!res.cards.length){
    $('#scanCards').innerHTML=`<div class="empty">No ${mode==='buy'?'LONG':mode==='short'?'SHORT':''} buy is clean enough today. ${(res.forming||[]).length?'See "Setups forming" below — those are one step away, with the exact trigger to watch.':'Run again another day.'}</div>`;
    return;
  }
  {const _t=res._saved_at||Date.now()/1000; res.cards.forEach(c=>{if(!c._at)c._at=_t;});}
  $('#scanCards').innerHTML=res.cards.map(c=>signalCard(c)).join('');
  // charts now render when stage 1 is opened (pipeline card)
  addTickerSuggestions(res.cards.map(c=>c.ticker));
}

async function runScan(resume){
  const b=$('#scanBtn');b.disabled=true;b.textContent=resume?'Resuming…':'Scanning…';
  $('#scanStopBtn').classList.remove('hidden');
  $('#scanResumeBtn').classList.add('hidden');
  $('#scanProg').classList.remove('hidden');
  $('#scanLog').innerHTML='';
  renderPipe(0,false);
  const body=scanBody();
  if(resume)body.resume=true;
  const mode=body.mode;

  // Instant path, added 2026-09-17: check for an already-completed scan
  // today (same mode/market) BEFORE spinning up the job/poll/pipeline UI at
  // all — a repeat click just renders the cached result immediately instead
  // of visibly "running" a scan that's actually a no-op on the backend.
  if(!resume){
    try{
      const c=await (await fetch(`/api/scan-cache?mode=${encodeURIComponent(mode)}&market=${encodeURIComponent(body.market)}`)).json();
      if(c.cached&&c.result){
        renderPipe(SCAN_STAGES.length-1,false);
        pipeLog('Already scanned today — showing this morning\'s result now.','cyn');
        finishScan(c.result,mode,b,true);
        return;
      }
    }catch(e){/* cache check failing just falls through to a real scan */}
  }

  pipeLog((resume?'Resuming previous scan':'Execution pipeline started')+' — mode: '+(mode==='buy'?'Buy ideas only':mode==='short'?'Short ideas only':'Buy + Short')+(scanModeType==='custom'?' · Custom filters applied':''),'cyn');
  let lastStage=-1;
  const job=await (await fetch('/api/scan',{method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify(body)})).json();
  _scanJobId=job.id;
  poll(job.id,st=>{
    const idx=(typeof st.stage==='number')?st.stage:0;
    renderPipe(idx,false);
    if(idx!==lastStage){
      lastStage=idx;
      pipeLog((SCAN_STAGES[idx]?SCAN_STAGES[idx].t:st.status)+' — '+st.status,'cyn');
    }
  },res=>finishScan(res,mode,b,!!res.from_cache));
}
$('#scanBtn').onclick=()=>runScan(false);
$('#scanResumeBtn').onclick=()=>runScan(true);
$('#scanStopBtn').onclick=async()=>{
  if(!_scanJobId)return;
  $('#scanStopBtn').disabled=true;$('#scanStopBtn').textContent='Stopping…';
  await fetch('/api/job/'+_scanJobId+'/cancel',{method:'POST'});
  $('#scanStopBtn').disabled=false;$('#scanStopBtn').textContent='■ Stop';
};

// On page load, and after every scan finishes/stops, check whether there's
// a stopped scan sitting there that can be picked up instead of re-reading
// every chart from scratch.
async function checkScanResumable(){
  try{
    const r=await (await fetch('/api/scan/resumable')).json();
    const btn=$('#scanResumeBtn');
    if(r.available){
      btn.textContent=`↻ Resume previous scan (${r.done}/${r.total} already read)`;
      btn.classList.remove('hidden');
    }else{
      btn.classList.add('hidden');
    }
  }catch(_){/* resume is a nice-to-have, never block the page on it */}
}
checkScanResumable();
// 2026-10-06: show today's scan (the one already sent to Telegram) as soon as the page opens — no click, no re-run.
(async function(){try{
  const body=scanBody();
  const c=await (await fetch(`/api/scan-cache?mode=${encodeURIComponent(body.mode)}&market=${encodeURIComponent(body.market)}`)).json();
  if(c.cached&&c.result){$('#scanProg').classList.remove('hidden');finishScan(c.result,body.mode,$('#scanBtn'),true);}
}catch(_){}})();

// 'Setups forming' — one condition away from a buy, with the exact trigger.
const FORMING_LABEL={wait_pullback:'Wait for pullback',momentum_turn:'Momentum turning',golden_cross:'About to cross',reclaim:'Reclaim the 10-day'};
function bkBlock(b){
  if(!b.verdict) return `<div class="m" style="margin-top:6px">🏛 AI Berkshire: ${esc(b.note||'not run')}</div>`;
  const col=b.verdict==='PASS'?'var(--grn)':b.verdict==='FAIL'?'var(--red)':'var(--mut,#888)';
  const sc=b.scores||{};
  return `<div style="margin-top:7px;padding:7px 9px;border-left:3px solid ${col};background:rgba(128,128,128,.06)">
    <b style="color:${col}">🏛 AI Berkshire ${esc(b.verdict)}</b> <span class="m">info ${esc(b.info_grade||'?')}${b.buy_zone?' · buy zone '+esc(b.buy_zone):''}</span>
    <div class="m" style="margin-top:3px">${Object.entries(sc).map(([k,v])=>esc(k)+' '+v+'/5').join(' · ')}</div>
    <div style="margin-top:3px">${esc(b.one_line||'')}</div>
    ${(b.vetoes||[]).length?`<div class="m" style="color:var(--red)">Vetoes: ${b.vetoes.map(esc).join('; ')}</div>`:''}</div>`;
}
let LONG_BK_RUNNING=false;
async function runLongBerkshire(){
  if(LONG_BK_RUNNING) return; LONG_BK_RUNNING=true;
  const box=$('#longBox'); if(box) box.insertAdjacentHTML('afterbegin','<div class="panel m" id="bkRun"><span class="spin"></span> Long-term mode: running the AI Berkshire checklist instead of the bull/bear debate…</div>');
  try{
    const j=await (await fetch('/api/scan/long-berkshire',{method:'POST'})).json();
    poll(j.id,st=>{const e=$('#bkRun'); if(e) e.innerHTML='<span class="spin"></span> '+esc(st.status||'');},r=>{
      LONG_BK_RUNNING=false;
      if(r.error){ const e=$('#bkRun'); if(e) e.innerHTML='⚠️ '+esc(r.error); return; }
      renderLong(r.long_cards||[]);
    });
  }catch(e){ LONG_BK_RUNNING=false; }
}
function renderLong(cards){
  const box=$('#longBox'); if(!box)return;
  if(!cards.length){box.innerHTML='<h3 style="margin:0 0 6px">Long-term ideas (3–6 months)</h3><div class="empty">None today.</div>';return;}
  box.innerHTML='<h3 style="margin:0 0 4px">Long-term ideas (3–6 months)</h3><div class="cards">'+
   cards.map(c=>`<div class="card"><div style="display:flex;justify-content:space-between"><b>${c.ticker}</b><span class="m">conviction ${c.conviction}/10</span></div>
   <div class="m">${c.name||''}</div>
   <div style="margin:7px 0">Entry ~$${c.price} · Stop $${c.stop} · T1 $${c.target_1} · T2 $${c.target_2}</div>
   <div class="m">${c.reason}</div>
   <div style="margin-top:6px"><b>Catalysts:</b><ul style="margin:3px 0 0 16px">${(c.catalysts||[]).map(x=>`<li>${x}</li>`).join('')}</ul></div>
   ${c.berkshire?bkBlock(c.berkshire):''}
   <div class="m" style="margin-top:6px">Exit: ${c.trail}. Hold: ${c.hold}.</div>
   ${(c.sizing&&c.sizing.qty)?`<div class="m">Size: ${c.sizing.qty} shares (~$${Math.round(c.sizing.notional).toLocaleString()})</div>`:''}</div>`).join('')+'</div>';
}

function renderRotationPicks(res){
  let box=$('#scanRotation');
  if(!box){ const f=$('#scanForming'); if(!f) return; box=document.createElement('div'); box.id='scanRotation'; box.style.marginTop='16px'; f.parentNode.insertBefore(box,f); }
  const r=res.rotation; if(!r){ box.innerHTML=''; return; }
  const cur=window.__CUR||'$', tk=t=>`<span class="tk g" data-tk="${esc(t)}" style="cursor:pointer">${esc(t)}</span>`;
  let h=`<h2>Where the money is going </h2><div class="panel">`;
  h+=`<div style="padding:3px 0"><b class="g">IN</b> ${(r.in||[]).map(x=>esc(x.group)+' <span class="m">'+(x.rs5>=0?'+':'')+x.rs5+'</span>').join(' · ')||'—'}</div>`;
  h+=`<div style="padding:3px 0"><b class="r">OUT</b> ${(r.out||[]).map(x=>esc(x.group)+' <span class="m">'+x.rs5+'</span>').join(' · ')||'—'}</div>`;
  if((r.picks||[]).length){
    h+=`<div class="lbl" style="margin-top:10px">🛒 Buy list from the groups getting money (above 50-day, not overheated)</div><div class="tblwrap"><table><thead><tr><th>Stock</th><th>Group</th><th>Entry</th><th>Stop</th><th>T1</th><th>T2</th><th>vs S&P 20d</th><th>RSI</th></tr></thead><tbody>`+
      r.picks.map(p=>`<tr><td>${tk(p.ticker)}</td><td>${esc(p.group)}</td><td>${cur}${fmt(p.price)}</td><td>${cur}${fmt(p.stop)} <span class="m">(-${p.risk_pct}%)</span></td><td>${cur}${fmt(p.t1)}</td><td>${cur}${fmt(p.t2)}</td><td>${p.rs20>=0?'+':''}${p.rs20}%</td><td>${p.rsi}</td></tr>`).join('')+`</tbody></table></div>`;
  } else h+=`<div class="m" style="margin-top:8px">No clean buy in the groups getting money today.</div>`;
  if((r.holdings||[]).length){
    h+=`<div class="lbl" style="margin-top:12px">📦 Your holdings</div>`+r.holdings.map(x=>`<div style="padding:4px 0">${tk(x.ticker)} <b>${esc(x.action||x.verdict||'?')}</b>${x.group_state==='OUT'?' <span class="r">⚠ group being sold</span>':x.group_state==='IN'?' <span class="g">group getting money</span>':''} <span class="m">${esc((x.step||'').slice(0,130))}</span></div>`).join('');
  }
  h+=`<div class="m" style="font-size:11.5px;margin-top:8px">Rotation is context, not a proven timing signal — each pick is logged and graded vs the S&P.</div></div>`;
  box.innerHTML=h;
  $$('#scanRotation [data-tk]').forEach(el=>el.onclick=()=>openResearch(el.dataset.tk));
}
function renderScanExtras(res){
  try{ renderRotationPicks(res); }catch(e){ console.warn(e); }
  let bar=$('#scanReportBar');
  if(!bar){ const f=$('#scanForming'); if(f){ bar=document.createElement('div'); bar.id='scanReportBar'; bar.style.margin='14px 0 0'; f.parentNode.insertBefore(bar,f); } }
  if(bar) bar.innerHTML=`<a class="btn sm mag" href="/report/scan" target="_blank">📄 Export this Morning Scan (PDF)</a> `;
  let box=$('#scanExtras');
  if(!box){ const f=$('#scanForming'); if(!f) return; box=document.createElement('div'); box.id='scanExtras'; box.style.marginTop='16px'; f.parentNode.insertBefore(box,f); }
  if(res.insider_buys===undefined){
    box.innerHTML=`<div class="panel m">🕵📣 Insider buying + Voices haven't been added to this scan yet — click <b>Run Morning Scan</b> and they'll be filled in (no second debate charge).</div>`; return; }
  const ib=res.insider_buys||[], vo=res.voices||{}, dr=res.earnings_drift||[];
  if(!ib.length && !(vo.buy_calls||[]).length && !(vo.buy_list||[]).length && !dr.length){
    box.innerHTML=`<div class="panel m">🕵 No insider cluster buying and 📣 no buy calls from the people you follow in today's scan.</div>`; return; }
  const tk=t=>`<span class="tk g" data-tk="${esc(t)}" style="cursor:pointer">${esc(t)}</span>`;
  let h=`<h2>Who's buying </h2><div class="panel">`;
  if(ib.length) h+=`<div class="lbl">🕵 Insider buying (2+ insiders, open market, 30 days)</div>`+ib.map(x=>`<div style="padding:5px 0">${tk(x.ticker)} ${esc(x.why)}</div>`).join('');
  if((vo.buy_calls||[]).length) h+=`<div class="lbl" style="margin-top:10px">📣 Buy calls from people you follow</div>`+vo.buy_calls.map(cl=>`<div style="padding:5px 0"><b>${esc(cl.person)}</b> ${cl.tickers.map(tk).join(' ')} <span class="m">[${esc(cl.source)}] ${esc(cl.why||cl.title)}</span></div>`).join('');
  if((vo.buy_list||[]).length) h+=`<div class="lbl" style="margin-top:10px">🧭 Voices + Prediction buy list</div>`+vo.buy_list.map(b=>`<div style="padding:5px 0">${tk(b.symbol)} zone ${esc(b.buy_zone||'')} · stop $${b.stop} <span class="m">${esc((b.reasons||[])[0]||'')}</span></div>`).join('');
  if(dr.length) h+=`<div class="lbl" style="margin-top:10px">📈 Earnings beats holding their gap</div>`+dr.map(x=>`<div style="padding:5px 0">${tk(x.ticker)} ${esc(x.why)}</div>`).join('');
  box.innerHTML=h+`</div>`;
  $$('#scanExtras [data-tk]').forEach(el=>el.onclick=()=>openResearch(el.dataset.tk));
}
function renderForming(list){
  const box=$('#scanForming'); if(!box) return;
  if(!list.length){ box.innerHTML=''; return; }
  box.innerHTML=`<h2>Setups forming </h2>
    <div class="panel"><div class="tblwrap"><table><thead><tr><th>Stock</th><th>Price</th><th>What it's waiting for</th><th>Trigger level</th><th></th></tr></thead><tbody>${
    list.map(f=>`<tr><td><b>${esc(f.ticker)}</b> <span class="m">${esc(f.name!==f.ticker?f.name:'')}</span>${f.above_200d?' <span class="badge buy" title="Price above its 200-day average">200D ✓</span>':''}</td>
      <td>${esc(f.currency_symbol)}${fmt(f.price)}</td>
      <td><span class="badge hold">${esc(FORMING_LABEL[f.kind]||f.kind)}</span><div class="sub" style="margin-top:4px">${esc(f.trigger)}</div></td>
      <td><b>${esc(f.currency_symbol)}${fmt(f.level)}</b></td>
      <td><button class="btn sm mag" onclick="openResearch('${esc(f.ticker)}')">Research</button></td></tr>`).join('')
    }</tbody></table></div></div>`;
}

// Shows how many shares XANTHUM would actually buy, sized off your real
// MooMoo buying power (conviction-weighted) — or says plainly that it
// couldn't reach a live account and fell back to a flat $1,000 notional,
// rather than presenting both as equally grounded numbers.
function trackHTML(t){
  if(!t||!t.trades) return '';
  return `<div class="m" style="font-size:11.5px;margin:4px 0">📊 Past paper trades at ${esc(t.bucket)} conviction: <b>${t.win_rate}%</b> won over ${t.trades} trades (${t.total_pnl>=0?'+':''}${window.__CUR}${fmt(t.total_pnl)})${t.reliable?'':' — small sample, treat as early'}.</div>`;
}
function auditHTML(a){
  if(!a) return '';
  if(a.passed) return `<div class="m" style="font-size:11.5px;margin:6px 0">✅ Signal audit passed — data and every 8+/10 rule checked.</div>`;
  const items=[...(a.fixes||[]),...(a.issues||[])];
  return `<div class="flagbox" style="margin:8px 0;${a.blocked?'':'border-color:rgba(255,190,80,.35);background:rgba(255,190,80,.06);color:var(--txt)'}">
    ${a.blocked?'⛔ <b>Blocked by the signal audit</b> — not traded':'🛠 <b>Auto-corrected by the signal audit</b>'}
    ${items.map(x=>`<div style="font-size:12px;margin-top:2px">· ${esc(x)}</div>`).join('')}</div>`;
}
function chainHTML(c){
  const ch=c.chain; if(!ch||!ch.conclusion) return '';
  const k=ch.conclusion, col=k.direction==='UP'?'g':k.direction==='DOWN'?'r':'m';
  const rows=(ch.chain||[]).map(x=>`<div style="font-size:11.5px;margin-top:2px"><span class="m">${esc(x.date||'')}</span> ${x.dir>0?'🟢':x.dir<0?'🔴':x.kind==='scheduled'?'📅':'🟡'} ${esc(x.text||'')}</div>`).join('');
  return `<div class="flagbox" style="margin:8px 0;border-color:rgba(255,255,255,.14);background:rgba(255,255,255,.03);color:var(--txt)">
    <div>🔗 <b>Chain:</b> <b class="${col}">${esc(k.verdict||'')} ${k.direction==='UP'?'▲':k.direction==='DOWN'?'▼':''}</b> <span class="m">(${k.confidence||'?'}/10${k.fallback?', no-AI fallback':''})</span></div>
    <div style="margin-top:3px">${esc(k.why||'')}</div>
    <div class="m" style="font-size:11.5px;margin-top:3px">Next: ${esc(k.next_catalyst||'—')} · Wrong if: ${esc(k.what_breaks_it||'—')}</div>
    <details style="margin-top:4px"><summary class="m" style="font-size:11.5px;cursor:pointer">${(ch.chain||[]).length} linked facts</summary>${rows}
    ${(ch.context||[]).map(x=>`<div class="m" style="font-size:11.5px;margin-top:2px">· ${esc(x)}</div>`).join('')}</details></div>`;
}
function insiderEventsHTML(c){
  const ir=c.insider_read, ev=c.catalysts||{};
  if(!ir && !c.insider_cluster && !c.voices_read && !(ev.recent||[]).length && !(ev.upcoming||[]).length) return '';
  const col=ir?(ir.vote<=-0.4?'r':ir.vote>=0.4?'g':'m'):'m';
  let h=`<div class="flagbox" style="margin:8px 0;border-color:rgba(255,255,255,.14);background:rgba(255,255,255,.03);color:var(--txt)">`;
  if(c.insider_cluster) h+=`<div class="g">🟢 <b>INSIDER BUYING:</b> ${esc(c.insider_cluster.why)}</div>`;
  if(c.voices_read){const v=c.voices_read; h+=`<div>📣 <b>Voices:</b> ${v.mentions} mention(s) (${v.bullish}▲/${v.bearish}▼) by ${(v.people||[]).map(esc).join(', ')}${(v.buy_calls_by||[]).length?` · <b class="g">BUY call</b> by ${v.buy_calls_by.map(esc).join(', ')}`:''}</div>`;}
  if(ir) h+=`<div>🕵 <b>Insiders:</b> <span class="${col}">${esc(ir.why)}</span>${(ir.sellers||[]).length?`<div class="m" style="font-size:11.5px">sellers: ${ir.sellers.map(esc).join(', ')}</div>`:''}</div>`;
  (ev.recent||[]).slice(0,3).forEach(x=>{h+=`<div style="margin-top:3px">${x.impact==='bearish'?'🔴':x.impact==='bullish'?'🟢':'🟡'} ${esc(x.event||'')} <span class="m">(${esc(x.impact||'')}, size ${x.magnitude||'?'}/3)</span></div>`;});
  (ev.upcoming||[]).slice(0,2).forEach(u=>{h+=`<div style="margin-top:3px">📅 ${esc(u.event||'')} <span class="m">${u.imminent||u.days_away===1?'— imminent':u.days_away!=null?`— in ${u.days_away}d`:''}</span></div>`;});
  const lin=(c.lineage||[]).find(l=>l.stage==='insider_events');
  if(lin) h+=`<div class="m" style="font-size:11.5px;margin-top:4px">${esc(lin.detail)}</div>`;
  return h+'</div>';
}
function riskPlanHTML(r){
  if(!r) return '';
  const col={risk_on:'g',caution:'a',risk_off:'r'}[r.regime]||'m';
  return `<div class="flagbox" style="margin:8px 0;border-color:rgba(255,255,255,.14);background:rgba(255,255,255,.03);color:var(--txt)">
    <b>Real-money size:</b> ${r.shares} sh ≈ ${window.__CUR}${fmt(r.notional)} (${r.pct_of_account}% of account) ·
    if the stop hits you lose ≈ <b>${window.__CUR}${fmt(r.risk_dollars)}</b> (${r.risk_pct}%)
    <div class="m" style="font-size:11.5px;margin-top:3px">Market: <span class="${col}">${esc(r.regime.replace('_','-'))}</span> (${(r.regime_notes||[]).map(esc).join(' · ')}) · ${(r.why||[]).map(esc).join(' · ')}</div></div>`;
}
function sizingHTML(s, price){
  if(!s || !s.qty) return '';
  const basisLine = s.basis==='moomoo'
    ? `${s.pct_of_power}% of your real MooMoo buying power`
    : `flat $1,000 sizing — MooMoo not connected, so this isn't based on your real buying power`;
  return `<div class="panel edge ${s.basis==='moomoo'?'grn':'amb'}" style="margin-top:9px;padding:11px 14px">
    <div class="lbl" style="margin-bottom:5px">Suggested size</div>
    <div style="font-size:14px;font-weight:800">${fmt(s.qty,4)} shares <span class="m" style="font-weight:400;font-size:11px">
      (~${window.__CUR}${fmt(s.notional)} at ${window.__CUR}${fmt(price)})</span></div>
    <div class="m" style="margin-top:4px;font-size:10.5px">${esc(basisLine)}</div>
  </div>`;
}

// Shows whether independent methods (TradingAgents debate, Kronos price-
// forecast, the 11 backtested strategies) actually agree with the chart-
// rules direction on this card — never a fixed win-rate claim, just honest
// cross-checking. Disagreement is shown, not hidden.
const LENS_LABEL = {trading_agents:'AI Debate', strategies:'Backtested rules', smc:'Smart Money Concepts'};
function confluenceHTML(cf){
  if(!cf || !cf.total) return '';
  const pct = Math.round(100*cf.agree/cf.total);
  const cls = cf.agree===cf.total ? 'grn' : cf.agree===0 ? 'mag' : 'amb';
  const rows = Object.entries(cf.lenses||{}).map(([k,l])=>{
    const name = LENS_LABEL[k]||k;
    if(l.vote==null){
      const msNote = k==='smc' && l.market_structure ? ` — ${esc(l.market_structure.detail||'')}` :
        (l.reason?` (${esc(l.reason)})`:'');
      return `<div class="m" style="font-size:10.5px">· ${esc(name)}: no opinion${msNote}</div>`;
    }
    const mark = l.agrees ? '<span class="g">✓ agrees</span>' : '<span class="r">✗ disagrees</span>';
    let extra='';
    if(k==='strategies' && l.longs!=null) extra=` — ${l.longs} long / ${l.shorts} short / ${l.flat} flat`;
    if(k==='kronos' && l.change_pct!=null) extra=` — ${l.change_pct>0?'+':''}${l.change_pct}% forecast`;
    if(k==='smc' && l.market_structure) extra=` — ${esc(l.market_structure.event||'')}: ${esc(l.market_structure.detail||'')}`;
    return `<div class="m" style="font-size:10.5px">· ${esc(name)}: <b>${esc(l.vote)}</b> ${mark}${extra}</div>`;
  }).join('');
  return `<div class="panel edge ${cls}" style="margin-top:9px;padding:11px 14px">
    <div class="lbl" style="margin-bottom:5px">${cf.total<2?`Only ${cf.total} of 3 cross-checks gave an opinion (${cf.agree?'it agrees':'it disagrees'}) — not a consensus`:`Cross-check: ${cf.agree} of ${cf.total} methods with an opinion agree`}</div>
    ${cf.total<2?'':`<div style="font-size:14px;font-weight:800">${pct}% agreement</div>`}
    <div style="margin-top:6px">${rows}</div>
  </div>`;
}

// Technicals gauge — removed 2026-09-21. It scored trend+momentum on a
// -3..+3 scale that bucketed anything >=2 as "Strong buy", so any Uptrend
// ticker (the vast majority of what the scanner surfaces day to day) showed
// "Strong buy" on the dial even when the card's actual synthesized call was
// HOLD or worse — two big, contradictory verdicts on the same card. The
// underlying trend/momentum reads are already shown plainly in
// technicalBoxesHTML() below; this widget was redundant with those AND
// actively misleading, so it's gone rather than re-tuned.

// Trend / Momentum / Support / Resistance as four matched boxes, added
// 2026-09-13 — same underlying numbers that were already in c.reason and
// c.levels, just pulled into their own scannable boxes instead of buried in
// a paragraph. Trend/momentum come from run.py's structured trend/momentum
// reads; support/resistance reuse the existing levels data.
const TREND_CLS = {'Uptrend':'g','Downtrend':'r','Sideways / mixed':'a','Unavailable':'m'};
const MOMENTUM_CLS = {'Bullish':'g','Bearish':'r','Overbought':'a','Oversold':'a','Neutral':'m','Unavailable':'m'};
function technicalBoxesHTML(c){
  const t=c.trend, m=c.momentum, lv=c.levels;
  if(!t && !m && !lv) return '';
  const topRes = lv && lv.resistance && lv.resistance[0];
  const topSup = lv && lv.support && lv.support[0];
  const box=(label,valLabel,valCls,detail)=>`<div class="panel edge" style="padding:10px 12px">
      <div class="lbl" style="font-size:10px;margin-bottom:5px">${esc(label)}</div>
      <div style="font-size:14px;font-weight:800" class="${valCls||''}">${esc(valLabel)}</div>
      <div class="m" style="font-size:10px;margin-top:3px;line-height:1.35">${esc(detail||'')}</div>
    </div>`;
  let html = `<div class="techgrid" style="display:grid;grid-template-columns:repeat(2,1fr);gap:9px;margin-top:9px">`;
  if(t) html+=box('Trend', t.label, TREND_CLS[t.label]||'', t.detail);
  if(m) html+=box('Momentum', m.label, MOMENTUM_CLS[m.label]||'', m.detail);
  html+=box('Resistance', topRes?`${window.__CUR}${fmt(topRes.price)}`:'—', 'r',
    topRes?`${topRes.dist_pct>0?'+':''}${topRes.dist_pct}% away · ${topRes.touches} touch${topRes.touches>1?'es':''}`:'No clear level found');
  html+=box('Support', topSup?`${window.__CUR}${fmt(topSup.price)}`:'—', 'g',
    topSup?`${topSup.dist_pct}% away · ${topSup.touches} touch${topSup.touches>1?'es':''}`:'No clear level found');
  html+='</div>';
  return html;
}

// Sentiment velocity badge, added 2026-09-13 — shows whether Reddit
// mentions are accelerating vs the trailing baseline (see
// sentiment_history.py), not just today's raw count. Renders nothing if
// there isn't enough prior-day history yet — an honest floor, not a guess.
function sentimentVelocityHTML(sv){
  if(!sv) return '';
  if(sv.velocity_pct==null){
    return `<div class="m" style="font-size:10.5px;margin-top:6px">📈 Sentiment velocity: ${esc(sv.note||'new chatter, no baseline yet')}</div>`;
  }
  const up = sv.velocity_pct > 0;
  const cls = Math.abs(sv.velocity_pct) < 20 ? 'm' : (up ? 'g' : 'r');
  return `<div class="m" style="font-size:10.5px;margin-top:6px">📈 Sentiment velocity:
    <b class="${cls}">${up?'+':''}${sv.velocity_pct}%</b> vs ${sv.days_sampled}-day baseline
    (today ${sv.today} mentions vs avg ${sv.avg_prior})</div>`;
}

// Synthesis verdict — reconciles chart/debate/gauge into ONE call, added
// 2026-09-16. c.synthesis is null only if the backend call itself failed
// (fails soft); "no_signal" (nothing has a read yet) renders nothing since
// there's nothing useful to say.
const SYNTH_CLS = {'BUY':'g','SELL':'r','HOLD':'a'};
function synthesisHTML(s){
  if(!s || s.agreement==='no_signal') return '';
  const cls=SYNTH_CLS[s.call]||'m';
  const badge=s.agreement==='split' ? '⚠ SOURCES CONFLICT' : s.agreement==='unanimous' ? '✓ UNANIMOUS' : '◐ THIN EVIDENCE';
  return `<div class="panel edge ${cls==='r'?'mag':cls==='g'?'grn':'amb'}" style="padding:10px 12px;margin-top:9px">
    <div class="lbl" style="margin-bottom:4px">🎯 Synthesized call <span class="m" style="font-size:10.5px">· ${esc(badge)}</span></div>
    <div style="font-size:16px;font-weight:800" class="${cls}">${esc(s.call)}</div>
    <div class="m" style="font-size:11px;margin-top:4px;line-height:1.4">${esc(s.detail||'')}</div>
  </div>`;
}

// Cross-listing divergence flag, added 2026-09-13 — only renders for the
// small curated set of genuinely dual-listed tickers (see cross_listing.py);
// c.cross_listing is null for every other card. Only shows a loud amber box
// when actually flagged; otherwise a quiet one-line "checked, in line" note
// so the presence of a dual listing is always visible, not just the alarms.
function crossListingHTML(x){
  if(!x) return '';
  if(x.hk_return_pct==null || x.us_return_pct==null){
    return `<div class="m" style="font-size:10.5px;margin-top:6px">🔗 Cross-listing (${esc(x.hk_ticker)} / ${esc(x.us_ticker)}): ${esc(x.note||'no divergence data today')}</div>`;
  }
  if(!x.flagged){
    return `<div class="m" style="font-size:10.5px;margin-top:6px">🔗 Cross-listing ${esc(x.hk_ticker)}/${esc(x.us_ticker)}: in line
      (${x.hk_return_pct>=0?'+':''}${x.hk_return_pct}% vs ${x.us_return_pct>=0?'+':''}${x.us_return_pct}% over ${x.lookback_days}d)</div>`;
  }
  return `<div class="panel edge amb" style="padding:8px 10px;margin-top:6px;font-size:11px">
    ⚠ Cross-listing divergence: ${esc(x.hk_ticker)} ${x.hk_return_pct>=0?'+':''}${x.hk_return_pct}% vs
    ${esc(x.us_ticker)} ${x.us_return_pct>=0?'+':''}${x.us_return_pct}% over ${x.lookback_days}d
    (${x.divergence_pp}pp gap). ${esc(x.note||'')}</div>`;
}

// Key catalysts / key downside, added 2026-09-13 — pulls the strongest
// bull and bear points straight from the actual debate (ta.bull_case /
// ta.bear_case) rather than inventing a separate "catalysts" concept the
// engine doesn't otherwise track. First 1-2 sentences only, matching the
// short executive-summary length elsewhere on the card; the full text is
// still available in the collapsed debate section below.
function catalystDownsideHTML(ta){
  if(!ta || (!ta.bull_case && !ta.bear_case)) return '';
  const firstSentences=(txt,n)=>(txt||'').split(/(?<=[.!?])\s+/).slice(0,n).join(' ');
  let html='<div class="techgrid" style="display:grid;grid-template-columns:1fr 1fr;gap:9px;margin-top:9px">';
  if(ta.bull_case) html+=`<div class="panel edge grn" style="padding:10px 12px">
      <div class="lbl" style="font-size:10px;margin-bottom:5px">🐂 Key catalyst</div>
      <div style="font-size:11.5px;line-height:1.4">${esc(firstSentences(ta.bull_case,2))}</div>
    </div>`;
  if(ta.bear_case) html+=`<div class="panel edge mag" style="padding:10px 12px">
      <div class="lbl" style="font-size:10px;margin-bottom:5px">🐻 Key downside</div>
      <div style="font-size:11.5px;line-height:1.4">${esc(firstSentences(ta.bear_case,2))}</div>
    </div>`;
  html+='</div>';
  return html;
}

// Risk:reward visualization, added 2026-09-13 — turns price/stop/target
// into actual account-level dollar figures using the real sizing this card
// already computed, instead of leaving you to do the arithmetic yourself.
// Win probability is ONLY shown when there's a real number behind it (a
// quant-validated card's pooled backtest win_rate) — never a made-up
// figure derived from conviction, since conviction is not a probability
// and presenting it as one would be dishonest.
// Horizontal stop→entry→target bar, added 2026-09-17 per direct feedback:
// "try to map the data onto graph and show rather than writing whole
// chunk" — the numbers below were already real, this just gives them a
// position on a scale instead of only a number list. Pure geometry over
// the same price/stop/target1/target2 this card already has — nothing new
// computed, nothing invented.
function rrBarHTML(c){
  const price=c.price, stop=c.stop, t1=c.target_1, t2=c.target_2;
  if(price==null||stop==null||t1==null) return '';
  const isLong=c.signal==='LONG';
  const pts=[stop,price,t1].concat(t2!=null?[t2]:[]);
  const lo=Math.min(...pts), hi=Math.max(...pts);
  const span=(hi-lo)||1;
  const pctOf=v=>Math.max(0,Math.min(100,((v-lo)/span)*100));
  const stopPct=pctOf(stop), pricePct=pctOf(price), t1Pct=pctOf(t1), t2Pct=t2!=null?pctOf(t2):null;
  // Risk zone = between stop and entry; reward zone = between entry and T1.
  const riskLeft=Math.min(stopPct,pricePct), riskWidth=Math.abs(pricePct-stopPct);
  const rewardLeft=Math.min(pricePct,t1Pct), rewardWidth=Math.abs(t1Pct-pricePct);
  const marker=(pct,label,cls,val)=>`<div style="position:absolute;left:${pct}%;top:0;bottom:0;transform:translateX(-50%);display:flex;flex-direction:column;align-items:center">
      <div style="width:2px;height:100%;background:currentColor" class="${cls}"></div>
    </div>
    <div style="position:absolute;left:${pct}%;top:100%;transform:translateX(-50%);margin-top:4px;text-align:center;white-space:nowrap">
      <div class="m" style="font-size:10.5px">${esc(label)}</div>
      <div style="font-size:10.5px;font-weight:700" class="${cls}">${window.__CUR}${fmt(val)}</div>
    </div>`;
  return `<div style="position:relative;height:14px;margin:10px 4px 34px 4px;background:var(--panel2);border-radius:3px;overflow:visible">
    <div style="position:absolute;left:${riskLeft}%;width:${riskWidth}%;top:0;bottom:0;background:rgba(240,71,94,.35)"></div>
    <div style="position:absolute;left:${rewardLeft}%;width:${rewardWidth}%;top:0;bottom:0;background:rgba(34,211,168,.35)"></div>
    ${marker(stopPct,'STOP','r',stop)}
    ${marker(pricePct,isLong?'ENTRY':'ENTRY','cyn',price)}
    ${marker(t1Pct,'T1','g',t1)}
    ${t2Pct!=null?marker(t2Pct,'T2','g',t2):''}
  </div>`;
}
function riskRewardHTML(c){
  if(!c.price || !c.stop || !c.target_1) return '';
  const qty = (c.sizing && c.sizing.qty) || null;
  const riskPerShare = Math.abs(c.price - c.stop);
  const gainPerShare = Math.abs(c.target_1 - c.price);
  const acctRisk = qty ? riskPerShare*qty : null;
  const expReturn = qty ? gainPerShare*qty : null;
  const winProb = (c.tier && c.tier.indexOf('quant_validated')===0 && c.win_rate!=null) ? c.win_rate : null;
  return `<div class="panel edge amb" style="margin-top:9px;padding:11px 14px">
    <div class="lbl" style="margin-bottom:2px">⚖ Risk : Reward </div>
    ${rrBarHTML(c)}
    <div class="kv" style="font-size:13px">
      <span>Risk/share <b class="r">${window.__CUR}${fmt(riskPerShare)}</b></span>
      <span>Gain/share (T1) <b class="g">${window.__CUR}${fmt(gainPerShare)}</b></span>
      <span>R:R <b>${c.rr_t1||'—'}</b></span>
      ${winProb!=null?`<span>Win rate <b class="${winProb>=50?'g':'a'}">${winProb}%</b> <span class="m" style="font-size:10.5px">(pooled backtest)</span></span>`:''}
    </div>
    ${acctRisk!=null?`<div class="kv" style="font-size:13px;margin-top:6px">
      <span>Potential risk <b class="r">${window.__CUR}${fmt(acctRisk)}</b></span>
      <span>Potential gain <b class="g">${window.__CUR}${fmt(expReturn)}</b></span>
      <span class="m" style="font-size:10px">at your sized position (${fmt(qty,4)} sh)</span>
    </div>`:`<div class="m" style="font-size:10px;margin-top:6px">Add a size to see potential $ risk/gain — MooMoo not connected or size not computed for this card.</div>`}
    ${winProb==null?'':''}
  </div>`;
}

// Re-presents facts the card already computed (R:R, earnings, macro window,
// confluence agreement, stop sanity) as a scannable checklist instead of
// leaving you to dig for them across the reasons/news/confluence blocks.
// Informational only — nothing here gates or blocks a signal.
function checklistHTML(items){
  if(!items || !items.length) return '';
  const rows = items.map(it=>{
    const mark = it.ok===true ? '<span class="g">☑</span>' : it.ok===false ? '<span class="r">☒</span>' : '<span class="m">—</span>';
    return `<div style="display:flex;gap:8px;align-items:baseline;padding:3px 0;font-size:10.5px">
      ${mark} <span>${esc(it.label)}</span> <span class="m" style="margin-left:auto">${esc(it.note||'')}</span>
    </div>`;
  }).join('');
  return `<details style="margin-top:9px"><summary class="m" style="cursor:pointer;font-size:10.5px">
    ☑ Operation checklist ▾</summary><div style="margin-top:6px">${rows}</div></details>`;
}

// Quant-validated evidence block, added 2026-09-09 — see strategy_rank.py.
// Deliberately never blended with the AI-debate section: a quant card is
// backed by a real, pooled backtest (win rate/profit factor across the
// whole day's universe), NOT a live AI debate, and this evidence block
// says so plainly rather than hiding the difference.
function quantEvidenceHTML(c){
  return `<div class="panel edge amb" style="margin-top:9px;padding:11px 14px">
    <div class="lbl" style="margin-bottom:5px">📊 Quant-validated — ${esc(c.strategy_name||'')}, no live AI debate on this one</div>
    <div class="kv" style="font-size:13px">
      <span>Win rate <b>${c.win_rate!=null?c.win_rate+'%':'—'}</b></span>
      <span>Profit factor <b class="${(c.profit_factor||0)>=1.5?'g':'a'}">${c.profit_factor??'—'}</b></span>
      <span>Pooled trades <b>${c.pooled_trades??'—'}</b> <span class="m" style="font-size:10.5px">(across today's whole universe)</span></span>
    </div>
    
  </div>`;
}

// One decisive line at the very top of every scan card — added 2026-09-25
// per direct feedback ("no point reading all the debate, technical and the
// whole thing but still don't know if it's a buy or a no buy"). Derived
// only from what the card already decided (signal, conviction floor,
// AI-vs-chart agreement, R:R) — no new judgement, just said plainly. Every
// non-buy says WHY in one line, and what's below it is the evidence.
function cardVerdictHTML(c){
  const cs=esc(c.currency_symbol||'$');
  const taLens=c.confluence&&c.confluence.lenses&&c.confluence.lenses.trading_agents;
  const aiDisagrees=!!(taLens&&taLens.vote&&taLens.agrees===false);
  let v, cls, why;
  if(c.signal==='LONG' && !c.below_bar && !aiDisagrees){
    v='BUY'; cls='g';
    why=`Entry around ${cs}${fmt(c.price)}, stop ${cs}${fmt(c.stop)} (${c.price&&c.stop?((c.stop/c.price-1)*100).toFixed(1)+'%':'—'}), first target ${cs}${fmt(c.target_1)}${c.rr_t1?` — risking 1 to make ${c.rr_t1}`:''}.`;
    if(c.confirm&&c.confirm.confirmed===false) why+=' Not yet confirmed on a second scan — smaller size or wait for the repeat.';
  } else if(c.signal==='SHORT' && !c.below_bar && !aiDisagrees){
    v='SELL / AVOID'; cls='r';
    why=`Downtrend setup — if you hold it, the stop-out level is ${cs}${fmt(c.stop)}; don't buy into it.`;
  } else {
    v='NO BUY'; cls='m';
    why = c.below_bar ? (c.below_bar_reason||'Below the quality bar today.')
        : aiDisagrees ? 'The chart says one thing, the AI debate says the opposite — conflicting signals, so no clean entry.'
        : c.signal==='NO TRADE' ? 'No clean setup right now — trend and levels don\'t line up, or the reward isn\'t worth the risk.'
        : (c.reason||'Not a clean setup today.');
  }
  return `<div class="execcard ${cls}" style="margin:10px 0 12px">
    <div class="execwho">🧭 BOTTOM LINE${c.conviction!=null?` · conviction ${c.conviction}/10`:''}</div>
    <div class="execbig ${cls}">${v}</div>
    <div class="execwhy">${esc(why)}</div>
    <button class="btn sm amb" style="margin-top:4px" onclick="openDeepDive('${esc(c.ticker)}')">📄 Deep Dive Report</button>
  </div>`;
}
// Opens Research with the ticker and starts the Deep Dive — reuses today's
// cached debate from the scan, so it doesn't re-run the whole debate.
function openDeepDive(tk){
  $('.navtab[data-page="research"]').click();
  $('#rTicker').value=tk;
  window.scrollTo({top:0,behavior:'smooth'});
  $('#ddBtn').click();
}

function _cardVerdict(c){
  const taLens=c.confluence&&c.confluence.lenses&&c.confluence.lenses.trading_agents;
  const aiDis=!!(taLens&&taLens.vote&&taLens.agrees===false);
  if(c.signal==='LONG'&&!c.below_bar&&!aiDis) return ['BUY','g'];
  if(c.signal==='SHORT'&&!c.below_bar&&!aiDis) return ['AVOID','r'];
  return ['NO BUY','m'];
}
// 2026-10-19 PIPELINE CARD (owner: "no more chunks of text — simple top, arrow, then the evidence in clean blocks").
// Top = ticker · BUY/NO BUY · conviction · entry · support · resistance · stop · target. One arrow opens the 7 stages,
// each stage is its own box with a header + one-line verdict and opens only when clicked. Same data as before, re-arranged.
function _stage(n,icon,title,line,body,extra){
  if(!body||!String(body).trim()) body='<div class="m" style="font-size:12px">Nothing for this stage today.</div>';
  return `<details class="pstage" ${extra||''}><summary><span class="pnum">${String(n).padStart(2,'0')}</span>
    <span class="ptitle">${esc(title)}</span><span class="pline">${line||''}</span><svg class="parr" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></summary>
    <div class="pbody">${body}</div></details>`;
}
function fmtSigTime(sec){ if(!sec) return ''; const d=new Date(sec*1000);
  try{return d.toLocaleString('en-GB',{weekday:'short',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',hour12:false,timeZone:'Asia/Kuala_Lumpur'})+' MYT';}catch(e){return '';} }
function signalCard(c){
  const cs=esc(c.currency_symbol||window.__CUR||'$');
  const [v,vc]=_cardVerdict(c);
  const lv=c.levels||{};
  const sup=(lv.support||[])[0], res=(lv.resistance||[])[0];
  const tier=c.tier||'';
  const isQuantTier=tier.indexOf('quant_validated')===0, isQuantOnly=tier==='quant_validated';
  const wrapId=`cardwrap-${esc(c.ticker)}-${esc(c.strategy_id||'na')}`;
  const cell=(lab,val,cls)=>val==null||val===''?'':`<div class="pcell"><div class="plab">${lab}</div><div class="pval ${cls||''}">${val}</div></div>`;
  const ta=c.ta||{}, tr=c.tested_setup||{};
  const trendL=(c.trend&&c.trend.label)||'', momL=(c.momentum&&c.momentum.label)||'';
  const chainV=c.chain&&c.chain.conclusion?`${c.chain.conclusion.verdict||''} ${c.chain.conclusion.direction==='UP'?'▲':c.chain.conclusion.direction==='DOWN'?'▼':''}`:'';
  const ir=c.insider_read;
  const insLine=c.insider_cluster?'<span class="g">insider cluster BUYING</span>':ir?(ir.vote>=0.4?'<span class="g">insiders lean buy</span>':ir.vote<=-0.4?'<span class="r">insider selling</span>':'insiders neutral'):(c.catalyst_list||[]).length?`${c.catalyst_list.length} catalyst(s)`:'no insider signal';
  const lin=c.lineage||[];
  const aud=c.audit?(c.audit.blocked?'<span class="r">blocked by audit</span>':c.audit.passed?'<span class="g">audit passed</span>':'auto-corrected'):'';
  const s1=`${c.cross_listing?crossListingHTML(c.cross_listing):''}${spark(c.series)}<div class="sub">${esc(c.reason||'')}</div>
    ${technicalBoxesHTML(c)}${levelsHTML(c.levels)}
    <div class="lbl" style="margin:10px 0 4px">Live chart · levels labeled</div><div id="chart-scan-${esc(c.ticker)}" class="pchart"></div>`;
  const s2=`${(c.conviction_why||[]).length?`<div class="sub">${c.conviction_why.map(esc).join('<br>')}</div>`:''}
    ${tr.base_rate?`<div class="pnote">📊 ${esc(tr.base_rate)}</div>`:''}
    ${c.quality?`<div class="m" style="font-size:12px;margin-top:6px">Quality grade <b>${esc(c.quality.grade||'')}</b> ${esc(c.quality.note||'')}</div>`:''}
    ${isQuantTier?quantEvidenceHTML(c):''}${confluenceHTML(c.confluence)}`;
  const s3=`${c.debated===false?`<div class="pnote">No AI debate today — it is switched off to save AI cost, so there is no bull-vs-bear text for this card. Everything else (chart, tested setup, backtested rules, insiders, news, market) did run. <a href="#" onclick="openResearch('${esc(c.ticker)}');return false">Run the debate for this stock</a></div>`:''}${isQuantOnly?`<button class="btn sm" id="qdBtn-${esc(c.ticker)}-${esc(c.strategy_id||'na')}" onclick="runQuantDebate('${esc(c.ticker)}','${esc(c.strategy_id||'')}')">🤖 Run AI debate on this too</button>`:''}
    ${c.debated===false?'':synthesisHTML(c.synthesis)}${debateHTML(c.ta)}`;
  const isEtf=/\b(ETF|Fund|Index|Trust|Shares)\b/i.test(c.name||'')&&!/\bInc\b/.test(c.name||'');
  const s4=`${insiderEventsHTML(c)}${(c.catalyst_list||[]).length?`<div class="sub">${c.catalyst_list.map(x=>'• '+esc(typeof x==='string'?x:(x.text||x.headline||JSON.stringify(x)))).join('<br>')}</div>`:''}${sentimentVelocityHTML(c.sentiment_velocity)}`||'';
  const s4x=s4.replace(/<[^>]*>/g,'').trim()?s4:`<div class="m" style="font-size:12px">${isEtf?'This is an ETF (a basket of stocks), so it has no insider filings, Voices or company events. Nothing to show here.':'Checked insider filings, Voices, options and company events — nothing found for this stock.'}</div>`;
  const s5=`${chainHTML(c)}${catalystDownsideHTML(c.ta)}
    ${c.peer_bear_line&&!isEtf?`<div class="pnote">⚖️ ${esc(c.peer_bear_line)} <a href="#" onclick="openResearch('${esc(c.ticker)}');loadPeers('${esc(c.ticker)}');loadBear('${esc(c.ticker)}');return false">full</a></div>`:''}
    <div style="margin-top:8px">${newsHTML(c.intel)}</div>`;
  const _B=window.__scanBrain, _R=window.__scanRot;
  const _in=_R&&(_R.in||[]).slice(0,4).map(x=>x.group+' '+(x.rs5>0?'+':'')+x.rs5+'%').join(', '), _out=_R&&(_R.out||[]).slice(0,4).map(x=>x.group+' '+x.rs5+'%').join(', ');
  const s6b=_B?`<div class="sub"><b>${esc(_B.stance&&_B.stance.label||'')}</b> — ${esc(_B.stance&&_B.stance.plan||'')}</div>
    ${_R?`<div class="m" style="font-size:12px;margin-top:6px">Money flowing in (5 days vs S&amp;P): ${esc(_in||'—')}<br>Money flowing out: ${esc(_out||'—')}</div>`:''}`:'';
  const s6=`${s6b}${c.regime_note?`<div class="pnote">🧠 ${esc(c.regime_note)}</div>`:''}${c.rotation_note?`<div class="pnote">🔄 ${esc(c.rotation_note)}</div>`:''}`;
  const s7=`${lineageHTML(lin).replace('<details style="margin-top:11px">','<details open>')}${auditHTML(c.audit)}${trackHTML(c.track_record)}
    ${riskRewardHTML(c)}${riskPlanHTML(c.risk_plan)}${sizingHTML(c.sizing, c.price)}${checklistHTML(c.checklist)}
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px">
      <button class="btn sm amb" onclick="openDeepDive('${esc(c.ticker)}')">📄 Deep Dive</button>
      <a class="btn sm" href="/memo/${encodeURIComponent(c.ticker)}" target="_blank">Research memo (PDF)</a>
      ${c.price&&c.signal!=='NO TRADE'?`<button class="btn sm" onclick="addPaperTrade('${esc(c.ticker)}',${c.price},'${esc(c.signal)} signal, conviction ${c.conviction}/10',${c.sizing&&c.sizing.qty?c.sizing.qty:'null'},'${c.signal==='SHORT'?'SHORT':'LONG'}',${c.stop!=null?c.stop:'null'},${c.target_1!=null?c.target_1:'null'},${c.target_2!=null?c.target_2:'null'},${c.strategy_id?`'${esc(c.strategy_id)}'`:'null'})">📝 Paper trade</button>`:''}
    </div>`;
  const setupName={power:'POWER',shock:'SHOCK',leader_dip:'LEADER DIP',etf_dip:'ETF DIP',breakout_volume:'BREAKOUT',trend:'trend'}[c.setup]||'';
  return `<div class="sigcard ${vc}" id="${wrapId}">
    <div class="ptop">
      <div class="pid"><span class="ptk">${esc(c.ticker)}</span>${c.name&&c.name!==c.ticker?`<span class="pname">${esc(c.name)}</span>`:''}</div>
      <div class="pverd ${vc}">${v}</div>
      <div class="pconv"><b>${c.conviction??'—'}</b><span>/10</span></div>
    </div>
    <div class="pgrid">${cell('Entry',c.price?cs+fmt(c.price):'')}${cell('Support',sup?cs+fmt(sup.price):'—','g')}${cell('Resistance',res?cs+fmt(res.price):'—','r')}${cell('Stop',c.stop?cs+fmt(c.stop):'','r')}${cell('Target',c.target_1?cs+fmt(c.target_1):'','g')}</div>
    ${c._at?`<div class="m" style="font-size:11px;margin:6px 0 0">Signalled ${fmtSigTime(c._at)}</div>`:''}
    ${setupName||c.below_bar?`<div class="ptags">${setupName?`<span class="ptag">${setupName}</span>`:''}${c.below_bar?`<span class="ptag dim">below the bar</span>`:''}${c.confirm&&c.confirm.confirmed===false?'<span class="ptag dim">not yet confirmed</span>':''}</div>`:''}
    <details class="pall"><summary><span>How XANTHUM decided</span><svg class="parr" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></summary>
      <div class="pstages">
      ${_stage(1,'','Chart',[trendL,momL].filter(Boolean).map(esc).join(' · ')||esc((c.reason||'').slice(0,70)),s1,`ontoggle="if(this.open&&!this.dataset.c){this.dataset.c=1;renderLeveledChart('chart-scan-${esc(c.ticker)}','${esc(c.ticker)}')}"`)}
      ${_stage(2,'','Setup & backtest',setupName?esc(setupName)+(tr.base_rate?' · tested edge':''):'no tested setup',s2)}
      ${_stage(3,'','AI debate',ta.rating?esc(plainRating(ta.rating)):'not debated',s3)}
      ${_stage(4,'','Insiders & smart money',isEtf&&!c.catalyst_list?.length?'ETF — n/a':insLine,s4x)}
      ${_stage(5,'','Story & risks',esc(chainV||'')||(c.peer_bear_line&&!isEtf?'bear case ready':'—'),s5)}
      ${_stage(6,'','Market',esc((_B&&_B.stance&&_B.stance.label)||(c.regime_note||'').replace(/^🧠\s*/,'').split(':')[0]),s6)}
      ${_stage(7,'','Verdict & score',`${lin.length} steps · ${aud}`,s7)}
      </div>
    </details>
  </div>`;
}

// Second-opinion flow for a quant-validated card, added 2026-09-09: runs the
// same live AI debate the Morning Scan uses on its top 3, then swaps this
// one card in place with the combined verdict (see run.py's
// merge_quant_with_debate / server.py's job_quant_debate). Costs one real
// debate, same as clicking Research — only runs when clicked, never
// automatically, and never touches any other card on the page.
async function runQuantDebate(ticker,strategyId){
  const btn=document.getElementById(`qdBtn-${ticker}-${strategyId||'na'}`);
  if(btn){btn.disabled=true;btn.textContent='🤖 Running debate — a few minutes…';}
  let job;
  try{
    job=await (await fetch(`/api/quant-debate/${encodeURIComponent(ticker)}?strategy_id=${encodeURIComponent(strategyId)}`,{method:'POST'})).json();
  }catch(e){
    if(btn){btn.disabled=false;btn.textContent='🤖 Run AI debate on this too — get a final verdict';}
    alert(`Couldn't start the debate: ${e.message}`);
    return;
  }
  if(job.error){
    if(btn){btn.disabled=false;btn.textContent='🤖 Run AI debate on this too — get a final verdict';}
    alert(job.error);
    return;
  }
  poll(job.id,()=>{},res=>{
    if(res.error){
      if(btn){btn.disabled=false;btn.textContent='🤖 Run AI debate on this too — get a final verdict';}
      alert(res.error);
      return;
    }
    if(res.cancelled)return;
    const wrap=document.getElementById(`cardwrap-${ticker}-${strategyId||'na'}`);
    if(wrap)wrap.outerHTML=signalCard(res);
  });
}

// Signal lineage trace, added 2026-09-08 (inspired by qanat's lineage view —
// github.com/fidetolabs/qanat): shows every stage this card passed through —
// chart read → debate → confluence → conviction floor → confirmation —
// instead of just the final verdict, so "why did/didn't this qualify" is
// visible on the card itself, not something you have to ask about.
function lineageHTML(lineage){
  if(!lineage||!lineage.length) return '';
  const stageLabel={chart_read:'1. Chart read',debate:'2. AI debate',confluence:'3. Confluence check',
    conviction_floor:'4. Conviction floor',confirmation:'5. Multi-scan confirmation',result:'Result',
    quant_rank:'1. Quant backtest rank',debate_on_quant:'2. Second-opinion AI debate'};
  const rows=lineage.map(s=>`<div style="padding:6px 0;border-top:1px solid #ffffff12">
      <div style="display:flex;justify-content:space-between;gap:8px">
        <b style="font-size:10.5px">${esc(stageLabel[s.stage]||s.stage)}</b>
        ${s.conviction!=null?`<span class="m" style="font-size:10px">conviction ${s.conviction}/10</span>`:''}
      </div>
      <div class="sub" style="margin-top:2px">${esc(s.detail||'')}</div>
    </div>`).join('');
  return `<details style="margin-top:11px"><summary class="m" style="cursor:pointer;font-size:10.5px">
      Signal lineage — how this card got here ▾</summary><div style="margin-top:4px">${rows}</div></details>`;
}

// ---------- paper trade ----------
let PT_DATA=null;  // cached full response — range filter re-renders from this, no re-fetch

// THE BUG: this only ever ran once, when you clicked into the Paper Trade
// tab — there was no polling, so "price now" / unrealized P&L sat frozen
// at whatever it was the moment you switched tabs, even though the server
// (paper_payload()) genuinely fetches live prices on every call. Silent
// refreshes (silent=true) skip the full-screen spinner and re-render in
// place so a background poll doesn't wipe your scroll position or make the
// whole list flash every few seconds.
async function loadPaperTrades(silent){
  if(!silent)$('#ptList').innerHTML='<div class="empty"><span class="spin"></span> fetching live prices…</div>';
  let data;
  try{ data=await (await fetch('/api/paper')).json(); }
  catch(e){ if(!silent)$('#ptList').innerHTML=`<div class="empty a">Couldn't reach the server: ${esc(e.message)}</div>`; return; }
  PT_DATA=data;
  applyPaperFilter();
}
let ptTabActive=false;
// THE BUG the user actually hit: loadBreakdown() only ever ran once, on the
// click INTO the Paper Trade tab (see the nav handler above) — so as trades
// closed in the background (auto-close on stop/target hit, or the daily
// conviction refresh), the "Win rate by group" panel kept showing whatever
// snapshot it had at tab-open time, potentially many trades stale. Folding
// it into the same 8s poll as the live-price refresh fixes that — the
// breakdown query itself is pure arithmetic over already-closed trades (see
// paper_trades.py), so refreshing it this often costs nothing.
setInterval(()=>{ if(ptTabActive){loadPaperTrades(true); if(!window.matchMedia('(max-width:700px)').matches) loadBreakdown();} }, window.matchMedia('(max-width:700px)').matches?20000:8000); // 2026-10-31: phone 20s and no breakdown (hidden there) — was 2 × ~400 KB every 8s

// ---------- win-rate-by-category breakdown ----------
// Pure arithmetic over closed trades, no LLM call — the honest, fast way to
// see which kind of setup (direction / where it came from / conviction
// level) is actually losing money, instead of guessing.
// 2026-10-11: click any row (e.g. "6-7 (medium)") to open the trades behind it right underneath; click again to close.
window.__bdItems={};
function breakdownTable(title, rows, note){
  if(!rows||!rows.length)return '';
  const C=DC()||'$';
  const body=rows.map((r,i)=>{
    const id='bd_'+title.replace(/\W+/g,'')+'_'+i;
    window.__bdItems[id]=r.items||[];
    const wr=r.win_rate==null?'—':r.win_rate+'%';
    const wrCls=r.win_rate==null?'':r.win_rate>=60?'g':r.win_rate>=45?'a':'r';
    const pnlCls=r.total_pnl>=0?'g':'r';
    return `<tr class="bdRow" data-bd="${id}" style="cursor:pointer" title="Click to see these ${r.trades} trades">
      <td style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(r.key)}"><span class="bdArrow" style="display:inline-block;width:12px;opacity:.6">▸</span>${esc(r.key)}</td><td class="mono">${r.trades}</td>
      <td class="mono" style="white-space:nowrap">${r.wins}W / ${r.losses}L</td>
      <td class="mono ${wrCls}">${wr}</td>
      <td class="mono ${pnlCls}" style="white-space:nowrap">${r.total_pnl>=0?'+':''}${C}${fmc(r.total_pnl)}</td></tr>
      <tr class="bdDetail" id="${id}" style="display:none"><td colspan="5" style="padding:0"></td></tr>`;
  }).join('');
  return `<div class="bdCol" style="flex:1 1 460px;min-width:0;max-width:100%">
    <div class="m" style="font-weight:700;margin-bottom:6px">${esc(title)} <span class="sub" style="font-weight:400">· click a row</span></div>
    <table style="width:100%;font-size:12.5px;table-layout:fixed">
      <colgroup><col style="width:34%"><col style="width:12%"><col style="width:20%"><col style="width:14%"><col style="width:20%"></colgroup>
      <thead><tr><th style="text-align:left">Group</th><th>Trades</th><th>W/L</th><th>Win rate</th><th>P&amp;L</th></tr></thead>
      <tbody>${body}</tbody>
    </table>${note?`<div class="m" style="font-size:11px;margin-top:6px">${note}</div>`:''}
  </div>`;
}
document.addEventListener('click',e=>{
  const row=e.target.closest('.bdRow'); if(!row) return;
  const det=document.getElementById(row.dataset.bd); if(!det) return;
  const open=det.style.display!=='none';
  det.style.display=open?'none':'table-row';
  const ar=row.querySelector('.bdArrow'); if(ar) ar.textContent=open?'▸':'▾';
  if(open||det.dataset.done) return;
  const C=DC()||window.__CUR||'$', items=window.__bdItems[row.dataset.bd]||[];   // 2026-10-31: same currency as the totals (was always $)
  const d=v=>v?String(v).slice(0,10):'—', n=v=>v==null?'—':(+v).toLocaleString(undefined,{maximumFractionDigits:4});
  det.firstElementChild.innerHTML=items.length?`<div style="max-height:320px;max-width:100%;overflow:auto;background:rgba(255,255,255,.03);border-left:2px solid var(--mag);margin:2px 0 8px">
    <table style="min-width:520px;width:100%;font-size:11.5px"><thead><tr><th style="text-align:left">Ticker</th><th>In</th><th>Out</th><th>Entry</th><th>Exit</th><th>Why closed</th><th>P&amp;L</th></tr></thead><tbody>
    ${items.map(x=>`<tr title="${esc(x.source||'')}"><td><b>${esc(x.ticker||'')}</b>${x.direction==='SHORT'?' <span class="sub">short</span>':''}${x.conviction!=null?` <span class="sub">${x.conviction}/10</span>`:''}</td>
      <td class="mono">${d(x.entry_date)}</td><td class="mono">${d(x.exit_date)}</td>
      <td class="mono">${n(x.entry_price)}</td><td class="mono">${n(x.exit_price)}</td>
      <td class="m">${esc(x.close_reason||'—')}</td>
      <td class="mono ${x.pnl>=0?'g':'r'}" style="white-space:nowrap">${x.pnl>=0?'+':''}${C}${fmc(+x.pnl)}</td></tr>`).join('')}
    </tbody></table></div>`:'<div class="m" style="padding:6px">No trade detail available.</div>';
  det.dataset.done='1';
});
async function loadBreakdown(){
  const box=$('#ptBreakdown');
  try{
    // Mirrors the exact same filter state as applyPaperFilter() below (Show
    // range + Conviction dropdowns), so the breakdown tables above the list
    // always match what the list itself is currently showing, instead of
    // always analyzing every closed trade regardless of the filter.
    const range=$('#ptRange')?$('#ptRange').value:'all';
    const conviction=$('#ptConviction')?$('#ptConviction').value:'all';
    const market=$('#ptMarket')?$('#ptMarket').value:'all';
    const horizon=$('#ptHorizon')?$('#ptHorizon').value:'SHORT';
    const params=new URLSearchParams({range, conviction, market, horizon});
    if(range==='custom'){
      const from=$('#ptFrom')?$('#ptFrom').value:'', to=$('#ptTo')?$('#ptTo').value:'';
      if(from)params.set('from',from);
      if(to)params.set('to',to);
    }
    const d=await (await fetch('/api/paper/breakdown?'+params.toString())).json();
    if(!d.closed_trades_analyzed){
      box.innerHTML='<div class="empty">No closed trades yet.</div>';
      return;
    }
    box.innerHTML=`<div class="panel edge mag">
      <div class="m" style="margin-bottom:10px">Win rate by group <span class="sub">· ${d.closed_trades_analyzed} closed trade${d.closed_trades_analyzed===1?'':'s'} analyzed — this is where to look for what's actually losing money, not a guess</span></div>
      <div style="display:flex;gap:22px;flex-wrap:wrap">
        ${breakdownTable('By category', d.by_category||[])}
        ${breakdownTable('By direction', d.by_direction)}
        ${breakdownTable('By origin', d.by_origin)}
        ${breakdownTable('By conviction', d.by_conviction, 'If 8-10 conviction is not winning more than 6-7, the conviction score itself needs recalibrating.')}
      </div>
    </div>`;
  }catch(e){
    box.innerHTML='';  // fails soft — this is a bonus panel, never blocks the main paper trade list
  }
}

// Shared date-range calendar popover, used by both Paper Trade and History.
// Writes ISO dates into the existing hidden #<prefix>From/#<prefix>To inputs
// (so the filtering logic below is untouched) and calls onApply() once the
// user hits Apply.
function mountCalRange(prefix, onApply){
  const btn=$('#'+prefix+'CalBtn'), pop=$('#'+prefix+'CalPop'), label=$('#'+prefix+'CalLabel');
  const fromInp=$('#'+prefix+'From'), toInp=$('#'+prefix+'To');
  if(!btn||!pop)return;
  // The click-day handler re-renders pop.innerHTML synchronously, which
  // detaches the clicked element from the DOM before the document-level
  // "click outside closes it" listener below runs — so pop.contains(e.target)
  // came back false for a target that had just been removed, and the popover
  // closed itself after every single date click. Stopping propagation here
  // (once, on the stable pop container, so it survives every re-render)
  // keeps any click that starts inside the popover from ever reaching that
  // document listener at all.
  pop.addEventListener('click', e=>e.stopPropagation());
  let viewDate=new Date(); viewDate.setDate(1);
  let start=null, end=null;
  const fmtISO=d=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
  const fmtNice=d=>d.toLocaleDateString('en-US',{month:'short',day:'numeric'});

  function monthHTML(base){
    const y=base.getFullYear(), m=base.getMonth();
    const first=new Date(y,m,1), startDow=first.getDay();
    const daysInMonth=new Date(y,m+1,0).getDate();
    const monthName=base.toLocaleDateString('en-US',{month:'long',year:'numeric'});
    let cells='';
    for(let i=0;i<startDow;i++) cells+='<div class="calday out"></div>';
    for(let d=1;d<=daysInMonth;d++){
      const cur=new Date(y,m,d), iso=fmtISO(cur);
      let cls='calday';
      if((start&&iso===fmtISO(start))||(end&&iso===fmtISO(end))) cls+=' sel';
      if(start&&end&&cur>start&&cur<end) cls+=' inrange';
      cells+=`<div class="${cls}" data-iso="${iso}">${d}</div>`;
    }
    return `<div class="calmonth"><div class="calhead"><span class="calnav" data-nav="-1">‹</span>
      <b>${monthName}</b><span class="calnav" data-nav="1">›</span></div>
      <div class="calgrid">${['S','M','T','W','T','F','S'].map(x=>`<div class="caldow">${x}</div>`).join('')}${cells}</div></div>`;
  }

  function render(){
    const next=new Date(viewDate.getFullYear(),viewDate.getMonth()+1,1);
    pop.innerHTML=monthHTML(viewDate)+monthHTML(next)+
      `<div class="calfoot">
        <div class="calpresets">
          <span class="calpreset" data-preset="7">Last 7d</span>
          <span class="calpreset" data-preset="30">Last 30d</span>
          <span class="calpreset" data-preset="90">Last 90d</span>
        </div>
        <div style="display:flex;gap:8px">
          <button class="btn sm" type="button" id="${prefix}CalCancel">Cancel</button>
          <button class="btn sm on" type="button" id="${prefix}CalApply">Apply</button>
        </div>
      </div>`;
    pop.querySelectorAll('.calnav').forEach(el=>el.onclick=()=>{
      viewDate.setMonth(viewDate.getMonth()+parseInt(el.dataset.nav,10)); render();
    });
    pop.querySelectorAll('.calday[data-iso]').forEach(el=>el.onclick=()=>{
      const d=new Date(el.dataset.iso+'T00:00:00');
      if(!start||(start&&end)){ start=d; end=null; }
      else if(d<start){ end=start; start=d; }
      else { end=d; }
      render();
    });
    pop.querySelectorAll('.calpreset').forEach(el=>el.onclick=()=>{
      const n=parseInt(el.dataset.preset,10);
      end=new Date(); start=new Date(); start.setDate(start.getDate()-n);
      render();
    });
    $('#'+prefix+'CalCancel').onclick=()=>pop.classList.add('hidden');
    $('#'+prefix+'CalApply').onclick=()=>{
      fromInp.value=start?fmtISO(start):'';
      toInp.value=end?fmtISO(end):(start?fmtISO(start):'');
      label.textContent=start?(fmtNice(start)+(end?' – '+fmtNice(end):'')):'Pick dates';
      pop.classList.add('hidden');
      onApply();
    };
  }

  btn.onclick=e=>{
    e.stopPropagation();
    const willOpen=pop.classList.contains('hidden');
    pop.classList.toggle('hidden');
    if(willOpen)render();
  };
  document.addEventListener('click',e=>{
    if(!pop.classList.contains('hidden') && !pop.contains(e.target) && e.target!==btn) pop.classList.add('hidden');
  });
}

function ptCat(r){   // same rules as paper_trades.category_of
  const sid=(r.strategy_id||'').toLowerCase(), src=(r.source||'').toLowerCase();
  if(src.includes('bursa watch'))return 'pre';
  if(sid==='bursa52w_lt')return 'b52lt';
  if(sid==='bursa52w')return 'b52';
  if(sid==='bursains')return 'bins';
  if(sid.startsWith('wide:'))return 'wide';
  if(sid.startsWith('grok:'))return 'grok';
  if(sid.startsWith('daytrade:'))return 'daytrade';
  if(/^catalyst:(insider|activist|footprint)/.test(sid)||src.startsWith('insider signal'))return 'insider';
  if(sid.startsWith('catalyst:')||/^(catalyst play|sector play|policy)/.test(src))return 'news';
  if(sid.startsWith('search:'))return 'search';
  if(sid.startsWith('edge:'))return 'edge';
  if(sid.startsWith('zone:'))return 'zone';
  if(sid==='scan:data')return 'data';
  if(sid.startsWith('wire:'))return 'wire';
  if(sid.startsWith('miss:'))return 'miss';
  if(sid.startsWith('follow:'))return 'follow';
  if(/voice|serenity/.test(src))return 'voices';
  if(['manual','manual entry'].includes(src.trim()))return 'manual';
  return 'swing';
}
const PT_CAT_LABEL={bins:['Director buy','#0d9488'],pre:['Pre-earnings','#b45309'],b52:['52-week high','#2563eb'],b52lt:['Long-term','#0f766e'],swing:['Swing scan','#16a34a'],insider:['Insider','#7c3aed'],
  news:['News','#db2777'],voices:['Voices','#0891b2'],search:['Strategy Search','#4f46e5'],grok:['Grok','#111827'],manual:['Manual','#6b7280'],edge:['US edge','#0f766e'],wide:['Whole market','#0369a1'],zone:["🧪 Buy zone TRIAL","#b45309"],data:['Swing data lane','#64748b'],wire:['Press wire','#be123c'],miss:['Missed mover','#9333ea'],follow:['Insider top 3','#059669'],daytrade:['Day trade','#dc2626']};
function ptCatBadge(r){const c=PT_CAT_LABEL[ptCat(r)]||['Other','#6b7280'];
  return `<span style="margin-left:8px;font-size:11px;padding:1px 7px;border-radius:9px;border:1px solid ${c[1]};color:${c[1]}">${c[0]}</span>`+(r.backfilled?'<span title="Simulated from real 5-minute prices after the alert — not a live fill" style="margin-left:6px;font-size:10.5px;padding:1px 6px;border-radius:9px;border:1px dashed #8b9096;color:#8b9096">BACKFILLED</span>':'');}
function applyPaperFilter(){
  if(!PT_DATA)return;
  const data=PT_DATA;
  {let pb=$('#ptPending'); if(!pb){pb=document.createElement('div');pb.id='ptPending';$('#ptList').before(pb);}
   const pq=data.pending||[];
   pb.innerHTML=pq.length?`<div class="panel" style="margin-bottom:10px"><div class="lbl">⏳ Waiting for market open (${pq.length})</div>`+
     pq.map(p=>`<div style="padding:4px 0"><b>${esc(p.ticker)}</b> ${esc(p.direction||'')} · ${p.qty||''} sh @ ~${window.__CUR}${p.entry_price} · stop ${window.__CUR}${p.stop} · <span class="m">${esc((p.source||'').slice(0,60))}</span></div>`).join('')+'</div>':'';}
  {let hb=$('#ptArch'); if(!hb){hb=document.createElement('div');hb.id='ptArch';hb.style.cssText='text-align:right;margin:-4px 0 6px';$('#ptPending').before(hb);}
   const dl=data.deleted||[];
   if(!dl.length){hb.innerHTML='';}
   else{
    const open=hb.dataset.open==='1';
    const ret=t=>{try{if(t.status!=='closed'||!t.exit_price)return null;let r=t.exit_price/t.entry_price-1;if(t.direction==='SHORT')r=-r;return r*100;}catch(e){return null}};
    hb.innerHTML=`<span id="ptArchBtn" style="cursor:pointer;opacity:.45;font-size:15px;user-select:none">📦</span>`+
     (open?`<div class="panel" style="text-align:left;margin-top:6px;max-height:320px;overflow:auto">`+
       dl.slice().reverse().map(t=>{const r=ret(t);return `<div style="padding:3px 0;border-bottom:1px solid rgba(128,128,128,.15)"><b>${esc(t.ticker)}</b> ${esc(t.direction||'')} · ${esc((t.entry_date||'').slice(0,10))} · ${window.__CUR}${t.entry_price}${t.exit_price?' → '+window.__CUR+t.exit_price:''} `+
         (r==null?'<span class="m">open</span>':`<span style="color:${r>=0?'#16a34a':'#dc2626'}">${r>=0?'+':''}${r.toFixed(1)}%</span>`)+
         ` <span class="m">${esc((t.source||'').slice(0,40))}</span></div>`}).join('')+'</div>':'');
    $('#ptArchBtn').onclick=()=>{hb.dataset.open=open?'0':'1';applyPaperFilter();};
   }}
  const range=$('#ptRange').value;
  $('#ptCustomRange').classList.toggle('hidden', range!=='custom');
  const allRows=data.trades||[];
  let rows=allRows;
  const dateOnly=s=>(s||'').slice(0,10);
  if(range==='month'){
    const now=new Date();
    const cutoff=`${now.getFullYear()}-${String(now.getMonth()+1).padStart(2,'0')}-01`;
    rows=allRows.filter(r=>dateOnly(r.entry_date)>=cutoff);
  } else if(range==='30'||range==='90'){
    const cutoff=new Date(); cutoff.setDate(cutoff.getDate()-parseInt(range,10));
    const cutoffStr=cutoff.toISOString().slice(0,10);
    rows=allRows.filter(r=>dateOnly(r.entry_date)>=cutoffStr);
  } else if(range==='custom'){
    const from=$('#ptFrom').value, to=$('#ptTo').value;
    rows=allRows.filter(r=>{
      const d=dateOnly(r.entry_date);
      return (!from||d>=from)&&(!to||d<=to);
    });
  }
  // Conviction filter — parses the ORIGINAL entry-time conviction out of
  // `source` (same "conviction N/10" text every trade is stamped with,
  // whether auto-added by the scan or manually paper-traded from a signal
  // card), not the daily-refreshed current_conviction — this answers "how
  // did trades opened AT conviction 7 actually do", not "how are they
  // rated today", since the latter would shift under you as trades age.
  const mkFilter=$('#ptMarket')?$('#ptMarket').value:'all';
  const mkOf=r=>r.market||((r.ticker||'').toUpperCase().endsWith('.KL')?'MY':'US');
  if(mkFilter!=='all') rows=rows.filter(r=>mkOf(r)===mkFilter);
  const hzFilter=$('#ptHorizon')?$('#ptHorizon').value:'SHORT';
  rows=rows.filter(r=>(r.horizon||'SHORT')===hzFilter);
  const laneFilter=$('#ptLane')?$('#ptLane').value:'all';
  if(laneFilter!=='all'){
    const laneOf=ptCat;
    rows=rows.filter(r=>laneOf(r)===laneFilter);
  }
  const convFilter=$('#ptConviction')?$('#ptConviction').value:'all';
  if(convFilter!=='all'){
    rows=rows.filter(r=>{
      const m=(r.source||'').match(/conviction (\d+)\/10/i);
      if(!m)return false;
      const n=parseInt(m[1],10);
      if(convFilter==='9-10')return n>=9;
      if(convFilter==='1-5')return n<=5;
      return n===parseInt(convFilter,10);
    });
  }
  $('#ptCount').textContent=rows.length?`${rows.length} of ${allRows.length} trade${allRows.length===1?'':'s'} shown`:'';
  renderPaperTrades(data, rows);
  loadBreakdown();  // keep the win-rate-by-group tables above in sync with this same filter
}
$('#ptRange').onchange=applyPaperFilter;
$('#ptConviction').onchange=applyPaperFilter;
$('#ptMarket').onchange=applyPaperFilter;
$('#ptHorizon').onchange=applyPaperFilter;
$('#ptLane').onchange=applyPaperFilter;
mountCalRange('pt', applyPaperFilter);

function summarizeTrades(rows){
  // Mirrors paper_trades.py's mark_to_market() summary math, but over
  // whatever subset the date filter left us with — so switching the range
  // actually changes the P&L numbers shown, not just which cards are listed.
  let realized=0, realizedCost=0, unrealized=0, unrealizedCost=0, wins=0, losses=0;
  let open=0, closed=0;
  rows.forEach(r=>{
    if(r.status==='open')open++; else closed++;
    if(r.pnl_dollar==null)return;
    if(r.status==='closed'){
      realized+=r.pnl_dollar; realizedCost+=r.notional||0;
      if(r.pnl_dollar>0)wins++; else if(r.pnl_dollar<0)losses++;
    } else {
      unrealized+=r.pnl_dollar; unrealizedCost+=r.notional||0;
    }
  });
  const closedN=wins+losses;
  return {
    open_trades: open, closed_trades: closed, total_trades: rows.length,
    realized_pnl_dollar: Math.round(realized*100)/100,
    realized_pnl_pct: realizedCost?Math.round(realized/realizedCost*10000)/100:0,
    unrealized_pnl_dollar: Math.round(unrealized*100)/100,
    unrealized_pnl_pct: unrealizedCost?Math.round(unrealized/unrealizedCost*10000)/100:0,
    wins, losses,
    win_rate: closedN?Math.round(wins/closedN*1000)/10:null,
    loss_rate: closedN?Math.round(losses/closedN*1000)/10:null,
  };
}

function annualised(rows){   // 2026-10-31: realized P&L on peak money invested, as a yearly rate
  const ev=[]; let d0=null, d1=null, pnl=0;
  for(const r of rows||[]){
    const e=+r.entry_price, q=+r.qty, ed=String(r.entry_date||'').slice(0,10);
    if(!(e>0&&q>0)||!ed) continue;
    const c=e*q; ev.push([ed,c]); if(!d0||ed<d0) d0=ed;
    if(r.status==='closed'&&r.exit_price!=null){ const xd=String(r.exit_date||'').slice(0,10)||ed;
      ev.push([xd,-c]); pnl+=(+r.exit_price-e)*q*(r.direction==='SHORT'?-1:1); if(!d1||xd>d1) d1=xd; }
  }
  if(!ev.length) return null;
  ev.sort((a,b)=>a[0]<b[0]?-1:a[0]>b[0]?1:(a[1]>b[1]?-1:1));
  let cur=0, peak=0; for(const [,x] of ev){cur+=x; if(cur>peak) peak=cur;}
  const today=new Date().toISOString().slice(0,10); const end=(d1&&d1>today)?d1:today;
  const days=(new Date(end)-new Date(d0))/864e5;
  if(!(peak>0)||days<30) return {ret:pnl/(peak||1)*100,yr:null,days,peak,d0,end};
  const ret=pnl/peak; return {ret:ret*100, yr:(Math.pow(1+ret,365/days)-1)*100, days, peak, d0, end};
}
function renderPaperTrades(data, rows){
  const s=summarizeTrades(rows);
  const rCol=s.realized_pnl_dollar>0?'g':s.realized_pnl_dollar<0?'r':'m';
  const uCol=s.unrealized_pnl_dollar>0?'g':s.unrealized_pnl_dollar<0?'r':'m';
  const convLbl=($('#ptConviction')&&$('#ptConviction').value!=='all')?` · conviction ${$('#ptConviction').value}`:'';
  $('#ptSummary').innerHTML=`<div class="hero">
    <div class="panel edge cyn"><div class="lbl">Open / Closed <span class="m" style="font-size:11px">(selected range${convLbl})</span></div>
      <div class="big">${s.open_trades||0} <span class="m" style="font-size:14px">open</span></div>
      <div class="sub">${s.closed_trades||0} closed · ${s.total_trades||0} total</div></div>
    <div class="panel edge ${s.realized_pnl_dollar>=0?'grn':'mag'}"><div class="lbl">Realized P&amp;L <span class="m" style="font-size:11px">(closed, selected range${convLbl})</span></div>
      <div class="big ${rCol}">${SM(s.realized_pnl_dollar||0)}</div>
      <div class="sub">${s.realized_pnl_pct>=0?'+':''}${s.realized_pnl_pct||0}% · locked in, won't move again</div></div>
    <div class="panel edge ${s.unrealized_pnl_dollar>=0?'grn':'mag'}"><div class="lbl">Unrealized P&amp;L <span class="m" style="font-size:11px">(open, selected range${convLbl})</span></div>
      <div class="big ${uCol}">${SM(s.unrealized_pnl_dollar||0)}</div>
      <div class="sub">${s.unrealized_pnl_pct>=0?'+':''}${s.unrealized_pnl_pct||0}% · marked to live price, can still change</div></div>
    <div class="panel edge amb"><div class="lbl">Win / Loss <span class="m" style="font-size:11px">(selected range${convLbl})</span></div>
      ${ringWinLoss(s.win_rate,s.wins||0,s.losses||0)}
      <div class="sub">closed trades only</div></div>
  </div>`;
  const _mk=m=>rows.filter(r=>(r.market||((r.ticker||'').toUpperCase().endsWith('.KL')?'MY':(r.ticker||'').toUpperCase().endsWith('.HK')?'HK':'US'))===m);
  const _line=(m,flag,cur)=>{const x=summarizeTrades(_mk(m));return `<span style="margin-right:18px"><b>${flag} ${({US:'US market',MY:'Malaysia',HK:'Hong Kong'})[m]||m}</b>: ${x.total_trades} trades · realized <b class="${x.realized_pnl_dollar>=0?'g':'r'}">${(x.realized_pnl_dollar<0?'\u2212':'+')+cur+fmc(Math.abs(x.realized_pnl_dollar||0))}</b> · unrealized <b class="${x.unrealized_pnl_dollar>=0?'g':'r'}">${(x.unrealized_pnl_dollar<0?'\u2212':'+')+cur+fmc(Math.abs(x.unrealized_pnl_dollar||0))}</b> · win rate ${x.win_rate==null?'—':x.win_rate+'%'}</span>`;};
  $('#ptSummary').innerHTML+=`<div class="m" style="margin:8px 2px;font-size:12.5px">${_line(window.__MKT||'US',({US:'🇺🇸',MY:'🇲🇾',HK:'🇭🇰'})[window.__MKT||'US'],DC())}</div>`;
  { const a=annualised(rows); if(a){ const mo=d=>new Date(d).toLocaleDateString('en-GB',{month:'short',year:'2-digit'});
      $('#ptSummary').innerHTML+=`<div class="m" style="margin:2px 2px 8px;font-size:12.5px"><b>Annualised return</b>: ${a.yr==null?'—':`<b class="${a.yr>=0?'g':'r'}">${a.yr>=0?'+':''}${a.yr.toFixed(1)}% a year</b>`} · realized ${a.ret>=0?'+':''}${a.ret.toFixed(1)}% on peak money invested ${DC()}${fmc(Math.round(a.peak))} · ${mo(a.d0)} – ${mo(a.end)}${a.yr==null?' (needs 30+ days)':''}</div>`; } }
  if(!rows.length){
    $('#ptList').innerHTML='<div class="empty">No paper trades yet.</div>';
    return;
  }
  const ptRow=r=>{
    const openTag=r.status==='open'?'<span class="badge hold">OPEN</span>':'<span class="badge m">CLOSED</span>';
    const pnlCls=r.pnl_dollar>0?'g':r.pnl_dollar<0?'r':'m';
    const daysLbl=r.days_held!=null?(r.days_held<1?`${Math.round(r.days_held*24)}h`:`${r.days_held}d`):'—';
    const closeTag=r.close_reason==='target'?' <span class="badge grn" style="font-size:10.5px">HIT TARGET</span>'
      :r.close_reason==='stop'?' <span class="badge mag" style="font-size:10.5px">HIT STOP</span>':'';
    const levels=(r.status==='open'&&(r.target_1||r.stop))?`<div class="m" style="margin-top:4px;font-size:11px">
      ${r.target_1?`Target <b class="g">${window.__CUR}${fmt(r.target_1)}</b>`:''}${r.target_1&&r.stop?' · ':''}${r.stop?`Stop <b class="r">${window.__CUR}${fmt(r.stop)}</b>`:''}
      <span style="margin-left:6px">— auto-closes when hit</span></div>`:'';
    // Daily-refreshed conviction, added 2026-09-09: current_conviction is
    // updated once a day by paper_watcher.py's daily refresh (see
    // paper_trades.refresh_conviction) — a real re-check of the position,
    // not the frozen number from the day the trade was opened. Falls back
    // to parsing the original entry-time conviction out of `source` if the
    // refresh hasn't run yet (e.g. trade opened less than a day ago).
    const entryConvMatch=(r.source||'').match(/conviction (\d+)\/10/i);
    const entryConv=entryConvMatch?entryConvMatch[1]:null;
    const convHTML=r.status==='open'?(
      r.current_conviction!=null
        ?`<div class="m" style="margin-top:4px;font-size:11px">${entryConv?`Opened at <b>${entryConv}/10</b> (locked — this is what the win-rate stats use) · `:''}today's re-read ${r.current_conviction}/10 (${esc(r.current_rating||'')}, ${esc(r.conviction_updated_at||'')}) — a hold/exit hint only</div>`
        :entryConv?`<div class="m" style="margin-top:4px;font-size:11px">Conviction <b>${entryConv}/10</b> at entry — daily refresh not run yet</div>`:''
    ):'';
    const trx=r.transition, trd=r.transition_declined;
    const trHTML=trx?`<details class="m" style="margin-top:6px;font-size:11.5px;border-left:3px solid #8b5cf6;padding-left:8px"><summary style="cursor:pointer"><b style="color:#8b5cf6">🔁 Moved to long-term</b> on ${esc(trx.at)} at ${window.__CUR}${fmt(trx.price_at_switch)} (${trx.loss_at_switch}%) instead of selling at the stop · evidence ${trx.score>0?'+':''}${trx.score} · review by ${esc(trx.review_by)}</summary>
        <div style="margin-top:4px">✅ ${(trx.for||[]).map(esc).join('<br>✅ ')}</div>
        ${(trx.against||[]).length?`<div style="margin-top:4px">⚠️ ${trx.against.map(esc).join('<br>⚠️ ')}</div>`:''}
        <div style="margin-top:4px;opacity:.75">${esc(trx.base_rate||'')}</div></details>`
      :(trd&&r.status==='closed')?`<details class="m" style="margin-top:6px;font-size:11.5px"><summary style="cursor:pointer">Weighed for long-term at the stop — sold (evidence ${trd.score>0?'+':''}${trd.score})</summary>
        ${(trd.against||[]).length?`<div>⚠️ ${trd.against.map(esc).join('<br>⚠️ ')}</div>`:''}${(trd.for||[]).length?`<div>✅ ${trd.for.map(esc).join('<br>✅ ')}</div>`:''}</details>`:'';
    return `<div class="panel edge ${r.pnl_dollar>0?'grn':r.pnl_dollar<0?'mag':'cyn'}" style="margin-bottom:9px">
      <div class="phead"><span class="ptk" style="cursor:pointer;text-decoration:underline;text-decoration-style:dotted" title="Trace back to this ticker's signal history" onclick="traceTicker('${esc(r.ticker)}')">${esc(r.ticker)}</span>
        ${r.name&&r.name!==r.ticker?`<span class="m" style="margin-left:7px;font-size:11.5px">${esc(r.name)}</span>`:''}
        ${ptCatBadge(r)}${r.transition?'<span class="pill" style="background:#8b5cf622;color:#8b5cf6;margin-left:6px;font-size:11px">🔁 Long-term transition</span>':''}${openTag}${closeTag}</div>
      <div class="kv" style="font-size:15px">
        <span>Logged <b>${esc(r.entry_date)}</b></span>
        <span>Log price <b>${window.__CUR}${fmt(r.entry_price)}</b></span>
        ${r.status==='open'
          ?`<span>Price now <b>${r.current_price!=null?'$'+fmt(r.current_price):'—'}</b></span>`
          :`<span>Exit price <b>${window.__CUR}${fmt(r.exit_price)}</b></span>`}
        <span>Return <b class="${pnlCls}">${r.pnl_pct!=null?(r.pnl_pct>=0?'+':'')+r.pnl_pct+'%':'—'}</b></span>
        <span>Held <b>${daysLbl}</b></span>
        <span>Units <b>${fmt(r.qty)}</b></span>
      </div>
      ${levels}
      ${convHTML}${trHTML}
      <div class="m" style="margin-top:4px">P&amp;L <b class="${pnlCls}">${r.pnl_dollar!=null?(r.pnl_dollar>=0?'+':'')+DC()+fmc(r.pnl_dollar):'—'}</b>
        ${r.status==='closed'?' · Closed '+esc(r.exit_date):''}
        ${r.source?' · '+esc(r.source):''}</div>
      ${r.status==='open'?`<div style="margin-top:8px;display:flex;gap:7px">
        <button class="btn sm" onclick="closePaperTrade('${esc(r.id)}')">Close at market</button>
        <button class="btn sm" onclick="deletePaperTrade('${esc(r.id)}')">Delete</button>
      </div>`:`<div style="margin-top:8px"><button class="btn sm" onclick="deletePaperTrade('${esc(r.id)}')">Delete</button></div>`}
    </div>`;
  };
  // Winning = P&L >= 0 (includes untouched/flat), losing = P&L < 0. Trades
  // with no price yet (pnl_dollar null) go in winning as "unscored" rather
  // than silently vanishing from both columns.
  const winning=rows.filter(r=>r.pnl_dollar==null||r.pnl_dollar>=0);
  const losing=rows.filter(r=>r.pnl_dollar<0);
  $('#ptList').innerHTML=`<div class="ptcols">
    <div><div class="lbl g" style="margin-bottom:8px">▲ Winning (${winning.length})</div>
      ${winning.length?winning.map(ptRow).join(''):'<div class="empty">None in this range.</div>'}</div>
    <div><div class="lbl r" style="margin-bottom:8px">▼ Losing (${losing.length})</div>
      ${losing.length?losing.map(ptRow).join(''):'<div class="empty">None in this range.</div>'}</div>
  </div>`;
}

async function addPaperTrade(ticker, entryPrice, note, suggestedQty, direction, stop, target1, target2, strategyId){
  const qty=(suggestedQty!=null && suggestedQty>0) ? suggestedQty : (parseFloat($('#ptQty').value)||10);
  const body={ticker, qty, source: note||$('#ptNote').value||''};
  if(entryPrice!=null) body.entry_price=entryPrice;
  // direction/stop/target are what let this trade auto-close later (see
  // check_auto_close() server-side) — without them it just sits open
  // forever no matter what the price does.
  if(direction) body.direction=direction;
  if(stop!=null) body.stop=stop;
  if(target1!=null) body.target_1=target1;
  if(target2!=null) body.target_2=target2;
  // Which strategy_rank.py strategy this came from, if any — lets Exit
  // Review's by-strategy breakdown say something real about THIS strategy's
  // stop/target instead of lumping every quant trade together.
  if(strategyId) body.strategy_id=strategyId;
  const r=await fetch('/api/paper/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const res=await r.json();
  if(res.error){ alert('Could not add paper trade: '+res.error); return; }
  $$('.navtab').forEach(x=>x.classList.remove('on'));
  $('.navtab[data-page="paper"]').classList.add('on');
  document.querySelectorAll('[id^="page-"]').forEach(el=>el.classList.toggle('hidden',el.id!=='page-paper'));
  loadPaperTrades();
}

$('#ptAddBtn').onclick=()=>{
  const tk=$('#ptTicker').value.trim().toUpperCase();
  if(!tk){alert('Enter a ticker first.');return;}
  const entryRaw=$('#ptEntry').value.trim();
  addPaperTrade(tk, entryRaw?parseFloat(entryRaw):null, $('#ptNote').value);
};

async function closePaperTrade(id){
  const r=await fetch('/api/paper/close/'+encodeURIComponent(id),{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
  const res=await r.json();
  if(res.error){alert('Could not close: '+res.error);return;}
  loadPaperTrades();
}
async function deletePaperTrade(id){
  if(!confirm('Delete this paper trade? This just removes it from your ledger — nothing real to undo.'))return;
  await fetch('/api/paper/delete/'+encodeURIComponent(id),{method:'POST'});
  loadPaperTrades();
}

// ---------- history ----------
let histLoaded=false;
let histAllDays=[];  // fetched once, filtered client-side so switching ranges is instant

function renderHistoryDays(days){
  $('#histCount').textContent=days.length?`${days.length} day${days.length===1?'':'s'} shown`:'';
  if(!days.length){
    $('#histDays').innerHTML='<div class="empty">Nothing logged in this range.</div>';
    $('#histDetail').innerHTML='';
    return;
  }
  $('#histDays').innerHTML=days.map(d=>{
    const chips=d.entries.slice(0,8).map(e=>{
      const [,cls]=ratingBadge(e.signal,e.conviction);
      const label=e.name&&e.name!==e.ticker?`${e.ticker} · ${e.name}`:e.ticker;
      // Added 2026-09-09: every card the scan surfaced now gets logged, even
      // ones that were never confirmed or fell below the bar — a small
      // suffix marks those so History doesn't look identical to a fully
      // actioned pick.
      const tag=e.below_bar?' ⊘':(e.confirmed===false?' ◐':'');
      return `<span class="badge ${cls}" style="margin:2px 4px 2px 0" title="${esc(e.status||'confirmed')}">${esc(label)}${tag}</span>`;
    }).join('');
    return `<div class="panel edge cyn histday" data-date="${esc(d.date)}" style="cursor:pointer;margin-bottom:9px">
      <div class="phead"><span class="ptk">${esc(d.date)}</span><span class="m">${d.count} signal${d.count===1?'':'s'}</span></div>
      <div style="margin-top:6px">${chips}</div>
    </div>`;
  }).join('');
  $$('.histday').forEach(el=>el.onclick=()=>loadHistoryDay(el.dataset.date));
  loadHistoryDay(days[0].date);
}

function applyHistoryFilter(){
  const range=$('#histRange').value;
  $('#histCustomRange').classList.toggle('hidden', range!=='custom');
  if(range==='all'){ renderHistoryDays(histAllDays); return; }
  if(range==='custom'){
    const from=$('#histFrom').value, to=$('#histTo').value;
    if(!from && !to){ renderHistoryDays(histAllDays); return; }
    renderHistoryDays(histAllDays.filter(d=>(!from||d.date>=from)&&(!to||d.date<=to)));
    return;
  }
  const days=parseInt(range,10);
  const cutoff=new Date(); cutoff.setDate(cutoff.getDate()-days);
  const cutoffStr=cutoff.toISOString().slice(0,10);
  renderHistoryDays(histAllDays.filter(d=>d.date>=cutoffStr));
}
$('#histRange').onchange=applyHistoryFilter;
mountCalRange('hist', applyHistoryFilter);


// ---------- fund (Grok = fund owner) ----------
function fundMoney(x){return x==null?'—':(x<0?'−$':'$')+Math.abs(Math.round(x)).toLocaleString();}
async function loadFund(){
  try{
    const d=await (await fetch('/api/grok-fund')).json();
    $('#fundBanner').innerHTML=d.connected?'':'<div class="panel" style="border:1px solid var(--amber,#d9a400);margin-bottom:14px">Grok is not connected yet — add <b>XAI_API_KEY</b> to .env and restart XANTHUM. Everything below is ready and will start filling once it is.</div>';
    const f=d.fund||{}, r=d.record||{};
    $('#fundStats').innerHTML=f.error?`<div class="empty a">${esc(f.error)}</div>`:
      `<div style="display:flex;gap:26px;flex-wrap:wrap"><div><div class="m">NAV</div><div class="big">${fundMoney(f.nav_usd)}</div><div class="m">${f.return_pct==null?'':f.return_pct+'% since start'}</div></div>
       <div><div class="m">Cash</div><div class="big">${fundMoney(f.cash_usd)}</div></div>
       <div><div class="m">Invested</div><div class="big">${fundMoney(f.invested_usd)}</div></div>
       <div><div class="m">Realized</div><div class="big ${f.realized_pnl_usd>=0?'g':'r'}">${fundMoney(f.realized_pnl_usd)}</div></div>
       <div><div class="m">Unrealized</div><div class="big ${f.unrealized_pnl_usd>=0?'g':'r'}">${fundMoney(f.unrealized_pnl_usd)}</div></div>
       <div><div class="m">Graded BUYs</div><div class="big">${r.graded||0}</div><div class="m">${r.graded?('avg 5d '+r.avg5.toFixed(1)+'% vs S&amp;P '+r.avg_spy5.toFixed(1)+'%'):'none graded yet'}</div></div></div>`;
    $('#fundPos').innerHTML=(f.positions&&f.positions.length)?'<table class="tbl"><tr><th>Ticker</th><th>Side</th><th>Entry</th><th>Now</th><th>$</th><th>P&amp;L</th><th>Stop</th><th>Since</th></tr>'+f.positions.map(p=>`<tr><td><b>${esc(p.ticker)}</b></td><td>${p.side}</td><td>${p.entry}</td><td>${p.now}</td><td>${fundMoney(p.usd)}</td><td class="${p.pnl_usd>=0?'g':'r'}">${fundMoney(p.pnl_usd)}</td><td>${p.stop||'—'}</td><td>${p.since}</td></tr>`).join('')+'</table>':'<div class="empty">No open positions.</div>';
    $('#fundCtl').innerHTML='<table class="tbl"><tr><th>Lever</th><th>Value</th><th>What it does</th></tr>'+Object.entries(d.controls||{}).map(([k,v])=>`<tr><td>${esc(k)}</td><td><b>${esc(v.value==null?'—':v.value)}</b>${v.overridden?' <span class="m">(set by Grok)</span>':''}</td><td class="m">${esc(v.meaning)}</td></tr>`).join('')+'</table>';
    $('#fundCtlLog').innerHTML=(d.control_log||[]).slice().reverse().map(c=>`${esc(c.at)} · ${esc(c.control)} ${esc(c.old)} → <b>${esc(c.new)}</b> — ${esc(c.reason)}`).join('<br>')||'No lever changes yet.';
    const dec=(d.decisions||[]).slice().reverse().concat((d.desk_walks||[]).slice().reverse());
    $('#fundDec').innerHTML=dec.length?dec.map(x=>`<div style="margin-bottom:10px"><b>${esc(x.ticker)}</b> · ${esc(x.decision||'')} ${x.confidence?('· conf '+x.confidence+'/10'):''} <span class="m">${esc(x.at||'')} · ${esc(x.kind||'')}</span><div>${esc(x.thesis||'')}</div>${x.ret5!=null?`<div class="m">5d result ${x.ret5}% vs S&amp;P ${x.spy5}%</div>`:''}</div>`).join(''):'<div class="empty">Nothing yet.</div>';
    $('#fundNote').textContent=d.notebook||'';
    $('#fundChat').innerHTML=(d.chat||[]).map(m=>`<div class="cmsg ${m.who==='owner'?'cuser':'cbot'}" style="max-width:100%;margin-bottom:6px"><div style="white-space:pre-wrap">${esc(m.text)}</div></div>`).join('');
    const c=$('#fundChat'); c.scrollTop=c.scrollHeight;
  }catch(e){$('#fundStats').innerHTML=`<div class="empty a">Couldn't load: ${esc(e.message)}</div>`;}
}
async function fundSend(){
  const i=$('#fundMsg'), m=i.value.trim(); if(!m)return; i.value='';
  const c=$('#fundChat'); c.insertAdjacentHTML('beforeend',`<div class="cmsg cuser" style="max-width:100%;margin-bottom:6px">${esc(m)}</div><div class="cmsg cbot" id="fundTyping" style="max-width:100%"><span class="spin"></span> Grok is working…</div>`); c.scrollTop=c.scrollHeight;
  try{await fetch('/api/grok-chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:m})});}catch(e){}
  loadFund();
}
$('#fundSend').onclick=fundSend; $('#fundMsg').addEventListener('keydown',e=>{if(e.key==='Enter')fundSend();});

// ---------- chatbots (local Telegram send log) ----------
let chatbotsLoaded=false;
function renderBotLog(messages){
  if(!messages||!messages.length)return '<div class="empty">Nothing sent yet.</div>';
  return messages.slice().reverse().map(m=>`
    <div class="cmsg cbot" style="max-width:100%;margin-bottom:8px${m.ok===false?';border:1px solid var(--red)':''}">
      <div style="white-space:pre-wrap">${esc(m.text)}</div>
      <div class="m" style="margin-top:6px;font-size:10.5px">${new Date(m.sent_at).toLocaleString()}${m.ok===false?' · send failed':''}</div>
    </div>`).join('');
}
async function loadChatbots(){
  chatbotsLoaded=true;
  try{
    const [lv,t5]=await Promise.all([
      fetch('/api/telegram-log?bot=levels').then(r=>r.json()),
      fetch('/api/telegram-log?bot=top5').then(r=>r.json()),
    ]);
    $('#cbLevelsStatus').textContent=lv.configured&&lv.configured.levels?'· configured':'· not configured in .env';
    $('#cbTop5Status').textContent=t5.configured&&t5.configured.top5?'· configured':'· not configured in .env';
    $('#cbLevels').innerHTML=renderBotLog(lv.messages);
    $('#cbTop5').innerHTML=renderBotLog(t5.messages);
  }catch(e){
    $('#cbLevels').innerHTML=$('#cbTop5').innerHTML=`<div class="empty a">Couldn't load: ${esc(e.message)}</div>`;
  }
}

async function loadHistory(){
  histLoaded=true;
  const data=await (await fetch('/api/history')).json();
  histAllDays=data.days||[];
  if(!histAllDays.length){
    $('#histDays').innerHTML='<div class="empty">No scans logged yet.</div>';
    return;
  }
  applyHistoryFilter();  // respects the default "Last 30 days" selection
}
// Shared per-entry card, used by both the normal day view and traceTicker()'s
// cross-day view below — extracted so the two don't drift apart.
function historyEntryCard(e){
  // 2026-10-19: History uses the same clean pipeline card as the Morning Scan (top = verdict + numbers, arrow → stages).
  const t=e.text||'';
  const num=re=>{const m=t.match(re);return m?m[1]:null};
  const cur=window.__CUR||'$';
  // 2026-11-15: levels parse both the scan-card format ("ENTRY ZONE: 61 / STOP: 55") and the one-line alert format ("entry ~$61.53 stop $55.38 T1 $73.83").
  const entry=num(/(?:ENTRY ZONE:|\bentry)\s*~?\s*[^\d\n]{0,3}([\d.,]+)/i), stop=num(/(?:STOP:|\bstop)\s*[^\d\n]{0,3}([\d.,]+)/i);
  const t1=num(/\bT1\s*[^\d\n]{0,3}([\d.,]+)/i);
  let rr=num(/R:R\s*=\s*([\d.]+)/i);
  if(!rr&&entry&&stop&&t1){const E=parseFloat(entry.replace(/,/g,'')),S=parseFloat(stop.replace(/,/g,'')),T=parseFloat(t1.replace(/,/g,''));
    if(E&&S&&T&&E!==S){const r=Math.abs(T-E)/Math.abs(E-S);if(isFinite(r))rr=r.toFixed(1);}}
  // verdict: the logged signal field, else the "SIGNAL:" line inside the text (alerts store BUY / WATCH there, not LONG / SHORT)
  const sig0=(e.signal||'').toUpperCase(); const tsig=((t.match(/^SIGNAL:\s*([A-Z ]+)/m)||[])[1]||'').trim().toUpperCase();
  const sig=/^(LONG|SHORT|WAIT|BUY|WATCH|AVOID|SELL|ALERT)$/.test(sig0)?sig0:(tsig||sig0);
  const [v,vc]=(sig==='LONG'||sig==='BUY')&&!e.below_bar?['BUY','g']:(sig==='SHORT'||sig==='AVOID'||sig==='SELL')&&!e.below_bar?['AVOID','r']:sig==='WATCH'?['WATCH','m']:sig==='WAIT'?['WAIT','m']:sig==='ALERT'?['ALERT','m']:['NO BUY','m'];
  // 2026-11-14: alerts/watch items were logged with conviction 0 → showed 'NO BUY 0/10'. Show them with no score.
  const noScore=!e.conviction; const vv=v;
  const name=(e.name||'').replace(/\s+Timeframe:.*$/,'').trim();
  // split the logged card text into sections
  const heads=[['why',/TOP 3 REASONS:?/i],['bear',/STRONGEST BEAR ARGUMENT|WHAT THE BEAR CASE SAYS|BULL CASE SAYS/i],['fund',/FUNDAMENTALS:/i],
               ['inval',/INVALIDATION:/i],['news',/NEWS & SENTIMENT/i]];
  const marks=heads.map(([k,re])=>{const m=t.search(re);return [k,m]}).filter(x=>x[1]>=0).sort((x,y)=>x[1]-y[1]);
  const sec={}; marks.forEach(([k,i],j)=>{sec[k]=t.slice(i,j+1<marks.length?marks[j+1][1]:t.length).replace(/^[^\n:]*:?\s*/,'').replace(/━+/g,'').trim()});
  const pre=x=>`<div style="white-space:pre-wrap">${esc(x)}</div>`;
  const first=x=>esc(String(x||'').split('\n').find(l=>l.trim())||'').replace(/^\d\.\s*/,'').slice(0,90);
  const cell=(lab,val,cls)=>val?`<div class="pcell"><div class="plab">${lab}</div><div class="pval ${cls||''}">${val}</div></div>`:'';
  // 2026-11-15: 'Top reasons' = one short line per reason (was a raw dump of the whole logged text).
  const strip=x=>String(x||'').replace(/^\s*(?:\d+[.)]|[-•])\s*/,'').replace(/\s+/g,' ').trim();
  let reasons=[];
  if(sec.why){reasons=sec.why.split('\n').map(strip).filter(Boolean);}
  else{
    const body=t.split('\n').find(l=>l.trim()&&!/^(STATUS|SIGNAL|Symbol|Conviction)\s*:/i.test(l.trim()))||'';
    body.replace(/\b(?:entry|stop|T1|T2)\s*~?\s*[$]?[\d.,]+/gi,'').split(/\s·\s|;\s+/).forEach(s=>{
      s=strip(s.replace(/^warnings:\s*/i,'')); if(s.length>=9&&!/^(US edge|Insider signal)$/i.test(s)) reasons.push(s);});
  }
  reasons=reasons.slice(0,5);
  const bear=sec.bear?strip(sec.bear.split('\n').find(l=>l.trim())||''):'';
  const reasonList=reasons.length?`<ol class="hrs">${reasons.map(r=>`<li>${esc(r.length>170?r.slice(0,167)+'…':r)}</li>`).join('')}</ol>`:'<div class="m" style="padding:6px 0">No reasons were logged for this one.</div>';
  const extra=[['Bear case',bear],['What kills the trade',sec.inval?strip(sec.inval.split('\n').find(l=>l.trim())||''):'']].filter(x=>x[1]).map(x=>`<div class="hrx"><b>${x[0]}</b> ${esc(x[1])}</div>`).join('');
  return `<div class="sigcard ${vc}">
    <div class="ptop"><div class="pid"><span class="ptk">${esc(e.ticker)}</span>${name&&name!==e.ticker?`<span class="pname">${esc(name)}</span>`:''}</div>
      <div class="pverd ${vc}">${vv}</div><div class="pconv">${noScore?'':`<b>${e.conviction}</b><span>/10</span>`}</div></div>
    ${entry||stop||t1?`<div class="pgrid" style="grid-template-columns:repeat(4,1fr)">${cell('Entry',entry?cur+entry:'')}${cell('Stop',stop?cur+stop:'','r')}${cell('Target',t1?cur+t1:'','g')}${cell('Risk : reward',rr?'1 : '+rr:'')}</div>`:''}
    <div class="ptags"><span class="ptag">${esc(e.ts||'')}</span>${e.status?`<span class="ptag">${esc(String(e.status).replace(/ — .*/,''))}</span>`:''}</div>
    <details class="pall"><summary><span>Top reasons</span><svg class="parr" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></summary>
      ${reasonList}${extra}
    </details></div>`;
}
async function loadHistoryDay(date){
  // 2026-10-19 owner: the day's cards open RIGHT BELOW the clicked day (no scrolling to the bottom); click again to close.
  const day=document.querySelector(`.histday[data-date="${CSS.escape(date)}"]`);
  const open=document.querySelector('.histInline');
  const wasThis=open&&open.dataset.date===date;
  if(open) open.remove();
  $$('.histday').forEach(el=>el.style.opacity='1');
  $('#histDetail').innerHTML='';
  if(wasThis||!day) return;
  $$('.histday').forEach(el=>el.style.opacity=el.dataset.date===date?'1':'.55');
  const box=document.createElement('div'); box.className='histInline'; box.dataset.date=date;
  box.style.cssText='margin:-2px 0 14px 14px;padding-left:12px;border-left:2px solid var(--line)';
  box.innerHTML='<div class="empty"><span class="spin"></span> loading…</div>';
  day.after(box);
  let entries=[];
  try{ entries=(await (await fetch('/api/history/'+encodeURIComponent(date))).json()).entries||[]; }catch(e){}
  if(!document.body.contains(box)) return;
  // 2026-10-21 owner: Morning Scan cards first, everything else (research picks, insider/voice buys …) after them.
  const isOther=e=>/ · /.test(String(e.status||''))&&!/morning scan/i.test(String(e.status||''));
  const scanE=entries.filter(e=>!isOther(e)), otherE=entries.filter(isOther);
  const hd=t=>`<div class="lbl" style="margin:14px 0 8px;opacity:.6">${t}</div>`;
  const isRes=e=>/^\s*Research\s*·/i.test(String(e.status||''));
  const resE=otherE.filter(isRes), restE=otherE.filter(e=>!isRes(e));
  box.innerHTML=entries.length?((resE.length?hd('Research'):'')+resE.map(historyEntryCard).join('')
    +(scanE.length?hd('Market research'):'')+scanE.map(historyEntryCard).join('')
    +(restE.length?hd('Other signals'):'')+restE.map(historyEntryCard).join('')):'<div class="empty">Nothing found for this day.</div>';
}

// Trace-back, added per direct request: clicking a ticker name on a Paper
// Trade card jumps here and shows every signal card that ticker has ever
// gotten across scan history — newest first — instead of making you
// remember which day it was logged and hunt through the day list yourself.
// histAllDays only carries lightweight per-day summaries (see scan_history.
// list_days()), so this narrows to the days that actually mention the
// ticker, then fetches each of those days' full card text in parallel via
// the same /api/history/<date> endpoint the normal day view already uses.
async function traceTicker(ticker){
  $$('.navtab').forEach(x=>x.classList.remove('on'));
  $('.navtab[data-page="history"]').classList.add('on');
  document.querySelectorAll('[id^="page-"]').forEach(el=>el.classList.toggle('hidden',el.id!=='page-history'));
  if(!histLoaded)await loadHistory();
  const tk=ticker.toUpperCase();
  const trace=$('#histTrace');
  trace.classList.remove('hidden');
  trace.innerHTML=`<div class="panel edge amb" style="margin-bottom:12px">
    <span class="spin"></span> Tracing ${esc(tk)} across scan history…</div>`;
  $('#histDays').classList.add('hidden');
  let entries=[];
  try{ entries=(await (await fetch('/api/history-ticker?t='+encodeURIComponent(tk))).json()).entries||[]; }catch(e){}
  if(!entries.length){
    trace.innerHTML=`<div class="panel edge mag" style="margin-bottom:12px">
      <div class="m">No logged signal card for <b>${esc(tk)}</b> yet — it may have been added to Paper Trade manually.</div>
      <button class="btn sm" style="margin-top:8px" onclick="clearTrace()">← Back to full history</button></div>`;
    $('#histDetail').innerHTML='';
    return;
  }

  trace.innerHTML=`<div class="panel edge amb" style="margin-bottom:12px;display:flex;align-items:center;gap:10px;flex-wrap:wrap">
    <span class="m">Tracing <b>${esc(tk)}</b> — ${entries.length} signal card${entries.length===1?'':'s'} across scan history</span>
    <button class="btn sm" style="margin-left:auto" onclick="clearTrace()">← Back to full history</button></div>`;
  $('#histDetail').innerHTML=entries.map(historyEntryCard).join('');
}
function clearTrace(){
  $('#histTrace').classList.add('hidden');$('#histTrace').innerHTML='';
  $('#histDays').classList.remove('hidden');
  applyHistoryFilter();
}

// ---------- research ----------
let _rJobId=null;
// ---------- 2026-10-19: owner prompts — Peer Comparison (am I paying a good price?) + Bear Case (is something quietly breaking?) ----------
function pbFmt(v,suf){ return (v===null||v===undefined)?'—':(fmt(v,2)+(suf||'')); }
async function loadPeers(tk){
  const box=$('#pbResult'); const id='pc_'+tk.replace(/\W/g,'');
  let el=document.getElementById(id); if(!el){ el=document.createElement('div'); el.id=id; el.className='panel edge cyn'; el.style.marginBottom='12px'; box.prepend(el); }
  el.innerHTML='<div class="empty"><span class="spin"></span> ⚖️ comparing '+esc(tk)+' with its 2 closest competitors…</div>';
  let d; try{ d=await (await fetch('/api/peers?t='+encodeURIComponent(tk))).json(); }catch(e){ el.innerHTML='<div class="empty a">Peer comparison failed.</div>'; return; }
  if(d.error){ el.innerHTML='<div class="empty a">'+esc(d.error)+'</div>'; return; }
  const rows=(d.rows||[]).map(r=>`<tr style="${r.ticker===d.ticker?'font-weight:600':''}">
    <td>#${r.rank}</td><td>${tk_(r.ticker)} <span class="m">${esc((r.name||'').slice(0,26))}</span></td>
    <td class="${(r.rev_yoy||0)>=0?'g':'r'}">${pbFmt(r.rev_yoy,'%')}</td><td>${pbFmt(r.fcf_margin,'%')}</td>
    <td>${pbFmt(r.ps)}</td><td>${r.pfcf?pbFmt(r.pfcf):(r.fcf_ttm!=null?'n/m':'—')}</td>
    <td>${pbFmt(r.fcf_yield,'%')} <span class="m">(${(r.fcf_yield_vs_tbill||0)>=0?'+':''}${pbFmt(r.fcf_yield_vs_tbill)} vs bill)</span></td>
    <td>${pbFmt(r.below_high,'%')}</td>
    <td style="${(r.trap||[]).length?'color:var(--red)':''}">${esc(r.rank_note||'')}</td></tr>`).join('');
  el.innerHTML=`<div class="lbl">⚖️ Peer comparison — am I paying a good price? <span class="m">${esc(d.rivals_how||'')}</span></div>
   <div style="overflow-x:auto"><table class="tbl" style="width:100%;font-size:12.5px"><tr><th>Rank</th><th>Stock</th><th>Rev growth (last Q, YoY)</th><th>FCF margin</th><th>P/S</th><th>P/FCF</th><th>FCF yield vs 3-mo T-bill ${pbFmt(d.tbill_3m,'%')}</th><th>vs 52-wk high</th><th>Trap check → rank</th></tr>${rows}</table></div>
   <div style="margin-top:8px;font-size:14px">👉 <b>${esc(d.verdict||'')}</b></div>
   <div class="m" style="font-size:11.5px;margin-top:4px">${esc(d.rules||'')}<br>Sources: ${esc((d.sources||[]).join(' · '))}</div>`;
}
function tk_(t){ return `<b>${esc(t)}</b>`; }
async function loadBear(tk){
  const box=$('#pbResult'); const id='bc_'+tk.replace(/\W/g,'');
  let el=document.getElementById(id); if(!el){ el=document.createElement('div'); el.id=id; el.className='panel edge red'; el.style.marginBottom='12px'; box.appendChild(el); }
  el.innerHTML='<div class="empty"><span class="spin"></span> 🐻 a short-seller is reading the filings, Form 4s and news on '+esc(tk)+'…</div>';
  let d; try{ d=await (await fetch('/api/bear?t='+encodeURIComponent(tk))).json(); }catch(e){ el.innerHTML='<div class="empty a">Bear case failed.</div>'; return; }
  if(d.error){ el.innerHTML='<div class="empty a">'+esc(d.error)+'</div>'; return; }
  const col={HIGH:'var(--red)',MED:'#f59e0b',LOW:'#eab308'};
  const src=s=>{ const m=String(s||'').match(/https?:\/\/\S+/); return m?`${esc(String(s).replace(m[0],'').replace(/ — $/,''))} <a href="${esc(m[0])}" target="_blank" rel="noopener">link</a>`:esc(s||''); };
  el.innerHTML=`<div class="lbl">🐻 Bear case — is something quietly breaking? <span class="m">${esc(d.by||'')}</span></div>
   ${(d.reasons||[]).map(r=>`<div style="padding:6px 0;border-bottom:1px solid var(--line,#2223)"><b style="color:${col[r.rank]||'inherit'}">${esc(r.rank)}</b> — ${esc(r.why)}<div class="m" style="font-size:11.5px">Source: ${src(r.source)}</div></div>`).join('')}
   ${d.research_gap?`<div class="m" style="color:#f59e0b;margin-top:6px">⚠ ${esc(d.research_gap)}</div>`:''}
   <div style="margin-top:8px;font-size:14px">Call: <b style="color:${d.verdict==='TRAP'?'var(--red)':'var(--grn)'}">${esc(d.verdict)}</b> — ${esc(d.verdict_why||'')}</div>
   <div style="margin-top:4px">🎯 <b>The one number that proves the bear wrong:</b> ${esc(d.prove_me_wrong||'')}</div>`;
}
$('#pcBtn').onclick=()=>{ const tk=$('#rTicker').value.trim().toUpperCase(); if(tk) loadPeers(tk); };
$('#bcBtn').onclick=()=>{ const tk=$('#rTicker').value.trim().toUpperCase(); if(tk) loadBear(tk); };
$('#rBtn').onclick=async()=>{
  const tk=$('#rTicker').value.trim().toUpperCase();
  if(!tk)return;
  loadPeers(tk); loadBear(tk);   // owner rule 2026-10-19: every research run answers both prompts
  const pickedName=$('#rTicker').dataset.pickedName||'';
  const b=$('#rBtn');b.disabled=true;b.textContent='Working…';
  $('#rStopBtn').classList.remove('hidden');
  $('#rProg').classList.remove('hidden');$('#rResult').innerHTML='';
  const job=await (await fetch('/api/analyze/'+encodeURIComponent(tk)+
    (pickedName?'?name='+encodeURIComponent(pickedName):''),{method:'POST'})).json();
  _rJobId=job.id;
  poll(job.id,st=>{
    $('#rStatus').innerHTML='<span class="spin"></span> '+esc(st.status);
    $('#rBar').style.width=(st.pct||10)+'%';
  },res=>{
    b.disabled=false;b.textContent='Analyse';$('#rBar').style.width='100%';
    $('#rStopBtn').classList.add('hidden');
    _rJobId=null;
    if(res.cancelled){$('#rStatus').innerHTML='<span class="a">Stopped — no further stage ran.</span>';return;}
    if(res.error){$('#rStatus').innerHTML='<span class="a">'+esc(res.error)+'</span>';return;}
    $('#rStatus').textContent='Done.';
    $('#rResult').innerHTML=planHTML(res.position_plan)+`<div class="cards">${signalCard(res)}</div>`;
    // Refresh the local "already researched" cache so this ticker shows up
    // in autocomplete immediately, not just after a page reload.
    fetch('/api/researched').then(r=>r.json()).then(d=>{window._RESEARCHED=d.results||[];}).catch(()=>{});
  });
};
$('#ddBtn').onclick=async()=>{
  const tk=$('#rTicker').value.trim().toUpperCase();
  if(!tk)return;
  const b=$('#ddBtn');b.disabled=true;b.textContent='Working…';
  $('#ddProg').classList.remove('hidden');$('#ddResult').innerHTML='';
  const job=await (await fetch('/api/deep-dive/'+encodeURIComponent(tk)+'?lang='+curLang(),{method:'POST'})).json();
  poll(job.id,st=>{
    $('#ddStatus').innerHTML='<span class="spin"></span> '+esc(st.status);
    $('#ddBar').style.width=(st.pct||10)+'%';
  },res=>{
    b.disabled=false;b.textContent='📄 Deep Dive Report';$('#ddBar').style.width='100%';
    if(res.cancelled){$('#ddStatus').innerHTML='<span class="a">Stopped.</span>';return;}
    if(res.error && !res.report){$('#ddStatus').innerHTML='<span class="a">'+esc(res.error)+'</span>';return;}
    $('#ddStatus').textContent='Done.';
    $('#ddResult').innerHTML=planHTML(res.position_plan)+deepDiveHTML(tk,res);
    $('#ddResult').scrollIntoView({behavior:'smooth',block:'start'});
  });
};
// Deep Dive layout: the verdict header block (BUY / NO BUY, buy zone, stop,
// target, how much further it could drop, what flips it) as a big banner +
// grid, then the report body without those header lines repeated.
function deepDiveHTML(tk,res){
  const hd=res.header||{};
  const warn=res.error?`<div class="m" style="color:var(--amb);margin-bottom:8px">⚠ ${esc(res.error)}</div>`:'';
  const v=hd.verdict_norm;
  const cls=v==='BUY'?'g':v==='NO BUY'?'r':'m';
  const body=(res.report||'').split('\n').filter(l=>!/^[\s>*\-•#]*\**\s*(VERDICT|CONFIDENCE|WHY|BUY ZONE|STOP|TARGET|COULD IT DROP FURTHER|WHAT FLIPS IT)\s*:/i.test(l)).join('\n').trim();
  const cell=(k,label)=>hd[k]?`<div class="scnkpi"><div class="k">${label}</div><div class="d" style="font-size:12.5px;color:var(--txt);line-height:1.5">${esc(hd[k])}</div></div>`:'';
  return `<div class="panel">
    <div class="lbl" style="margin-bottom:8px">Deep Dive · ${esc(tk)} <span class="m" style="font-size:10.5px;text-transform:none;letter-spacing:0">· written by ${esc(res.provider||'unknown')} from XANTHUM's own real data — analysis only, not financial advice</span></div>
    ${warn}
    ${v?`<div class="execcard ${cls}" style="margin-top:4px">
      <div class="execwho">🧭 VERDICT${hd.confidence?` · confidence ${esc(hd.confidence)}`:''}</div>
      <div class="execbig ${cls}" style="font-size:28px">${esc(v)}</div>
      ${hd.why?`<div class="execwhy">${esc(hd.why)}</div>`:''}
    </div>
    <div class="scnkpis" style="margin-top:0">
      ${cell('buy_zone','Buy zone')}${cell('stop','Stop — where it\'s wrong')}${cell('target','Target')}
      ${cell('could_it_drop_further','Could it drop further?')}${cell('what_flips_it','What flips the verdict')}
    </div>`:''}
    ${mdLite(body)}
  </div>`;
}
// ---------- strategy lab ----------
let slLoaded=false;
async function loadStrategyList(){
  try{
    const data=await (await fetch('/api/strategies')).json();
    const sel=$('#slStrategy');
    (data.strategies||[]).forEach(s=>{
      const o=document.createElement('option');
      o.value=s.id; o.textContent=s.name;
      sel.appendChild(o);
    });
  }catch(e){/* dropdown still has "All strategies" — fine to run without the rest */}
}

// Sensitivity table added 2026-09-08 — inspired by qanat's rebalance/decay
// sensitivity view (github.com/fidetolabs/qanat), which showed the SAME
// strategy swinging from +23% to -27% net just by changing how fast you
// act on a signal. This is the stock-equivalent honesty check: how much
// does the backtest depend on acting the instant a signal fires vs. a
// realistic scan→read→order delay (embargo_bars in backtest.py)?
function sensitivityHTML(sens){
  if(!sens||!sens.length)return '';
  const rows=sens.map(s=>s.error
    ?`<tr><td>${esc(s.label)}</td><td colspan="4" class="m">error: ${esc(s.error)}</td></tr>`
    :`<tr><td>${esc(s.label)}</td><td>${s.trades}</td>
       <td class="${s.return_pct>=0?'g':'r'}">${s.return_pct>=0?'+':''}${s.return_pct}%</td>
       <td>${s.win_rate!=null?s.win_rate+'%':'—'}</td>
       <td class="${s.beat_buy_hold>=0?'g':'r'}">${s.beat_buy_hold>=0?'+':''}${s.beat_buy_hold}%</td></tr>`).join('');
  return `<h3 style="margin-top:18px">Sensitivity to action delay </h3>
    <table style="width:100%;font-size:12.5px"><thead><tr><th style="text-align:left">Delay</th><th>Trades</th><th>Return</th><th>Win rate</th><th>vs Buy&amp;Hold</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

function comparisonHTML(comp){
  if(!comp||!comp.length)return '';
  // Buy&Hold's own return is the SAME number for every row (same ticker,
  // same period) — show it ONCE, plainly, above the table. Without this,
  // the "vs Buy&Hold" column only ever showed the GAP (e.g. "-87.9%"),
  // which reads as a contradiction next to a strategy's own "+128%" return
  // unless you can see what buy&hold itself actually made (here, +216.5%)
  // to understand the gap is "behind buy&hold by 87.9 points," not
  // "buy&hold lost 87.9%."
  const bh = comp.find(c=>c.buy_hold_return_pct!=null)?.buy_hold_return_pct;
  const bhBanner = bh!=null ? `<div class="m" style="margin-bottom:8px">
      Just buying and holding this ticker over the same period would have made
      <b class="${bh>=0?'g':'r'}">${bh>=0?'+':''}${bh}%</b> — every "Gap vs Buy&amp;Hold" column below is measured against that number.</div>` : '';
  const rows=comp.map(c=>c.error
    ?`<tr><td>${esc(c.name)}</td><td colspan="5" class="m">error: ${esc(c.error)}</td></tr>`
    :`<tr><td>${esc(c.name)}</td><td>${c.trades}</td>
       <td class="${(c.return_pct||0)>=0?'g':'r'}">${c.return_pct!=null?(c.return_pct>=0?'+':'')+c.return_pct+'%':'—'}</td>
       <td>${c.win_rate!=null?c.win_rate+'%':'—'}</td>
       <td>${c.max_drawdown_pct!=null?c.max_drawdown_pct+'%':'—'}</td>
       <td class="${(c.beat_buy_hold||0)>=0?'g':'r'}" title="Strategy return minus Buy&amp;Hold return. Negative = this strategy did WORSE than just holding.">${c.beat_buy_hold!=null?(c.beat_buy_hold>=0?'+':'')+c.beat_buy_hold+'%':'—'}</td></tr>`).join('');
  return `${bhBanner}<table style="width:100%;font-size:12.5px"><thead><tr><th style="text-align:left">Strategy</th><th>Trades</th><th>Return</th><th>Win rate</th><th>Max DD</th><th title="Strategy return minus Buy&amp;Hold return">Gap vs Buy&amp;Hold</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

function backtestResultHTML(res){
  if(res.error)return `<div class="empty a">${esc(res.error)}</div>`;
  const dr=res.actual_date_range||{};
  const dateNote=dr.start?`<div class="m" style="margin-bottom:10px">Actual data used: <b>${esc(dr.start)}</b> → <b>${esc(dr.end)}</b>
    (${res.bar_count} bars)${res.requested_period?` — you asked for "${esc(res.requested_period)}"`:''}</div>`:'';
  if(res.comparison && !res.metrics){
    // "all strategies" mode — just the ranking table, no single-strategy detail.
    return `${dateNote}<h3>Every strategy, ranked on the same bars</h3>${comparisonHTML(res.comparison)}`;
  }
  const m=res.metrics||{};
  const chartId='sl-chart-'+Date.now();
  return `${dateNote}
    <div class="kv" style="font-size:15px;margin-bottom:10px">
      <span>Trades <b>${m.total_trades||0}</b></span>
      <span>Win rate <b>${m.win_rate!=null?m.win_rate+'%':'—'}</b></span>
      <span>Return <b class="${(m.return_pct||0)>=0?'g':'r'}">${m.return_pct!=null?(m.return_pct>=0?'+':'')+m.return_pct+'%':'—'}</b></span>
      <span>Buy&amp;Hold <b>${m.buy_hold_return_pct!=null?(m.buy_hold_return_pct>=0?'+':'')+m.buy_hold_return_pct+'%':'—'}</b></span>
      <span>Beats B&amp;H <b class="${(m.beat_buy_hold||0)>=0?'g':'r'}">${m.beat_buy_hold!=null?(m.beat_buy_hold>=0?'+':'')+m.beat_buy_hold+'%':'—'}</b></span>
      <span>Max drawdown <b class="r">${m.max_drawdown_pct!=null?m.max_drawdown_pct+'%':'—'}</b></span>
      <span>Profit factor <b>${m.profit_factor??'—'}</b></span>
      <span>Sharpe <b>${m.sharpe??'—'}</b></span>
    </div>
    ${m.total_trades?'':'<div class="empty">No trades were triggered over this period.</div>'}
    ${sensitivityHTML(res.sensitivity)}
    <h3 style="margin-top:18px">Every strategy on the same bars <span class="sub">· for comparison</span></h3>
    ${comparisonHTML(res.comparison)}`;
}

let _slJobId=null;
$('#slBtn').onclick=async()=>{
  const tk=$('#slTicker').value.trim().toUpperCase();
  if(!tk){alert('Enter a ticker first.');return;}
  const strategy=$('#slStrategy').value;
  const period=$('#slPeriod').value;
  const stop=$('#slStop').value||'3';
  const target=$('#slTarget').value||'6';
  const short=$('#slShort').checked?'1':'0';
  const b=$('#slBtn');b.disabled=true;b.textContent='Working…';
  $('#slProg').classList.remove('hidden');$('#slResult').innerHTML='';$('#slBar').style.width='10%';
  const q=`?strategy=${encodeURIComponent(strategy)}&period=${encodeURIComponent(period)}&stop=${encodeURIComponent(stop)}&target=${encodeURIComponent(target)}&short=${short}`;
  const job=await (await fetch('/api/backtest/'+encodeURIComponent(tk)+q,{method:'POST'})).json();
  _slJobId=job.id;
  poll(job.id,st=>{
    $('#slStatus').innerHTML='<span class="spin"></span> '+esc(st.status);
    $('#slBar').style.width=(st.pct||10)+'%';
  },res=>{
    b.disabled=false;b.textContent='▶ Run Backtest';$('#slBar').style.width='100%';
    _slJobId=null;
    $('#slStatus').textContent=res.error?'':'Done.';
    $('#slResult').innerHTML=backtestResultHTML(res);
  });
};

// ---------- quant rank ----------
function _paramsLabel(p){
  if(!p||!Object.keys(p).length)return '<span class="m">default</span>';
  return Object.entries(p).map(([k,v])=>`${esc(k)}=${esc(String(v))}`).join(', ');
}
function quantRankHTML(rank){
  if(!rank)return '<div class="empty">Not run today yet.</div>';
  const benchRows=(rank.strategy_stats||[]).slice().sort((a,b)=>(b.profit_factor||0)-(a.profit_factor||0)).map(s=>
    `<tr>${s.active?'<td>✅</td>':'<td class="m">—</td>'}<td>${esc(s.strategy_name)}</td><td>${s.trades}</td>
     <td>${s.win_rate!=null?s.win_rate+'%':'—'}</td>
     <td class="${(s.profit_factor||0)>=1.5?'g':'a'}">${s.profit_factor??'—'}</td>
     <td style="font-size:11px">${_paramsLabel(s.params_used)}${s.params_tuned?' <span class="badge cyn" style="font-size:10.5px">tuned tonight</span>':''}</td></tr>`).join('');
  const resultRows=(rank.results||[]).map(r=>
    `<tr><td>${esc(r.ticker)}</td><td>${esc(r.strategy_name)}</td>
     <td class="${r.signal==='LONG'?'g':'r'}">${esc(r.signal)}</td>
     <td>${r.win_rate}%</td><td>${r.profit_factor}</td><td>${r.conviction}/10</td>
     <td style="font-size:11px">${_paramsLabel(r.params_used)}</td></tr>`).join('');
  return `<div class="m" style="margin-bottom:10px">Last run ${esc(rank.generated_at)} · ${rank.checked}/${rank.universe_size} tickers checked ·
    <b>${rank.strategies_active}/${rank.strategies_checked}</b> strategies cleared the bar today</div>
    <h3>Strategy bench/activate table </h3>
    <table style="width:100%;font-size:12.5px"><thead><tr><th></th><th style="text-align:left">Strategy</th><th>Pooled trades</th><th>Win rate</th><th>Profit factor</th><th style="text-align:left">Params used tonight</th></tr></thead>
    <tbody>${benchRows}</tbody></table>
    <h3 style="margin-top:16px">Live quant-validated matches </h3>
    ${resultRows?`<table style="width:100%;font-size:12.5px"><thead><tr><th style="text-align:left">Ticker</th><th>Strategy</th><th>Signal</th><th>Win rate</th><th>Profit factor</th><th>Conviction</th><th style="text-align:left">Params used</th></tr></thead>
    <tbody>${resultRows}</tbody></table>`:'<div class="empty">No active strategy is firing on any ticker in the current universe right now.</div>'}`;
}
async function loadQuantRank(){
  try{
    const data=await (await fetch('/api/quant-rank')).json();
    $('#qrResult').innerHTML=quantRankHTML(data.rank);
  }catch(e){
    $('#qrResult').innerHTML=`<div class="empty a">Couldn't load: ${esc(e.message)}</div>`;
  }
}
let _qrJobId=null;
$('#qrBtn').onclick=async()=>{
  const b=$('#qrBtn');b.disabled=true;b.textContent='Working…';
  $('#qrProg').classList.remove('hidden');$('#qrBar').style.width='10%';
  const job=await (await fetch('/api/quant-rank/run',{method:'POST'})).json();
  _qrJobId=job.id;
  poll(job.id,st=>{
    $('#qrStatus').innerHTML='<span class="spin"></span> '+esc(st.status);
    $('#qrBar').style.width=(st.pct||10)+'%';
  },res=>{
    b.disabled=false;b.textContent='▶ Run Quant Rank';$('#qrBar').style.width='100%';
    _qrJobId=null;
    $('#qrStatus').textContent=res.error?'':'Done.';
    $('#qrResult').innerHTML=res.error?`<div class="empty a">${esc(res.error)}</div>`:quantRankHTML(res);
  });
};

// ---------- exit review (self-improvement engine) ----------
// See exit_review.py's docstring for the full reasoning. This never edits
// stop_pct/target_pct itself — it's a report with the evidence attached,
// same "propose, don't silently apply" rule as everything else here.
function exitReviewBucketRows(rows){
  if(!rows||!rows.length)return '<div class="empty" style="font-size:12px">No data yet.</div>';
  return `<table style="width:100%;font-size:12.5px"><thead><tr><th style="text-align:left">Bucket</th><th>Trades</th>
    <th>Target hits</th><th>Stop hits</th><th>Verdict</th></tr></thead><tbody>
    ${rows.map(r=>`<tr><td>${esc(r.key)}</td><td>${r.trades_evaluated}</td>
      <td>${r.target_hits}${r.target_exited_early_pct!=null?` (${r.target_exited_early_pct}% ran further)`:''}</td>
      <td>${r.stop_hits}${r.stop_exited_early_pct!=null?` (${r.stop_exited_early_pct}% recovered)`:''}</td>
      <td class="sub" style="max-width:340px">${esc(r.verdict)}</td></tr>`).join('')}
    </tbody></table>`;
}
function autoTuneChangesHTML(changes){
  if(!changes||!changes.length)return '<div class="m" style="font-size:11.5px;margin-top:8px">No changes applied this run — nothing met the evidence bar.</div>';
  return `<div class="panel edge grn" style="padding:11px 14px;margin-top:12px">
    <div class="lbl" style="margin-bottom:6px">🔧 Fed back into the engine just now</div>
    ${changes.map(c=>`<div class="sub" style="margin-top:4px"><b>${esc(c.lever)}</b>: ${esc(JSON.stringify(c.before))} → ${esc(JSON.stringify(c.after))}<br>
      <span class="m" style="font-size:10.5px">${esc(c.reason||'')}</span></div>`).join('')}
  </div>`;
}
function autoTuneStateHTML(state){
  if(!state)return '';
  const rows=Object.entries(state.quant_strategy||{}).map(([sid,v])=>
    `<tr><td>${esc(sid)}</td><td>${v.stop_pct}%</td><td>${v.target_pct}%</td></tr>`).join('');
  const byRegime=state.vol_stop_mult_by_regime||{};
  const regimeRows=Object.entries(byRegime).map(([r,v])=>
    `<span style="margin-right:14px"><b class="${r==='choppy'?'a':r==='trending'?'g':'m'}">${esc(r)}</b>: ${v}</span>`).join('');
  return `<details style="margin-top:12px"><summary class="m" style="cursor:pointer;font-size:10.5px">Current tuned settings ▾</summary>
    <div style="margin-top:8px">
      <div class="sub">AI-debated cards' volatility-stop multiplier by market regime (started at 2.5 each — higher means wider stops):</div>
      <div class="sub" style="margin-top:4px">${regimeRows||'—'}</div>
      ${rows?`<table style="width:100%;font-size:12px;margin-top:8px"><thead><tr><th style="text-align:left">Quant strategy</th><th>Stop %</th><th>Target %</th></tr></thead>
      <tbody>${rows}</tbody></table>`:'<div class="m" style="font-size:11px;margin-top:6px">No per-strategy tuning yet — each quant strategy still uses the 3%/6% default.</div>'}
    </div></details>`;
}
function exitReviewHTML(rep){
  if(!rep)return '<div class="empty">Not run yet.</div>';
  if(!rep.closed_evaluable_trades){
    return `<div class="empty">${rep.closed_total?`${rep.closed_total} closed trade(s) found, but none could be evaluated `+
      `(no price data for the forward window, or they were closed manually rather than by hitting a stop/target).`:
      'No closed target/stop-hit paper trades yet — this needs real closed trades to learn from. Come back after some have closed.'}</div>`;
  }
  return `<div class="m" style="margin-bottom:10px">Generated ${esc(rep.generated_at)} · ${rep.closed_evaluable_trades}/${rep.closed_total} closed trades evaluated
    ${rep.skipped_no_price_data?` (${rep.skipped_no_price_data} skipped — no price data)`:''}</div>
    <div class="panel edge ${rep.overall.verdict.indexOf('evidence')>=0?'amb':'cyn'}" style="padding:11px 14px;margin-bottom:14px">
      <div class="lbl" style="margin-bottom:4px">Overall verdict</div>
      <div class="sub">${esc(rep.overall.verdict)}</div>
    </div>
    <h3>By conviction bucket</h3>${exitReviewBucketRows(rep.by_conviction)}
    <h3 style="margin-top:16px">By where the signal came from</h3>${exitReviewBucketRows(rep.by_origin)}
    <h3 style="margin-top:16px">By quant strategy </h3>${exitReviewBucketRows(rep.by_strategy)}
    ${rep.by_regime?`<h3 style="margin-top:16px">By market regime </h3>${exitReviewBucketRows(rep.by_regime)}`:''}
    ${autoTuneChangesHTML(rep.auto_tune_changes)}`;
}
async function loadExitReview(){
  // No GET endpoint for the review itself — this only ever shows what the
  // last manual run produced, in-memory on the page. But the CURRENT tuned
  // settings (auto_tune.json) persist across runs and across restarts, so
  // that part IS worth loading fresh every time the tab opens.
  $('#erResult').innerHTML=exitReviewHTML(null);
  try{
    const data=await (await fetch('/api/auto-tune-log')).json();
    $('#erResult').innerHTML += autoTuneStateHTML(data.state);
  }catch(e){/* fine to skip — the report itself is the main content */}
}
let _erJobId=null;
$('#erBtn').onclick=async()=>{
  const b=$('#erBtn');b.disabled=true;b.textContent='Working…';
  $('#erProg').classList.remove('hidden');$('#erBar').style.width='10%';
  const job=await (await fetch('/api/exit-review/run',{method:'POST'})).json();
  _erJobId=job.id;
  poll(job.id,st=>{
    $('#erStatus').innerHTML='<span class="spin"></span> '+esc(st.status);
    $('#erBar').style.width=(st.pct||10)+'%';
  },res=>{
    b.disabled=false;b.textContent='▶ Run Exit Review';$('#erBar').style.width='100%';
    _erJobId=null;
    $('#erStatus').textContent=res.error?'':'Done.';
    $('#erResult').innerHTML=res.error?`<div class="empty a">${esc(res.error)}</div>`:exitReviewHTML(res);
    if(!res.error){
      fetch('/api/auto-tune-log').then(r=>r.json()).then(data=>{
        $('#erResult').innerHTML += autoTuneStateHTML(data.state);
      }).catch(()=>{});
    }
  });
};

// Conviction calibration — plain arithmetic table, no job/poll needed since
// it's synchronous over already-logged trades (no LLM call at all).
async function loadCalibration(){
  const el=$('#calibResult');
  let d;
  try{ d=await (await fetch('/api/conviction-calibration')).json(); }
  catch(e){ el.innerHTML='<div class="empty">Could not load calibration data.</div>'; return; }
  if(d.error){ el.innerHTML=`<div class="empty a">${esc(d.error)}</div>`; return; }
  if(!d.rows || !d.rows.length){
    el.innerHTML=`<div class="empty">No closed trades with a conviction score yet.</div>`;
    return;
  }
  const rows=d.rows.map(r=>{
    const wrCls = r.win_rate==null?'m':r.win_rate>=60?'g':r.win_rate>=40?'a':'r';
    return `<tr${r.reliable?'':' style="opacity:.55"'}>
      <td><b>${r.conviction}/10</b></td>
      <td>${r.trades}</td>
      <td class="${wrCls}"><b>${r.win_rate!=null?r.win_rate+'%':'—'}</b></td>
      <td>${r.wins}W / ${r.losses}L</td>
      <td class="${r.total_pnl>=0?'g':'r'}">${r.total_pnl>=0?'+':''}${r.total_pnl}</td>
      <td class="m" style="font-size:10px">${r.open?`${r.open} still open · `:''}${r.trades===0?'none closed yet':r.reliable?'':`&lt;${d.min_trades_for_reliable} trades — not yet reliable`}</td>
    </tr>`;
  }).join('');
  el.innerHTML = `
    <table class="tbl"><thead><tr><th>Conviction</th><th>Trades</th><th>Win rate</th><th>W/L</th><th>Total P&amp;L</th><th></th></tr></thead>
    <tbody>${rows}</tbody></table>
    <div class="m" style="font-size:10.5px;margin-top:8px">Based on ${d.closed_trades_analyzed} closed trades total. Rows below ${d.min_trades_for_reliable} trades are shown dimmed — real numbers, just too small a sample to trust yet.</div>`;
}

$('#rStopBtn').onclick=async()=>{
  if(!_rJobId)return;
  $('#rStopBtn').disabled=true;$('#rStopBtn').textContent='Stopping…';
  await fetch('/api/job/'+_rJobId+'/cancel',{method:'POST'});
  $('#rStopBtn').disabled=false;$('#rStopBtn').textContent='■ Stop';
};
// ---------- symbol autocomplete: type "maybank"/"gold"/"xau" → real symbol ----------
// Generalized so any input+suggestion-box pair can use it, not just Research.
// A few common aliases (gold/silver/bitcoin/forex-style names) are shown
// instantly from a local list before the network search even responds, since
// Yahoo's search endpoint doesn't always surface futures/FX symbols well.
const QUICK_SUGGEST = [
  {symbol:'GC=F', name:'Gold Futures', type:'FUTURE', exchange:'COMEX'},
  {symbol:'XAUUSD', name:'Gold Spot / US Dollar', type:'FX', exchange:'OANDA'},
  {symbol:'SI=F', name:'Silver Futures', type:'FUTURE', exchange:'COMEX'},
  {symbol:'XAGUSD', name:'Silver Spot / US Dollar', type:'FX', exchange:'OANDA'},
  {symbol:'BTC-USD', name:'Bitcoin', type:'CRYPTO', exchange:'CCC'},
  {symbol:'ETH-USD', name:'Ethereum', type:'CRYPTO', exchange:'CCC'},
  {symbol:'CL=F', name:'Crude Oil Futures', type:'FUTURE', exchange:'NYMEX'},
];
function quickMatches(q){
  const ql=q.toLowerCase();
  const quick=QUICK_SUGGEST.filter(it=>it.symbol.toLowerCase().includes(ql)||it.name.toLowerCase().includes(ql));
  const mine=(window._RESEARCHED||[]).filter(it=>{
    const nm=(it.name||'').toLowerCase();
    // Also match with spaces stripped from the name, so a run-together
    // shorthand like "mbmr" matches "MBM Resources Berhad" even though
    // "mbmr" never appears as a substring of the spaced-out name.
    return it.symbol.toLowerCase().includes(ql)||nm.includes(ql)||nm.replace(/\s+/g,'').includes(ql);
  });
  // Already-researched tickers first — that's "yes, you looked at this
  // yesterday" answered instantly, before any network round trip, and it
  // still works even if Yahoo's live search is down or doesn't recognize
  // a shorthand/nickname query.
  const seen=new Set(mine.map(x=>x.symbol));
  return [...mine, ...quick.filter(x=>!seen.has(x.symbol))];
}
// Loaded once on page load so the "already researched" list is instant —
// no round trip needed just to type in the Research box.
window._RESEARCHED=[];
(async()=>{
  try{ window._RESEARCHED=(await (await fetch('/api/researched')).json()).results||[]; }
  catch(_){ /* autocomplete still works off QUICK_SUGGEST + live search */ }
})();
function setupSymbolAutocomplete(inputId, sugId, onPick){
  const input=$(inputId), box=$(sugId);
  let timer=null, items=[], sel=-1;
  function hide(){box.classList.add('hidden');sel=-1;}
  function show(list){
    items=list;
    if(!items.length){hide();return;}
    box.innerHTML=items.map((it,i)=>`<div class="sugitem" data-i="${i}">
      <b>${esc(it.symbol)}</b> <span class="m">${esc(it.type||'')}</span>
      <div class="meta">${esc(it.name||'')}${it.exchange?' · '+esc(it.exchange):''}</div></div>`).join('');
    box.classList.remove('hidden');
    box.querySelectorAll('.sugitem').forEach(el=>{
      el.onclick=()=>{const it=items[+el.dataset.i];input.value=it.symbol;input.dataset.pickedName=it.name||'';hide();onPick&&onPick();};
    });
  }
  input.addEventListener('input',e=>{
    const q=e.target.value.trim();
    clearTimeout(timer);
    if(q.length<2){hide();return;}
    show(quickMatches(q));   // instant local matches while we wait on the network
    timer=setTimeout(async()=>{
      try{
        const r=await (await fetch('/api/search?q='+encodeURIComponent(q))).json();
        const remote=(r.results||[]).filter(x=>!quickMatches(q).some(y=>y.symbol===x.symbol));
        show([...quickMatches(q),...remote]);
      }catch(_){/* keep whatever local matches are already showing */}
    },220);   // debounce so we don't hammer the search endpoint per keystroke
  });
  input.addEventListener('keydown',e=>{
    const open=!box.classList.contains('hidden');
    if(open&&(e.key==='ArrowDown'||e.key==='ArrowUp')){
      e.preventDefault();
      sel+=e.key==='ArrowDown'?1:-1;
      if(sel<0)sel=items.length-1;
      if(sel>=items.length)sel=0;
      box.querySelectorAll('.sugitem').forEach((el,i)=>el.classList.toggle('sel',i===sel));
      return;
    }
    if(e.key==='Enter'){
      if(open&&sel>=0){input.value=items[sel].symbol;hide();}
      else hide();
      onPick&&onPick();
    }
    if(e.key==='Escape')hide();
  });
  document.addEventListener('click',e=>{if(!e.target.closest(sugId)&&e.target!==input)hide();});
}
setupSymbolAutocomplete('#rTicker','#rSug',()=>$('#rBtn').click());
setupSymbolAutocomplete('#ptTicker','#ptSug');
setupSymbolAutocomplete('#cfTicker','#cfSug');
setupSymbolAutocomplete('#slTicker','#slSug',()=>$('#slBtn').click());

// ---------- candlestick chart with indicator overlays ----------
function candleChart(bars,ind,opts){
  opts=opts||{};
  if(!bars||!bars.length)return '<div class="empty">No bars.</div>';
  const proj=opts.projection||[];              // Kronos forward path (closes)
  const W=1000,H=330,PAD=34,RH=70,GAP=14;      // main + RSI subchart
  const n=bars.length+proj.length;
  const all=bars.flatMap(b=>[b.h,b.l]).concat(proj);
  const lo=Math.min(...all),hi=Math.max(...all),sp=(hi-lo)||1;
  const X=i=>PAD+i*(W-PAD*2)/Math.max(1,n-1);
  const Y=v=>H-PAD-(v-lo)/sp*(H-PAD*2);
  const bw=Math.max(1.4,Math.min(9,(W-PAD*2)/n*0.62));

  // candles — real OHLC bodies + wicks
  const candles=bars.map((b,i)=>{
    const up=b.c>=b.o,col=up?'#22c55e':'#ef4444';
    const yO=Y(b.o),yC=Y(b.c),top=Math.min(yO,yC),hgt=Math.max(1,Math.abs(yC-yO));
    return `<line x1="${X(i).toFixed(1)}" y1="${Y(b.h).toFixed(1)}" x2="${X(i).toFixed(1)}"
      y2="${Y(b.l).toFixed(1)}" stroke="${col}" stroke-width="1"/>
      <rect x="${(X(i)-bw/2).toFixed(1)}" y="${top.toFixed(1)}" width="${bw.toFixed(1)}"
      height="${hgt.toFixed(1)}" fill="${col}" opacity="${up?0.9:1}"/>`;
  }).join('');

  const line=(arr,col,dash,wid)=>{
    if(!arr||!arr.length)return '';
    let d='',started=false;
    arr.forEach((v,i)=>{if(v==null)return;d+=(started?'L':'M')+X(i).toFixed(1)+','+Y(v).toFixed(1);started=true;});
    return d?`<path d="${d}" fill="none" stroke="${col}" stroke-width="${wid||1.4}"
      ${dash?`stroke-dasharray="${dash}"`:''} opacity=".9"/>`:'';
  };

  // bollinger band fill
  let bb='';
  if(ind&&ind.bb_upper&&ind.bb_lower){
    const up=[],dn=[];
    ind.bb_upper.forEach((v,i)=>{if(v!=null)up.push([X(i),Y(v)]);});
    for(let i=ind.bb_lower.length-1;i>=0;i--){const v=ind.bb_lower[i];if(v!=null)dn.push([X(i),Y(v)]);}
    if(up.length>1)bb=`<path d="M${up.concat(dn).map(p=>p[0].toFixed(1)+','+p[1].toFixed(1)).join('L')}Z"
      fill="#ffffff" opacity=".06"/>`;
  }

  // kronos projection
  let projPath='';
  if(proj.length){
    const startX=bars.length-1,startY=Y(bars[bars.length-1].c);
    let d=`M${X(startX).toFixed(1)},${startY.toFixed(1)}`;
    proj.forEach((v,i)=>{d+=`L${X(bars.length+i).toFixed(1)},${Y(v).toFixed(1)}`;});
    const pc=proj[proj.length-1]>=bars[bars.length-1].c?'#22c55e':'#ef4444';
    projPath=`<path d="${d}" fill="none" stroke="${pc}" stroke-width="2.2" stroke-dasharray="6,4"/>
      <line x1="${X(startX).toFixed(1)}" y1="${PAD}" x2="${X(startX).toFixed(1)}" y2="${H-PAD}"
        stroke="#ffffff" stroke-dasharray="3,3" opacity=".6"/>
      <text x="${(X(startX)+4).toFixed(1)}" y="${PAD+10}" font-size="9" fill="#ffffff">now</text>`;
  }

  // entry / stop / target from the bias read
  let lvls='';
  const bi=opts.bias;
  if(bi&&bi.entry){
    const mk=(v,col,lab)=>v==null?'':`<line x1="${PAD}" y1="${Y(v).toFixed(1)}" x2="${W-PAD}"
      y2="${Y(v).toFixed(1)}" stroke="${col}" stroke-width="1.2" stroke-dasharray="7,4" opacity=".85"/>
      <text x="${PAD+3}" y="${(Y(v)-4).toFixed(1)}" font-size="9" fill="${col}" font-weight="700">${lab} ${v}</text>`;
    lvls=mk(bi.entry,'#ffffff','ENTRY')+mk(bi.stop,'#ef4444','STOP')+mk(bi.target,'#22c55e','TARGET');
  }

  // price axis
  const ticks=[0,.25,.5,.75,1].map(f=>{
    const v=lo+sp*(1-f),y=PAD+f*(H-PAD*2);
    return `<line x1="${PAD}" y1="${y.toFixed(1)}" x2="${W-PAD}" y2="${y.toFixed(1)}" stroke="#141a2c"/>
      <text x="${W-PAD+4}" y="${(y+3).toFixed(1)}" font-size="9" fill="#6f78a0">${v.toFixed(2)}</text>`;
  }).join('');

  // RSI subchart
  let rsiSvg='';
  if(ind&&ind.rsi&&ind.rsi.some(v=>v!=null)){
    const RY=v=>GAP+RH-(v/100)*RH;
    let d='',started=false;
    ind.rsi.forEach((v,i)=>{if(v==null)return;d+=(started?'L':'M')+X(i).toFixed(1)+','+RY(v).toFixed(1);started=true;});
    rsiSvg=`<svg viewBox="0 0 ${W} ${RH+GAP*2}" width="100%" height="${RH+GAP*2}">
      <rect x="${PAD}" y="${RY(70).toFixed(1)}" width="${W-PAD*2}" height="${(RY(30)-RY(70)).toFixed(1)}"
        fill="#ffffff" opacity=".04"/>
      <line x1="${PAD}" y1="${RY(70).toFixed(1)}" x2="${W-PAD}" y2="${RY(70).toFixed(1)}"
        stroke="#ef4444" stroke-dasharray="3,3" opacity=".55"/>
      <line x1="${PAD}" y1="${RY(30).toFixed(1)}" x2="${W-PAD}" y2="${RY(30).toFixed(1)}"
        stroke="#22c55e" stroke-dasharray="3,3" opacity=".55"/>
      <text x="${W-PAD+4}" y="${(RY(70)+3).toFixed(1)}" font-size="8.5" fill="#ef4444">70</text>
      <text x="${W-PAD+4}" y="${(RY(30)+3).toFixed(1)}" font-size="8.5" fill="#22c55e">30</text>
      <text x="${PAD}" y="10" font-size="9" fill="#6f78a0">RSI(14)</text>
      <path d="${d}" fill="none" stroke="#8b8b94" stroke-width="1.6"/></svg>`;
  }

  return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" style="overflow:visible">
    ${ticks}${bb}
    ${line(ind&&ind.bb_upper,'#ffffff','3,3',1)}
    ${line(ind&&ind.bb_lower,'#ffffff','3,3',1)}
    ${candles}
    ${line(ind&&ind.sma20,'#f2b90d',null,1.5)}
    ${line(ind&&ind.sma50,'#ffffff',null,1.5)}
    ${line(ind&&ind.sma200,'#c9c9d0',null,1.5)}
    ${lvls}${projPath}
  </svg>${rsiSvg}
  <div class="kv" style="margin-top:6px">
    <span style="color:#f2b90d">— SMA20</span><span style="color:#ffffff">— SMA50</span>
    <span style="color:#c9c9d0">— SMA200</span><span style="color:#ffffff">┈ Bollinger(20,2)</span>
    <span style="color:#8b8b94">— RSI(14)</span>
    ${proj.length?'<span class="m">┈ Kronos projection</span>':''}
    <span class="m" style="margin-left:auto">green/red candles = real OHLC</span></div>`;
}

function biasPanel(bi){
  if(!bi)return '';
  const cls=bi.bias==='LONG'?'buy':bi.bias==='SHORT'?'sell':'hold';
  const why=bi.why||{};
  const tps=bi.targets||[];
  const tpLabels=['TP1','TP2','TP3'];
  return `<div class="panel edge ${bi.bias==='LONG'?'grn':bi.bias==='SHORT'?'mag':'cyn'}" style="margin-top:14px">
    <div class="lbl">⚡ TRADE SIGNAL — entry / stop / targets</div>
    <div style="display:flex;gap:13px;align-items:center;flex-wrap:wrap;margin-bottom:9px">
      <span class="badge ${cls}" style="font-size:13px">${esc(bi.bias)}</span>
      <span class="m">signal score ${bi.score>0?'+':''}${bi.score}</span>
      ${bi.entry?`<span>Entry <b>${fmt(bi.entry)}</b></span>
        <span>Stop <b class="r">${fmt(bi.stop)}</b></span>
        ${tps.map((t,i)=>`<span>${tpLabels[i]} <b class="g">${fmt(t)}</b></span>`).join('')}
        ${bi.rr?`<span>R:R (to TP2) <b>${bi.rr}</b></span>`:''}`:'<span class="m">NO TRADE — signals conflict or R:R too thin. A skipped setup is a valid signal.</span>'}
    </div>
    ${bi.entry?`<div class="rbox" style="margin-bottom:9px"><h4 class="a">Why these numbers</h4>
      <ul>
        <li><b>Entry</b> — ${esc(why.entry||'')}</li>
        <li><b>Stop</b> — ${esc(why.stop||'')}</li>
        <li><b>TP1</b> — ${esc(why.tp1||'')}</li>
        <li><b>TP2</b> — ${esc(why.tp2||'')}</li>
        <li><b>TP3</b> — ${esc(why.tp3||'')}</li>
      </ul></div>`:''}
    <div class="reasons"><div class="rbox"><h4 class="g">What the indicators say</h4>
      <ul>${(bi.reasons||[]).map(r=>`<li>${esc(r)}</li>`).join('')}</ul></div>
      <div class="rbox"><h4 class="a">Key levels</h4>${levelsHTML(bi.levels)||'<div class="m">—</div>'}</div></div>
  </div>`;
}

// ---------- TradingView widget (real chart, full toolbar, draggable/zoomable) ----------
// This is TradingView's own free "Advanced Chart" widget — not a custom
// re-implementation — so it looks and behaves exactly like tradingview.com:
// drawing tools, indicators, timeframes, replay, the works. We just map our
// internal symbols (GC=F, BTC-USD, NVDA...) to the exchange:symbol format
// the widget expects.
function tvSymbol(sym){
  const s=(sym||'').toUpperCase().trim();
  const map={
    'GC=F':'COMEX:GC1!','SI=F':'COMEX:SI1!','CL=F':'NYMEX:CL1!',
    'XAUUSD':'OANDA:XAUUSD','XAGUSD':'OANDA:XAGUSD',   // display alias — the
                                                        // live chart CAN show
                                                        // real OANDA spot even
                                                        // though data-fetch uses
                                                        // GC=F/SI=F as proxy
    'BTC-USD':'BINANCE:BTCUSDT','ETH-USD':'BINANCE:ETHUSDT',
    'SOL-USD':'BINANCE:SOLUSDT','DOGE-USD':'BINANCE:DOGEUSDT',
  };
  if(map[s])return map[s];
  if(s.endsWith('.KL'))return 'MYX:'+s.slice(0,-3);          // Bursa Malaysia
  if(s.endsWith('-USD'))return 'BINANCE:'+s.replace('-USD','')+'USDT'; // other crypto
  if(s.endsWith('=F'))return s.replace('=F','1!');            // generic futures guess
  return s;                                                    // plain ticker — widget auto-resolves exchange
}
let tvSeq=0;
function loadTVWidget(containerId,sym){
  const el=document.getElementById(containerId);
  if(!el)return;
  el.innerHTML='';
  const myId=containerId+'-'+(++tvSeq);
  const inner=document.createElement('div');
  inner.id=myId;
  inner.style.height='560px';
  el.appendChild(inner);
  const script=document.createElement('script');
  script.src='https://s3.tradingview.com/tv.js';
  script.onload=()=>{
    if(!window.TradingView)return;
    new window.TradingView.widget({
      autosize:true,
      symbol:tvSymbol(sym),
      interval:'D',
      timezone:'Etc/UTC',
      theme:'dark',
      style:'1',
      locale:'en',
      toolbar_bg:'#0b0b0c',
      enable_publishing:false,
      hide_side_toolbar:false,
      allow_symbol_change:true,
      studies:['STD;SMA','STD;RSI'],
      container_id:myId,
    });
  };
  document.body.appendChild(script);
}

// ---------- leveled candlestick chart (support/resistance/entry/stop/TP labeled) ----------
// Uses TradingView's own open-source Lightweight Charts library (MIT, free,
// no API key) — NOT the tradingview.com website embed. The website widget
// (used on the Gold/Crypto tab) is a locked iframe that won't accept
// programmatic drawings; this library is the one TradingView ships precisely
// so real levels can be drawn on top of real candles. Real OHLC bars come
// straight from /api/chart/<ticker>, the same data bias_read() uses.
let lwReady=null;
function loadLW(cb){
  if(window.LightweightCharts){cb();return;}
  if(lwReady){lwReady.then(cb);return;}
  lwReady=new Promise(res=>{
    const s=document.createElement('script');
    s.src='https://unpkg.com/lightweight-charts@4/dist/lightweight-charts.standalone.production.js';
    s.onload=res;
    document.body.appendChild(s);
  });
  lwReady.then(cb);
}

async function renderLeveledChart(containerId, ticker, period){
  const el=document.getElementById(containerId);
  if(!el)return;
  el.innerHTML='<div class="empty"><span class="spin"></span> loading chart…</div>';
  let data;
  try{
    data=await (await fetch('/api/chart/'+encodeURIComponent(ticker)+'?period='+(period||'1y'))).json();
  }catch(e){
    el.innerHTML=`<div class="empty a">Chart failed to load: ${esc(e.message)}</div>`;
    return;
  }
  if(data.error){el.innerHTML=`<div class="empty a">${esc(data.error)}</div>`;return;}
  const bars=(data.bars||[]).map(b=>({time:b.t,open:b.o,high:b.h,low:b.l,close:b.c}));
  if(!bars.length){el.innerHTML='<div class="empty">No bars to chart.</div>';return;}
  loadLW(()=>{
    el.innerHTML='';
    el.style.height='420px';
    const chart=LightweightCharts.createChart(el,{
      layout:{background:{color:'transparent'},textColor:'#aab3c8'},
      grid:{vertLines:{color:'rgba(255,255,255,.05)'},horzLines:{color:'rgba(255,255,255,.05)'}},
      width:el.clientWidth,height:410,
      timeScale:{timeVisible:false,borderColor:'rgba(255,255,255,.12)'},
      rightPriceScale:{borderColor:'rgba(255,255,255,.12)'},
      crosshair:{mode:0},
    });
    const cs=chart.addCandlestickSeries({upColor:'#22c55e',downColor:'#ef4444',borderVisible:false,
      wickUpColor:'#22c55e',wickDownColor:'#ef4444'});
    cs.setData(bars);
    const bi=data.bias||{};
    const mkLine=(price,color,title,dashed)=>{
      if(!price)return;
      cs.createPriceLine({price,color,lineWidth:2,lineStyle:dashed?2:0,axisLabelVisible:true,title});
    };
    mkLine(bi.entry,'#ffffff','ENTRY',false);
    mkLine(bi.stop,'#ef4444','STOP',false);
    (bi.targets||[]).forEach((t,i)=>mkLine(t,'#22c55e','TP'+(i+1),false));
    ((bi.levels&&bi.levels.support)||[]).forEach(s=>mkLine(s.price,'rgba(34,197,94,.55)','SUPPORT',true));
    ((bi.levels&&bi.levels.resistance)||[]).forEach(r=>mkLine(r.price,'rgba(239,68,68,.55)','RESIST',true));
    chart.timeScale().fitContent();
    try{new ResizeObserver(()=>chart.applyOptions({width:el.clientWidth})).observe(el);}catch(_){}
  });
}

// ---------- chat bot ----------
// Persisted across reloads/restarts (added 2026-09-17 — "can see back
// history chat and all like open new chat or oemehting"): the active
// conversation lives in localStorage under CHAT_ACTIVE_KEY, and "New chat"
// archives it into CHAT_SESSIONS_KEY (capped list) before starting fresh.
// This is client-side only — nothing server-side stores it (see chat_bot.py/
// server.py's job_chat, which still just takes a plain history array per
// call) — but that's enough for "don't lose my chat on refresh" and "let me
// look back at an old conversation", which is what was actually asked for.
const CHAT_ACTIVE_KEY='xanthum_chat_active_v1';
const CHAT_SESSIONS_KEY='xanthum_chat_sessions_v1';
const CHAT_MAX_SESSIONS=25;
let chatHistory=[];   // [{role:'user'|'bot', text}]
const chatLog=$('#chatLog'), chatInput=$('#chatInput');
const GREETING='Ask a question or tell me what to do — "run the morning scan", "should I sell NVDA", "backtest AAPL with supertrend", "what does R:R mean".';

function _loadJSON(key,fallback){ try{return JSON.parse(localStorage.getItem(key))||fallback;}catch(_){return fallback;} }
function _saveActive(){ try{localStorage.setItem(CHAT_ACTIVE_KEY,JSON.stringify(chatHistory));}catch(_){} }

function mdLite(t){
  const E=x=>String(x).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
  const inline=x=>E(x).replace(/\*\*([^*]+)\*\*/g,'<b>$1</b>').replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,]|$)/g,'$1<i>$2</i>')
    .replace(/(https?:\/\/[^\s<)]+)/g,(m)=>{let h='';try{h=new URL(m.replace(/&amp;/g,'&')).hostname.replace(/^www\./,'')}catch(_){h='link'}return `<a href="${m}" target="_blank" rel="noopener">${h} ↗</a>`;})
    .replace(/(^|[\s(])\$([A-Z][A-Z0-9.\-]{0,9})\b/g,'$1<a href="#" onclick="openStock(\'$2\');return false">$$$2</a>');
  const out=[];let list=null;
  String(t||'').split('\n').forEach(raw=>{const l=raw.trim();
    const m=l.match(/^[*\-•]\s+(.*)/);
    if(m){ if(!list){list=[];} list.push('<li>'+inline(m[1])+'</li>'); return; }
    if(list){out.push('<ul>'+list.join('')+'</ul>');list=null;}
    if(!l) return;
    const h=l.match(/^#{1,4}\s+(.*)/); if(h){out.push('<h4>'+inline(h[1])+'</h4>');return;}
    out.push('<p>'+inline(l)+'</p>');});
  if(list) out.push('<ul>'+list.join('')+'</ul>');
  return out.join('');
}
window.mdLite=mdLite;
function chatBubble(text,cls){
  const d=document.createElement('div');
  d.className='cmsg '+cls;
  if(cls==='cbot') d.innerHTML=mdLite(text); else d.textContent=text;
  chatLog.appendChild(d);
  chatLog.scrollTop=chatLog.scrollHeight;
  return d;
}

function renderChatFromHistory(hist){
  chatLog.innerHTML='';
  if(!hist||!hist.length){
    chatBubble(GREETING,'cbot');
    return;
  }
  hist.forEach(t=>chatBubble(t.text,t.role==='user'?'cuser':'cbot'));
}

// Restore whatever was open last time this page loaded.
chatHistory=_loadJSON(CHAT_ACTIVE_KEY,[]);
renderChatFromHistory(chatHistory);

function startNewChat(){
  if(chatHistory.length){
    const sessions=_loadJSON(CHAT_SESSIONS_KEY,[]);
    sessions.unshift({endedAt:new Date().toISOString(), history:chatHistory,
      preview:(chatHistory.find(t=>t.role==='user')||{}).text||'(empty)'});
    try{localStorage.setItem(CHAT_SESSIONS_KEY,JSON.stringify(sessions.slice(0,CHAT_MAX_SESSIONS)));}catch(_){}
  }
  chatHistory=[];
  _saveActive();
  renderChatFromHistory(chatHistory);
  $('#chatHistPop').classList.add('hidden');
}

function openChatHistory(){
  const pop=$('#chatHistPop');
  const sessions=_loadJSON(CHAT_SESSIONS_KEY,[]);
  if(!sessions.length){
    pop.innerHTML='<div class="sub" style="padding:10px">No past chats yet.</div>';
  }else{
    pop.innerHTML=sessions.map((s,i)=>{
      const when=new Date(s.endedAt).toLocaleString([], {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});
      return `<div class="chatHistItem" onclick="loadChatSession(${i})">
        <div style="font-size:11px;color:var(--mut)">${esc(when)}</div>
        <div style="font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc((s.preview||'').slice(0,60))}</div>
      </div>`;
    }).join('');
  }
  pop.classList.toggle('hidden');
}

function loadChatSession(i){
  const sessions=_loadJSON(CHAT_SESSIONS_KEY,[]);
  const s=sessions[i];
  if(!s)return;
  // Opening an old session archives whatever's currently active first, so
  // nothing typed in the current conversation gets silently discarded.
  if(chatHistory.length){
    const cur=_loadJSON(CHAT_SESSIONS_KEY,[]);
    cur.unshift({endedAt:new Date().toISOString(), history:chatHistory,
      preview:(chatHistory.find(t=>t.role==='user')||{}).text||'(empty)'});
    try{localStorage.setItem(CHAT_SESSIONS_KEY,JSON.stringify(cur.slice(0,CHAT_MAX_SESSIONS)));}catch(_){}
  }
  chatHistory=(s.history||[]).slice();
  _saveActive();
  renderChatFromHistory(chatHistory);
  $('#chatHistPop').classList.add('hidden');
}

$('#chatFab').onclick=()=>{
  $('#chatPanel').classList.toggle('hidden');
  if(!$('#chatPanel').classList.contains('hidden'))chatInput.focus();
};
$('#chatClose').onclick=()=>$('#chatPanel').classList.add('hidden');
$('#chatNewBtn').onclick=startNewChat;
$('#chatHistBtn').onclick=openChatHistory;

async function sendChat(){
  const msg=chatInput.value.trim();
  if(!msg)return;
  chatInput.value='';
  chatBubble(msg,'cuser');
  chatHistory.push({role:'user',text:msg});
  _saveActive();
  $('#chatSend').disabled=true;
  const thinking=chatBubble('…','cbot');

  let job;
  try{
    job=await (await fetch('/api/chat',{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({message:msg,history:chatHistory.slice(-10)})})).json();
    if(job.error)throw new Error(job.error);
  }catch(e){
    thinking.textContent='Couldn\'t reach the server: '+e.message;
    thinking.classList.add('cerr');
    $('#chatSend').disabled=false;
    return;
  }

  poll(job.id,st=>{
    thinking.textContent=(st.status||'thinking…');
  },res=>{
    $('#chatSend').disabled=false;
    if(!res||res.error){
      thinking.textContent='Error: '+esc((res&&res.error)||'no response');
      thinking.classList.add('cerr');
      return;
    }
    thinking.innerHTML=mdLite(res.reply||'(no reply)');
    chatHistory.push({role:'bot',text:res.reply||''});
    _saveActive();
    // If the action produced real data, drop a compact card in too so you
    // don't have to tab-switch to see it.
    if(res.data&&res.action&&res.action!=='none'){
      const card=document.createElement('div');
      card.className='cmsg cbot';
      card.style.fontSize='11px';
      if(res.action==='analyze'||res.action==='position'){
        card.innerHTML=signalCard(res.data)||JSON.stringify(res.data).slice(0,300);
      }else if(res.action==='scan'&&res.data.cards){
        card.innerHTML=res.data.cards.map(c=>signalCard(c)).join('');
      }else if(res.action==='portfolio'&&res.data.summary){
        const s=res.data.summary;
        card.textContent=`Total assets: ${fmt(s.total_assets)} ${s.currency} · Cash ${fmt(s.cash)}`;
      }else{
        card.textContent='(see the relevant tab for full details)';
      }
      chatLog.appendChild(card);
      chatLog.scrollTop=chatLog.scrollHeight;
    }
  });
}
$('#chatSend').onclick=sendChat;
chatInput.addEventListener('keydown',e=>{if(e.key==='Enter')sendChat();});

// ---------- market pulse (Research tab): live news + why-it-matters ----------
const PULSE_DIR_BADGE={up:['▲ LIKELY UP','buy'],down:['▼ LIKELY DOWN','ssell'],mixed:['◆ MIXED / UNCLEAR','hold']};

// ---------- market pulse: dismiss/flag-read state ----------
// Each urgent item gets a stable id (ticker + title) so it can be flagged
// read from the ✕ button on its row, and stays flagged (localStorage) across
// reloads until new news actually replaces it. (The rotating globe visual
// that used to sit above this list was removed 2026-09-17 per request.)
const PULSE_DISMISSED_KEY='xanthum_pulse_dismissed_v1';
function _pulseDismissedSet(){
  try{ return new Set(JSON.parse(localStorage.getItem(PULSE_DISMISSED_KEY)||'[]')); }
  catch(e){ return new Set(); }
}
function _pulseSaveDismissed(set){
  try{ localStorage.setItem(PULSE_DISMISSED_KEY, JSON.stringify([...set])); }catch(e){}
}
function _pulseItemId(ticker,item){ return (ticker||'')+'|'+(item.title||'').slice(0,80); }
function dismissPulseItem(id){
  const set=_pulseDismissedSet();
  set.add(id);
  _pulseSaveDismissed(set);
  loadPulse();  // rerenders the list (item now filtered out) and the globe
}

function newsRow(item, flagId){
  const [dLabel,dCls]=PULSE_DIR_BADGE[item.direction]||PULSE_DIR_BADGE.mixed;
  return `<div style="padding:8px 0;border-bottom:1px solid var(--line)">
    <a href="${esc(item.url||'#')}" target="_blank" rel="noopener"
       style="color:var(--txt);font-size:12px;font-weight:600;text-decoration:none">
       ${esc(item.title)}</a>
    ${item.publisher?`<span class="m" style="margin-left:7px">· ${esc(item.publisher)}</span>`:''}
    <span class="badge ${dCls}" style="margin-left:7px;font-size:10.5px">${dLabel}</span>
    ${flagId?`<button class="btn sm" style="margin-left:7px;padding:2px 8px;font-size:10px"
       title="Flag as read — clears it from Urgent" onclick="dismissPulseItem('${esc(flagId)}')">✕ flag read</button>`:''}
    <div class="m" style="margin-top:4px;line-height:1.5">
      <span style="color:var(--amb)">Why it matters:</span> ${esc(item.why||'')}</div>
    <div class="m" style="margin-top:2px;line-height:1.5">
      <span style="color:var(--cyn)">Predicted conclusion:</span> ${esc(item.conclusion||'')}</div>
    ${item.confidence_note?`<div class="m" style="margin-top:2px;font-size:10.5px;opacity:.75">${esc(item.confidence_note)}</div>`:''}
  </div>`;
}
// ---------- super investors (13F, real SEC data, free) ----------
async function loadSuperInvestorPicker(){
  const sel=$('#siPicker');
  if(!sel)return;
  let d;
  try{ d=await (await fetch('/api/super-investors')).json(); }
  catch(e){ sel.innerHTML='<option value="">Loading…</option>'; window._siTry=(window._siTry||0)+1; if(window._siTry<6)setTimeout(loadSuperInvestorPicker,5000); return; }
  sel.innerHTML=(d.names||[]).map(n=>`<option value="${esc(n)}">${esc(n.replace(/\b\w/g,c=>c.toUpperCase()))}</option>`).join('');
  $('#siLoadBtn').onclick=loadSuperInvestor;
  if(d.names && d.names.length) loadSuperInvestor();
}
async function loadSuperInvestor(){
  const box=$('#superInvestor');
  const name=$('#siPicker').value;
  if(!name)return;
  box.innerHTML='<div class="empty"><span class="spin"></span> loading…</div>';
  let d;
  try{ d=await (await fetch('/api/super-investor/'+encodeURIComponent(name))).json(); }
  catch(e){ box.innerHTML='<div class="empty a">Could not load holdings.</div>'; return; }
  if(d.error){ box.innerHTML=`<div class="empty a">${esc(d.error)}</div>`; return; }
  const rows=(d.holdings||[]).map(h=>`
    <tr><td>${esc(h.issuer||'')}</td><td>${h.weight_pct}%</td>
        <td>$${(h.value||0).toLocaleString()}</td></tr>`).join('');
  box.innerHTML=`
    <div class="sub" style="margin-bottom:8px">${esc(d.note||'')} · as of ${esc(d.as_of||'?')}</div>
    <table class="tbl"><thead><tr><th>Holding</th><th>Portfolio weight</th><th>Value</th></tr></thead>
    <tbody>${rows||'<tr><td colspan="3">No holdings on file.</td></tr>'}</tbody></table>`;
}

async function loadMacroTracker(){
  const el=$('#macroTracker');
  if(!el)return;
  el.innerHTML='<div class="empty"><span class="spin"></span> loading…</div>';
  let d;
  try{ d=await (await fetch('/api/macro-tracker')).json(); }
  catch(e){ window._mtTry=(window._mtTry||0)+1; el.innerHTML='<div class="empty">'+(window._mtTry<6?'Server still starting — retrying…':'Macro tracker unavailable right now.')+'</div>'; if(window._mtTry<6)setTimeout(loadMacroTracker,5000); return; }

  const flag=d.day_flag||{};
  const flagCls=flag.level==='caution'?'amb':'grn';
  const flagIcon=flag.level==='caution'?'⚠️':'✅';
  let html=`<div class="panel edge ${flagCls}" style="margin-bottom:12px">
    <div class="lbl" style="margin-bottom:4px">${flagIcon} ${flag.level==='caution'?'Caution today':'Normal conditions'}</div>
    <div class="m" style="line-height:1.5">${esc(flag.detail||'')}</div>
    <div class="m" style="margin-top:4px;font-size:10.5px;opacity:.7">${esc(flag.note||'')}</div>
  </div>`;

  const vix=d.vix||{};
  const fomc=d.next_fomc;
  html+=`<div class="kv" style="margin-bottom:12px">
    <span class="badge hold">VIX ${vix.vix!=null?esc(vix.vix):'—'} · ${esc(vix.regime||'unknown')}</span>
    ${fomc?`<span class="badge ${fomc.days_out<=1?'ssell':'hold'}">Next FOMC: ${esc(fomc.date)} (${fomc.days_out===0?'today':fomc.days_out===1?'tomorrow':fomc.days_out+'d out'})</span>`:''}
  </div>`;

  const lb=d.local_backdrop||[];
  if(lb.length){
    html+=`<div class="lbl" style="margin-bottom:6px">${d.market==='HK'?'🇭🇰 Hong Kong':'🇲🇾 Malaysia'} backdrop — index, currency, bellwethers</div>
      <div class="panel" style="margin-bottom:12px"><table class="tbl"><thead><tr><th>What</th><th>Symbol</th><th>5d</th><th>20d</th></tr></thead><tbody>
      ${lb.map(r=>`<tr><td>${esc(r.name)}</td><td class="m">${esc(r.symbol)}</td>
        <td class="${(r.return_5d_pct||0)>=0?'g':'r'}">${r.return_5d_pct!=null?(r.return_5d_pct>=0?'+':'')+r.return_5d_pct+'%':'—'}</td>
        <td class="${(r.return_20d_pct||0)>=0?'g':'r'}">${r.return_20d_pct!=null?(r.return_20d_pct>=0?'+':'')+r.return_20d_pct+'%':'—'}</td></tr>`).join('')}
      </tbody></table></div>`;
  }
  // 2026-10-19 owner: no sector rotation / position mapping on Market Pulse (it mixed paper trades in as 'your positions')
  el.innerHTML=html;
}
async function loadPulse(){
  const uEl=$('#pulseUrgent'), mEl=$('#pulseModerate'), gEl=$('#pulseGeneral');
  uEl.innerHTML=mEl.innerHTML=gEl.innerHTML='<div class="empty"><span class="spin"></span> loading…</div>';
  let d;
  try{ d=await (await fetch('/api/pulse')).json(); }
  catch(e){ window._puTry=(window._puTry||0)+1; uEl.innerHTML='<div class="empty">'+(window._puTry<6?'Server still starting — retrying…':'Market pulse unavailable right now.')+'</div>'; mEl.innerHTML=gEl.innerHTML=''; if(window._puTry<6)setTimeout(loadPulse,5000); return; }
  if(d&&d.loading){ uEl.innerHTML='<div class="empty"><span class="spin"></span> Gathering today\'s news…</div>'; setTimeout(loadPulse,8000); return; }

  // URGENT — anything that directly touches a ticker you actually hold:
  // earnings on a holding, and news specifically about a holding. Each
  // urgent item also gets a stable id (ticker + title) so it can be
  // individually flagged read — from the ✕ button on the row itself or by
  // clicking its dot on the globe below — and stays flagged (localStorage,
  // this is a real long-running local app, not a throwaway chat preview)
  // across reloads until new news actually replaces it.
  const dismissed=_pulseDismissedSet();
  let urgent='';
  const earnSoon=(d.holdings||[]).filter(h=>h.earnings);
  if(earnSoon.length){
    urgent+=`<div class="lbl">Earnings on your holdings</div>
      <div class="kv" style="margin-bottom:10px">
        ${earnSoon.map(h=>`<span class="badge ${h.earnings.days_out<=1?'ssell':'hold'}">
          ${esc(h.ticker)} ${esc(h.earnings.when)} (${esc(h.earnings.date)})</span>`).join(' ')}
      </div>`;
  }
  (d.holdings||[]).forEach(h=>{
    if(!h.news||!h.news.length)return;
    const liveNews=h.news.filter(n=>!dismissed.has(_pulseItemId(h.ticker,n)));
    if(!liveNews.length)return;  // every item for this holding was flagged read — don't show an empty heading
    urgent+=`<div class="lbl" style="margin-top:12px">${esc(h.ticker)} <span class="m" style="text-transform:none;letter-spacing:0">· your holding</span></div>`;
    urgent+=liveNews.map(n=>newsRow(n,_pulseItemId(h.ticker,n))).join('');
  });
  uEl.innerHTML=`<h2 style="margin-top:0">🔴 Urgent <span class="sub">directly hits a stock you hold</span></h2>
    <div class="panel edge mag">${urgent||'<div class="empty">Nothing directly touching your holdings right now.</div>'}</div>`;

  // MODERATE — broad market-wide news (SPY+TLT+^TNX, macro headlines
  // promoted to the front — see market_pulse.py) + the real macro backdrop
  // (live VIX + the Fed's own published FOMC date, not a heuristic guess).
  const bd=d.macro_backdrop||{};
  let moderate='';
  if(bd.vix!=null||bd.fomc_days_out!=null){
    const fomcBit=bd.fomc_days_out!=null
      ? (bd.fomc_days_out<=1
          ? `<b style="color:var(--amb)">FOMC decision ${bd.fomc_days_out===0?'today':'tomorrow'} (${esc(bd.next_fomc_date)})</b> — expect a volatile reaction window.`
          : `Next FOMC: ${esc(bd.next_fomc_date)} (${bd.fomc_days_out} days out).`)
      : 'No published FOMC date available.';
    moderate+=`<div class="panel edge amb" style="margin-bottom:12px">
      <div class="lbl" style="margin-bottom:4px">⚠️ Macro backdrop</div>
      <div class="m" style="line-height:1.6">
        VIX: ${bd.vix!=null?esc(String(bd.vix)):'—'} (${esc(bd.vix_regime||'unknown')} regime)<br>
        ${fomcBit}
      </div></div>`;
  }
  moderate+=(d.market_news&&d.market_news.length)
    ? d.market_news.map(n=>n.macro
        ?`<div style="border-left:2px solid var(--amb);padding-left:8px;margin-bottom:2px">${newsRow(n)}</div>`
        :newsRow(n)).join('')
    : '<div class="empty">No market-wide headlines available right now.</div>';
  mEl.innerHTML=`<h2>🟡 Moderate </h2>
    <div class="panel edge amb">${moderate}</div>`;

  // GENERAL — background context, nothing actionable on its own.
  gEl.innerHTML=`<h2>⚪ General <span class="sub">need-to-know, not act-on</span></h2>
    <div class="panel edge cyn"><div class="m">${esc(d.macro_note||'')}</div></div>`;
}

// ---------- portfolio manager (Research tab): LLM read across all the news + your real positions ----------
const PM_RATING_CLS={'STRONG BUY':'sbuy','BUY':'buy','HOLD':'hold','SELL':'sell','STRONG SELL':'ssell'};

async function loadPmgr(){
  const el=$('#pmgr');
  let d;
  try{ d=await (await fetch('/api/portfolio-manager')).json(); }
  catch(e){ el.innerHTML='<div class="empty">Portfolio Manager unavailable right now.</div>'; return; }
  if(!d.available){
    el.innerHTML=`<div class="empty">${esc(d.note||'Not set up yet.')}</div>`;
    return;
  }
  if(d.note && !(d.holdings&&d.holdings.length)){
    el.innerHTML=`<div class="empty">${esc(d.note)}</div>`;
    return;
  }
  let html='';
  if(d.overall){
    html+=`<div style="font-size:13px;line-height:1.6;margin-bottom:12px">${esc(d.overall)}</div>`;
  } else if(!d.llm_available){
    html+=``;
  }
  if(d.holdings && d.holdings.length){
    html+=d.holdings.map(h=>{
      const cls=PM_RATING_CLS[h.rating]||'hold';
      const sup=(h.support||[])[0], res=(h.resistance||[])[0];
      return `<div style="padding:9px 0;border-top:1px solid var(--line)">
        <div class="phead"><span class="ptk" style="font-size:12px">${esc(h.ticker)}</span>
          ${h.verdict?`<span class="badge ${({ADD:'buy',HOLD:'hold_',TRIM:'trim',SELL:'ssell'})[h.verdict]||'hold'}" title="XANTHUM engine: chart, insiders, options, news, Voices, analysts, debate, events">${esc(h.verdict)}</span>`:''}
          <span class="badge ${cls}" title="Chart only">${esc(h.rating||'HOLD')}</span>
          ${h.price!=null?`<span class="m" style="font-size:11px">${window.__CUR}${fmt(h.price)}</span>`:''}</div>
        ${h.headline?`<div class="m" style="margin-top:3px;font-size:11px">${esc(h.headline)}</div>`:''}
        ${(sup||res)?`<div class="m" style="margin-top:3px;font-size:11px">
          ${sup?`Support <b class="g">${window.__CUR}${fmt(sup.price)}</b> (${sup.dist_pct}%)`:''}
          ${sup&&res?' · ':''}
          ${res?`Resistance <b class="r">${window.__CUR}${fmt(res.price)}</b> (+${res.dist_pct}%)`:''}
        </div>`:''}
        ${h.take?`<div class="m" style="margin-top:4px;line-height:1.5">${esc(h.take)}</div>`:''}
        ${(h.evidence&&h.evidence.length)?`<details class="pmreason"><summary>Evidence (${h.evidence.length}) ▸</summary>
          <div class="pmreasonbody">${h.evidence.map(x=>`<div class="pmreasonline">${esc(x)}</div>`).join('')}</div></details>`:''}
        ${((h.keep&&h.keep.length)||(h.concern&&h.concern.length))?`
        <details class="pmreason">
          <summary>Why this rating ▸</summary>
          <div class="pmreasonbody">
            ${(h.keep||[]).map(k=>`<div class="pmreasonline g">+ ${esc(k)}</div>`).join('')}
            ${(h.concern||[]).map(c=>`<div class="pmreasonline r">− ${esc(c)}</div>`).join('')}
          </div>
        </details>`:''}
      </div>`;
    }).join('');
  }
  if(d.watch_for){
    html+=`<div class="panel edge amb" style="margin-top:12px;padding:9px 12px">
      <div class="lbl" style="margin-bottom:3px">👁 Watch for next</div>
      <div class="m">${esc(d.watch_for)}</div></div>`;
  }
  if(d.macro&&d.macro.length) html+=`<details class="pmreason" style="margin-top:10px"><summary>Macro next 7 days ▸</summary>
    <div class="pmreasonbody">${d.macro.map(x=>`<div class="pmreasonline">${esc(x)}</div>`).join('')}</div></details>`;
  html+=`<div class="m" style="margin-top:8px;font-size:11px">${esc(d.time||'')}</div>`;
  el.innerHTML=html||'<div class="empty">Nothing to report right now.</div>';
}

// ---------- case file (Research tab): one ticker, every past debate/signal/paper trade ----------
const CF_KIND_LABEL = {debate:'🤖 AI Debate (TradingAgents log)', signal:'⚡ Logged Signal', paper_trade:'📝 Paper Trade'};
// Same "one decisive line before any detail" fix as the live Research tab's
// EXECUTOR'S CALL banner (see executorVerdict() above), added here 2026-09-25
// after direct feedback on a case-file entry: "theres no point reading all
// the debate... still dk if its a buy or its a no buy". HOLD is reframed as
// "NO BUY" in plain language — same underlying rating, just phrased as the
// decisive answer it actually is (don't buy this right now) instead of a
// wishy-washy middle state. Doesn't change what gets stored, only how the
// existing rating is read out.
const CF_VERDICT_CLS = {'BUY':'g', 'BUY (moderate)':'g', 'HOLD':'m', 'SELL (moderate)':'r', 'SELL':'r'};
function cfVerdict(rating){
  const plain = plainRating(rating);
  const label = plain === 'HOLD' ? 'NO BUY' : plain;
  const cls = CF_VERDICT_CLS[plain] || 'm';
  return `<span class="badge ${cls}" style="font-weight:800;font-size:12px;padding:3px 9px">${esc(label)}</span>`;
}
// Full debate detail for a case-file entry — added 2026-09-25 per direct
// feedback: "see back the whole debate and everything not just a one
// sentence thing". `e.decision` is the risk manager's full final verdict
// (always available, from the persistent log). `e.bull_case`/`e.bear_case`/
// the 4 analyst reports are only present when casefile.py found a same-day
// or prior-day hit in debate_cache.json — older entries won't have them,
// since that raw text was never persisted long-term (see casefile.py's own
// comment on this). Shown honestly either way: the decision text always
// renders, the bull/bear/analyst sections only appear when real.
function cfFullDebateHTML(e){
  if(!e.decision && !e.bull_case && !e.bear_case) return '';
  let h = `<details style="margin-top:7px"><summary class="m" style="cursor:pointer;font-size:10.5px">See full debate ▾</summary><div style="margin-top:7px">`;
  if(e.decision) h += `<div class="dline judge"><div class="dwho">⚖️ RISK MANAGER — final verdict</div><div class="dtxt">${readableDebateText(e.decision)}</div></div>`;
  if(e.bull_case) h += `<details class="dline bull"><summary class="dwho">🐂 BULL RESEARCHER — full case</summary><div class="dtxt">${readableDebateText(e.bull_case)}</div></details>`;
  if(e.bear_case) h += `<details class="dline bear"><summary class="dwho">🐻 BEAR RESEARCHER — full case</summary><div class="dtxt">${readableDebateText(e.bear_case)}</div></details>`;
  if(e.market_report) h += `<details class="dline"><summary class="dwho">📊 Technical analyst report</summary><div class="dtxt">${readableDebateText(e.market_report)}</div></details>`;
  if(e.fundamentals_report) h += `<details class="dline"><summary class="dwho">📁 Fundamentals analyst report</summary><div class="dtxt">${readableDebateText(e.fundamentals_report)}</div></details>`;
  if(e.news_report) h += `<details class="dline"><summary class="dwho">📰 News analyst report</summary><div class="dtxt">${readableDebateText(e.news_report)}</div></details>`;
  if(e.sentiment_report) h += `<details class="dline"><summary class="dwho">💬 Sentiment analyst report</summary><div class="dtxt">${readableDebateText(e.sentiment_report)}</div></details>`;
  if(!e.bull_case && !e.bear_case) h += ``;
  h += `</div></details>`;
  return h;
}
function cfEntryHTML(e){
  const label = CF_KIND_LABEL[e.kind] || e.kind;
  let body = '';
  if(e.kind==='debate'){
    body = `<div style="margin-bottom:6px">${cfVerdict(e.rating)}</div>
    <div class="kv" style="font-size:11px">
      <span>Rating <b>${esc(plainRating(e.rating))}</b></span>
      ${e.pending?'<span class="badge hold">PENDING</span>':`
        <span>Return <b class="${e.raw_return>=0?'g':'r'}">${esc(e.raw_return??'—')}</b></span>
        <span>Alpha <b class="${e.alpha>=0?'g':'r'}">${esc(e.alpha??'—')}</b></span>`}
    </div>
    ${e.reflection?`<div class="m" style="margin-top:5px">${esc(e.reflection)}</div>`:''}
    ${cfFullDebateHTML(e)}`;
  } else if(e.kind==='signal'){
    body = `<div class="kv" style="font-size:11px">
      <span>Signal <b>${esc(e.signal||'—')}</b></span>
      ${e.conviction?`<span>Conviction <b>${e.conviction}/10</b></span>`:''}
    </div>
    <details style="margin-top:5px"><summary class="m" style="cursor:pointer;font-size:10px">Full card ▾</summary>
      <pre style="font-size:10.5px;white-space:pre-wrap;margin-top:5px">${esc(e.full_text||'')}</pre></details>`;
  } else if(e.kind==='paper_trade'){
    const pnlCls = e.pnl_dollar>0?'g':e.pnl_dollar<0?'r':'m';
    body = `<div class="kv" style="font-size:11px">
      <span>${e.status==='open'?'<span class="badge hold">OPEN</span>':'<span class="badge m">CLOSED</span>'}</span>
      <span>Entry <b>${window.__CUR}${fmt(e.entry_price)}</b></span><span>Qty <b>${fmt(e.qty)}</b></span>
      ${e.pnl_dollar!=null?`<span>P&amp;L <b class="${pnlCls}">${e.pnl_dollar>=0?'+':''}${window.__CUR}${fmt(e.pnl_dollar)}</b></span>`:''}
    </div>`;
  }
  return `<div style="padding:9px 0;border-top:1px solid var(--line)">
    <div style="display:flex;justify-content:space-between;gap:8px;align-items:baseline">
      <b style="font-size:11.5px">${label}</b><span class="m" style="font-size:10.5px">${esc((e.date||'').slice(0,16))}</span>
    </div>${body}</div>`;
}
// ---------- shared: language + light markdown ----------
function curLang(){ return localStorage.getItem('xanthum_lang')||'en'; }
// Renders the plain-text write-ups the LLM returns (numbered section
// headers, **bold**, "- " bullets) as readable HTML. Escapes first, so
// nothing the model writes can inject markup.
function mdLite(txt){
  if(!txt) return '';
  const lines=esc(txt).split(/\n/);
  let out='', inList=false;
  const inline=s=>s.replace(/\*\*(.+?)\*\*/g,'<b>$1</b>');
  for(let raw of lines){
    const l0=raw.trim();
    if(!l0){ if(inList){out+='</ul>';inList=false;} continue; }
    // Header detection runs on the text with **bold** markers stripped —
    // "2. **WINNERS & LOSERS**" was being mis-read as a bullet point.
    const bare=l0.replace(/\*\*/g,'').trim();
    // Test on the UNescaped form — esc() has already turned "&" into
    // "&amp;", which broke "WINNERS & LOSERS" (rendered as a bullet).
    const probe=bare.replace(/&amp;/g,'&').replace(/&#39;|&quot;/g,"'");
    const isHead=/^(?:#{1,4}\s*)?(?:\d+\.\s*)?([A-Z][A-Z &'’\/\-]{3,}|[一-鿿][^。，,.!?]{1,14})[:：]?$/.test(probe);
    if(isHead){
      if(inList){out+='</ul>';inList=false;}
      out+=`<div class="h">${bare.replace(/^#{1,4}\s*/,'').replace(/^\d+\.\s*/,'').replace(/[:：]$/,'')}</div>`;
      continue;
    }
    const l=l0;
    const hm=l.match(/^(?:#{1,4}\s*)?(?:\d+\.\s*)?([A-Z][A-Z &'’\/\-]{3,}|[一-鿿][^。，,.!?]{1,14})$/)
          || l.match(/^#{1,4}\s*(.+)$/)
          || l.match(/^\*\*(?:\d+\.\s*)?([^*]{2,40})\*\*[:：]?$/);
    if(hm){ if(inList){out+='</ul>';inList=false;} out+=`<div class="h">${inline(hm[1]||l)}</div>`; continue; }
    const hm2=l.match(/^\d+\.\s+([A-Z][A-Z &'’\/\-]{3,})\s*[—:\-]\s*(.*)$/);
    if(hm2){ if(inList){out+='</ul>';inList=false;} out+=`<div class="h">${hm2[1]}</div><p>${inline(hm2[2])}</p>`; continue; }
    const bm=l.match(/^(?:[-•*]|\d+[.)])\s+(.*)$/);
    if(bm){ if(!inList){out+='<ul>';inList=true;} out+=`<li>${inline(bm[1])}</li>`; continue; }
    if(inList){out+='</ul>';inList=false;}
    out+=`<p>${inline(l)}</p>`;
  }
  if(inList)out+='</ul>';
  return `<div class="mdlite">${out}</div>`;
}
const pct=(v,d=1)=>v==null?'—':`${v>=0?'+':''}${(v*100).toFixed(d)}%`;

// ---------- Scenarios ----------
let scnEvent=null, scnH='20', scnLast=null;
async function loadScenarioCatalog(){
  const nowBox=$('#scnNow');
  let d;
  try{ d=await (await fetch('/api/scenario/catalog')).json(); }
  catch(e){ nowBox.innerHTML='<div class="empty a">Could not reach the server.</div>'; return; }
  if(d.holdings && d.holdings.length && !$('#scnExtra').value) $('#scnExtra').value=d.holdings.join(', ');
  const ctx=d.context||{}, rd=ctx.readings||{};
  let h='';
  (ctx.recent||[]).forEach(r=>{
    const ev=(d.events||[]).find(e=>e.key===r.event)||{};
    h+=`<div class="scnlive" data-ev="${esc(r.event)}"><div class="k">● Just happened · ${r.days_ago}d ago</div>
      <div class="t">${esc(ev.emoji||'')} ${esc(r.detail)}</div><div class="d">Tap to see what usually happens next →</div></div>`;
  });
  if(rd.fed_last) h+=`<div class="scnread"><div class="k">Fed funds (upper)</div><div class="t">${esc(rd.fed_last.detail.split('→').pop().trim())}</div><div class="d">last move ${esc(rd.fed_last.date)} (${rd.fed_last.change_bp>0?'+':''}${rd.fed_last.change_bp}bp)</div></div>`;
  if(rd.cpi_last) h+=`<div class="scnread"><div class="k">Latest CPI</div><div class="t">${esc(rd.cpi_last.detail.replace(/^\w+ \d{4} CPI /,''))}</div><div class="d">${esc(rd.cpi_last.detail.split(' CPI')[0])} · released ${esc(rd.cpi_last.date)}</div></div>`;
  if(rd.vix!=null) h+=`<div class="scnread"><div class="k">VIX (fear gauge)</div><div class="t ${rd.vix>=30?'r':rd.vix>=20?'a':'g'}">${rd.vix}</div><div class="d">${rd.vix>=30?'panic territory':rd.vix>=20?'elevated':'calm'}</div></div>`;
  if(rd.oil!=null) h+=`<div class="scnread"><div class="k">Crude oil (WTI)</div><div class="t">${window.__CUR}${fmt(rd.oil)}</div><div class="d ${rd.oil_5d_pct>=0?'g':'r'}">${rd.oil_5d_pct>=0?'+':''}${rd.oil_5d_pct}% last 5 days</div></div>`;
  if(rd.fed_error) h+=`<div class="scnread"><div class="k">Fed / CPI data</div><div class="d a">${esc(rd.fed_error)}</div></div>`;
  nowBox.innerHTML=h||'<div class="empty">Nothing major in the last few weeks.</div>';
  $$('#scnNow .scnlive').forEach(el=>el.onclick=()=>runScenario(el.dataset.ev));

  $('#scnEvents').innerHTML=(d.events||[]).map(e=>
    `<span class="chip" data-ev="${esc(e.key)}" title="${esc(e.definition)}">${esc(e.emoji)} ${esc(e.label)}</span>`).join('');
  $$('#scnEvents .chip').forEach(c=>c.onclick=()=>runScenario(c.dataset.ev));
  $('#scnAskBtn').onclick=askScenario;
  $('#scnAsk').onkeydown=e=>{if(e.key==='Enter')askScenario();};
  // Open straight onto whatever just happened — that's the question anyone
  // opening this tab today is actually asking.
  // 2026-09-28: no auto-run (it spent an LLM call every time the tab opened) — click to run.
}
function scnExtra(){ return $('#scnExtra').value.split(/[,\s]+/).map(s=>s.trim().toUpperCase()).filter(Boolean).join(','); }
async function runScenario(ev){
  scnEvent=ev;
  $$('#scnEvents .chip').forEach(c=>c.classList.toggle('on',c.dataset.ev===ev));
  const box=$('#scnResult');
  box.innerHTML='<div class="panel"><div class="empty"><span class="spin"></span> starting…</div><div class="prog"><i style="width:8%"></i></div></div>';
  let r;
  try{ r=await (await fetch(`/api/scenario/run?event=${encodeURIComponent(ev)}&extra=${encodeURIComponent(scnExtra())}&lang=${curLang()}`,{method:'POST'})).json(); }
  catch(e){ box.innerHTML='<div class="empty a">Could not start the scenario.</div>'; return; }
  poll(r.id,st=>{
    box.innerHTML=`<div class="panel"><div class="empty"><span class="spin"></span> ${esc(st.status)}</div><div class="prog"><i style="width:${st.pct||10}%"></i></div></div>`;
  },res=>{
    if(!res||res.error){ box.innerHTML=`<div class="panel"><div class="empty a">${esc((res&&res.error)||'No result.')}</div></div>`; return; }
    scnLast=res; renderScenario(res);
  });
}
function renderScenario(res){
  $('#scnResult').innerHTML=scenarioHTML(res);
  $$('#scnResult .chip[data-h]').forEach(c=>c.onclick=()=>{scnH=c.dataset.h;renderScenario(scnLast);});
}
function scenarioHTML(res){
  const rows=res.rows||[];
  const spy=rows.find(r=>r.ticker==='SPY'), klci=rows.find(r=>r.ticker==='^KLSE');
  const kpi=(row,title)=>{
    const e=row&&row.h&&row.h['20']&&row.h['20'].event, n=row&&row.h&&row.h['20']&&row.h['20'].normal;
    if(!e) return '';
    const cls=e.median>=0?'g':'r';
    return `<div class="scnkpi"><div class="k">${esc(title)} · next 20 days</div><div class="v ${cls}">${pct(e.median)}</div>
      <div class="d">typical move · up <b>${Math.round(e.up_pct*100)}%</b> of the time${n?` (normally ${Math.round(n.up_pct*100)}%)`:''}</div></div>`;
  };
  // Best / worst 20-day movers across everything, for the headline strip.
  // Headline best/worst = broad assets & sectors only; single stocks are
  // noisier and already get their own "Your stocks" rows below.
  const ranked=rows.filter(r=>r.group!=='Your stocks'&&r.h['20']&&r.h['20'].event&&r.h['20'].event.n>=8)
    .sort((a,b)=>b.h['20'].event.median-a.h['20'].event.median);
  const best=ranked[0], worst=ranked[ranked.length-1];
  let h=`<div class="panel">
    <div class="scnhead"><span class="ttl">${esc(res.emoji||'')} ${esc(res.label)}</span>
      <span class="m">${res.n_instances} real past instances since ${esc((res.first||'').slice(0,4))} · most recent ${esc(res.latest.date)} (${esc(res.latest.detail||'')}) · ${res.latest_days_ago}d ago</span></div>
    <div class="scnkpis">${window.__MKT==='MY'?'':kpi(spy,'S&P 500')}${window.__MKT!=='MY'?'':kpi(klci,'Bursa KLCI')}
      ${best?`<div class="scnkpi"><div class="k">Usually does best</div><div class="v g">${esc(best.label)}</div><div class="d">${pct(best.h['20'].event.median)} typical 20-day move</div></div>`:''}
      ${worst?`<div class="scnkpi"><div class="k">Usually does worst</div><div class="v r">${esc(worst.label)}</div><div class="d">${pct(worst.h['20'].event.median)} typical 20-day move</div></div>`:''}
    </div>
    ${res.narrative?mdLite(res.narrative):'<div class="empty a">The write-up couldn\'t be generated (no LLM reachable) — the numbers below are still real.</div>'}
  </div>`;
  h+=`<div class="panel" style="margin-top:12px">
    <div class="scnrow" style="justify-content:space-between;margin-bottom:10px">
      <div class="lbl" style="margin:0">Every asset, measured</div>
      <div class="scnchips">${['1','5','20'].map(x=>`<span class="chip ${x===scnH?'on':''}" data-h="${x}">${x==='1'?'Next day':x==='5'?'Next week':'Next month (20d)'}</span>`).join('')}</div>
    </div>
    <div class="tblwrap"><table><thead><tr><th>Asset</th><th>Typical move</th><th></th><th>Went up</th><th>vs normal</th><th>Best / worst</th><th>Since latest</th></tr></thead><tbody>`;
  let grp=null;
  const maxAbs=Math.max(0.005,...rows.map(r=>Math.abs(((r.h[scnH]||{}).event||{}).median||0)));
  rows.forEach(r=>{
    const e=(r.h[scnH]||{}).event; if(!e) return;
    if(r.group!==grp){ grp=r.group; h+=`<tr class="scngroup"><td colspan="7">${esc(grp)}</td></tr>`; }
    const w=Math.min(50,Math.abs(e.median)/maxAbs*50);
    const bar=`<div class="hbar"><span class="mid"></span><i style="${e.median>=0?`left:50%;width:${w}%`:`right:50%;width:${w}%`};background:var(${e.median>=0?'--grn':'--red'})"></i></div>`;
    const vn=e.vs_normal_up_pp;
    const s=r.since_latest;
    h+=`<tr><td><b>${esc(r.label)}</b> <span class="m">${esc(r.ticker!==r.label?r.ticker:'')}</span></td>
      <td class="${e.median>=0?'g':'r'}"><b>${pct(e.median)}</b></td><td>${bar}</td>
      <td>${Math.round(e.up_pct*100)}% <span class="m">(n=${e.n}${e.n<8?' · small':''})</span></td>
      <td class="${vn==null?'m':vn>=0?'g':'r'}">${vn==null?'—':(vn>=0?'+':'')+vn+' pts'}</td>
      <td class="m">${pct(e.best,0)} / ${pct(e.worst,0)}</td>
      <td class="${s?(s.return>=0?'g':'r'):'m'}">${s?`${pct(s.return)} <span class="m">(${s.trading_days}d)</span>`:'—'}</td></tr>`;
  });
  h+=`</tbody></table></div>
    <div class="sub" style="margin-top:10px"><b>Typical move</b> = median across every past instance. <b>vs normal</b> = how much more (or less) often it went up than in any random stretch of the same length — this is the part that tells you whether the event actually matters. <b>Since latest</b> = what's actually happened since the most recent instance, so you can see whether this time is following history.</div>
  </div>`;
  h+=`<details class="panel" style="margin-top:12px"><summary class="m" style="cursor:pointer">Past instances used (${res.n_instances}) & honest limits ▾</summary>
    <div class="kv" style="margin-top:10px">${(res.recent_instances||[]).map(i=>`<span>${esc(i.date)} <b>${esc(i.detail||'')}</b></span>`).join('')}</div>
    <ul class="sub" style="margin-top:10px">${(res.caveats||[]).map(c=>`<li>${esc(c)}</li>`).join('')}<li>${esc(res.definition||'')}</li></ul>
  </details>`;
  return h;
}
let scnAskLast=null;
function renderAsk(res){
  const box=$('#scnResult');
  let h=`<div class="panel"><div class="scnhead"><span class="ttl">“${esc(res.question)}”</span>
    <span class="badge ${res.has_data?'buy':'hold'}">${res.has_data?'Backed by real history':'No historical data — reasoning only'}</span></div>
    <div style="margin-top:12px">${res.answer?mdLite(res.answer):'<div class="empty a">No LLM reachable to answer this.</div>'}</div></div>`;
  if(res.study && !res.study.error) h+=`<div style="margin-top:12px">${scenarioHTML(res.study)}</div>`;
  box.innerHTML=h;
  $$('#scnResult .chip[data-h]').forEach(c=>c.onclick=()=>{scnH=c.dataset.h;renderAsk(scnAskLast);});
}
async function askScenario(){
  const q=$('#scnAsk').value.trim(); if(!q) return;
  $$('#scnEvents .chip').forEach(c=>c.classList.remove('on'));
  const box=$('#scnResult');
  box.innerHTML='<div class="panel"><div class="empty"><span class="spin"></span> thinking…</div></div>';
  let r;
  try{ r=await (await fetch(`/api/scenario/ask?q=${encodeURIComponent(q)}&extra=${encodeURIComponent(scnExtra())}&lang=${curLang()}`,{method:'POST'})).json(); }
  catch(e){ box.innerHTML='<div class="empty a">Could not start.</div>'; return; }
  poll(r.id,st=>{
    box.innerHTML=`<div class="panel"><div class="empty"><span class="spin"></span> ${esc(st.status)}</div><div class="prog"><i style="width:${st.pct||10}%"></i></div></div>`;
  },res=>{
    if(!res||res.error){ box.innerHTML=`<div class="panel"><div class="empty a">${esc((res&&res.error)||'No result.')}</div></div>`; return; }
    scnAskLast=res; renderAsk(res);
  });
}

// You already hold it → SELL OFF / TRIM / HOLD / DCA with the maths.
function planHTML(p){
  if(!p) return '';
  if(p.error) return `<div class="panel"><div class="m a">${esc(p.error)}</div></div>`;
  const col={'SELL OFF':'r','TRIM':'a','DCA':'g'}[p.action]||'m';
  return `<div class="panel" style="margin-bottom:12px;border-color:rgba(255,255,255,.18)">
    <div class="lbl">You hold this · ${p.qty} sh @ $${p.avg_cost} · ${p.pnl_pct>=0?'+':''}${p.pnl_pct}% ($${p.pnl_dollar})</div>
    <div style="font-size:22px;font-weight:800" class="${col}">${esc(p.action)} <span class="m" style="font-size:13px">engine ${p.verdict} · score ${p.score>=0?'+':''}${p.score}</span></div>
    <div class="m" style="margin:4px 0 8px">${esc(p.why||'')}</div>
    <ol style="margin:0 0 8px 18px;line-height:1.7">${(p.steps||[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ol>
    ${p.new_avg_cost?`<div class="m">If fully filled: add ≈ ${window.__CUR}${fmt(p.total_add)} → avg cost <b>$${p.new_avg_cost}</b> · stop $${p.stop}</div>`:''}
    ${(p.risk||[]).map(x=>`<div class="a">${esc(x)}</div>`).join('')}
    <div style="font-size:12.5px;margin-top:6px">${(p.for||[]).map(x=>`<div class="g">▲ ${esc(x)}</div>`).join('')}${(p.against||[]).map(x=>`<div class="r">▼ ${esc(x)}</div>`).join('')}</div>
    </div>`;
}
// ---------- Adaptive holding engine (holding_engine.py) ----------
async function holdCheck(tk){
  const box=document.getElementById('pd-'+tk); if(!box) return;
  box.innerHTML='<div class="panel"><div class="empty"><span class="spin"></span> running every lens…</div></div>';
  let j; try{ j=await (await fetch('/api/holding/'+encodeURIComponent(tk),{method:'POST'})).json(); }catch(e){ box.innerHTML='<div class="empty a">Server unreachable.</div>'; return; }
  poll(j.id,st=>{},r=>{
    if(!r||r.error){ box.innerHTML=`<div class="empty a">${esc((r&&r.error)||'No result')}</div>`; return; }
    const col={ADD:'g',HOLD:'m',TRIM:'a',SELL:'r'}[r.verdict]||'m';
    const bar=v=>`<span style="display:inline-block;width:70px;height:6px;background:rgba(255,255,255,.08);position:relative;vertical-align:middle"><i style="position:absolute;top:0;height:6px;${v>=0?'left:35px':'right:35px'};width:${Math.abs(v)*35}px;background:${v>=0?'var(--grn)':'var(--red,#f66)'}"></i></span>`;
    box.innerHTML=`<div class="panel" style="margin-top:10px"><div class="lbl">Holding engine — every lens, learned weights</div>
      <div style="font-size:20px;font-weight:800" class="${col}">${esc(r.verdict)} <span class="m" style="font-size:13px">score ${r.score>=0?'+':''}${r.score} · trail $${r.trail} · 50-day $${r.sma50}</span></div>
      ${(r.risk||[]).map(x=>`<div class="a" style="margin:4px 0">${esc(x)}</div>`).join('')}
      <table style="width:100%;font-size:12.5px;margin-top:8px">${Object.entries(r.lenses||{}).map(([k,v])=>
        `<tr><td style="width:80px"><b>${esc(k)}</b></td><td style="width:80px">${bar(v.vote)}</td><td class="m" style="width:40px">×${v.weight}</td><td>${esc(v.why)}</td></tr>`).join('')}</table>
      </div>`;
  });
}
// ---------- Special setups (special_setups.py) ----------
document.addEventListener('click',async ev=>{
  if(ev.target.id!=='ssBtn') return;
  const box=$('#ssResult'); box.innerHTML='<span class="spin"></span> starting…';
  const j=await (await fetch('/api/special-setups?force=1',{method:'POST'})).json();
  poll(j.id,st=>{box.innerHTML='<span class="spin"></span> '+esc(st.status||'');},r=>{
    if(!r||r.error){box.innerHTML=`<span class="a">${esc((r&&r.error)||'failed')}</span>`;return;}
    const row=x=>`<div style="padding:6px 0;border-top:1px solid rgba(255,255,255,.07)"><span class="tk g" data-tk="${esc(x.ticker)}">${esc(x.ticker)}</span> <span style="color:var(--txt)">${esc(x.why)}</span></div>`;
    box.innerHTML=`<div class="lbl" style="margin-top:6px">🕵 Insider cluster buys (${r.insider_clusters.length})</div>`+
      (r.insider_clusters.length?r.insider_clusters.map(row).join(''):'<div>None in the last 30 days among the '+r.checked+' stocks checked.</div>')+
      `<div class="lbl" style="margin-top:10px">📈 Post-earnings drift (${r.earnings_drift.length})</div>`+
      (r.earnings_drift.length?r.earnings_drift.map(row).join(''):'<div>No strong beat currently holding its gap.</div>')+
      `<div style="font-size:11px;margin-top:8px">${esc(r.note)}</div>`;
    $$('#ssResult [data-tk]').forEach(el=>el.onclick=()=>openResearch(el.dataset.tk));
  });
});
// ---------- Post-mortems (post_mortem.py) ----------
async function loadPostMortems(){
  const box=$('#pmPanel'); if(!box) return;
  let d; try{ d=await (await fetch('/api/post-mortems')).json(); }catch(e){ box.innerHTML='<div class="m a">Could not load post-mortems.</div>'; return; }
  const pms=d.post_mortems||[], sc=d.scorecard||{}, rules=d.rules||[];
  const vlabel={missed_warning:'❌ a check warned — taken anyway',stop_too_tight:'❌ stop too tight',market_drop:'❌ whole market fell',
    event_gap:'❌ news/earnings gap',no_warning:'❌ nothing warned',clean_win:'✅ clean win',lucky_win:'✅ won despite a warning'};
  let h=`<div class="lbl">Why each trade won or lost · what the engine learned</div>`;
  h+=`<div class="tblwrap"><table style="font-size:12.5px"><thead><tr><th>Check</th><th>Warned</th><th>…then lost</th><th>Supported</th><th>…then won</th></tr></thead><tbody>${
    Object.entries(sc).filter(([k,v])=>v.warned||v.supported).map(([k,v])=>`<tr><td><b>${esc(k)}</b></td><td>${v.warned}</td><td class="${(v.warn_accuracy||0)>=65?'g':''}">${v.warn_accuracy==null?'—':v.warn_accuracy+'%'}</td><td>${v.supported}</td><td class="${(v.support_accuracy||0)>=60?'g':''}">${v.support_accuracy==null?'—':v.support_accuracy+'%'}</td></tr>`).join('')
  }</tbody></table></div>`;
  h+= rules.length ? `<div style="margin-top:8px">🧠 <b>Learned rules (enforced on every new signal + start-up test):</b>${rules.map(r=>`<div style="font-size:12.5px">· when <b>${esc(r.check)}</b> warns → cap at ${r.cap}/10 <span class="m">(${esc(r.evidence)})</span></div>`).join('')}</div>`
                   : `<div class="m" style="margin-top:8px">No rule learned yet — a check needs ≥5 warnings with ≥65% of them followed by losses.</div>`;
  h+=`<details style="margin-top:10px"><summary>Every closed trade (${pms.length})</summary>${pms.map(p=>{const o=p.outcome||{};
    return `<div style="padding:7px 0;border-top:1px solid rgba(255,255,255,.07)"><b>${esc(p.ticker)}</b> <span class="${o.win?'g':'r'}">${o.return_pct>=0?'+':''}${o.return_pct}%</span>
      <span class="m">${esc((p.entry_date||'').slice(0,10))} → ${esc((p.exit_date||'').slice(0,10))} · ${esc(o.close_reason||'')}</span> — ${esc(vlabel[p.verdict]||p.verdict)}
      <div class="m" style="font-size:12px">${esc(p.why)}</div>
      <div style="font-size:12px">${Object.entries(p.checks||{}).map(([k,[v,w]])=>`<span title="${esc(w)}" class="${(p.checks_right||[]).includes(k)?'g':(p.checks_wrong||[]).includes(k)?'r':'m'}">${esc(k)}${v>0?'+':v<0?'−':'0'}</span>`).join(' · ')}</div></div>`;}).join('')}</details>`;
  box.innerHTML=h;
}
// ---------- Track record (signal_ledger.py) ----------
function perfStatRow(label,st){
  if(!st||!st.n) return `<tr><td><b>${esc(label)}</b></td><td colspan="7" class="m">no graded signals yet</td></tr>`;
  const c=v=>v>0?'g':v<0?'r':'';
  return `<tr><td><b>${esc(label)}</b></td><td>${st.n}</td><td>${st.win_rate}%</td><td class="${c(st.avg_r)}">${st.avg_r>=0?'+':''}${st.avg_r}R</td>
    <td class="${c(st.total_r)}">${st.total_r>=0?'+':''}${st.total_r}R</td><td>${st.profit_factor??'—'}</td><td class="r">${st.max_drawdown_r}R</td>
    <td>${st.beat_spx_pct}% <span class="m">(S&P ${st.spx_avg_same_days_pct>=0?'+':''}${st.spx_avg_same_days_pct}%)</span></td></tr>`;
}
async function loadBerkshire(){
  const el=$('#bkBox'); if(!el) return;
  let d; try{ d=await (await fetch('/api/berkshire')).json(); }catch(e){ el.innerHTML=''; return; }
  const rec=d.record||{}, bv=rec.by_verdict||{}, pc=v=>v==null?'—':`<b class="${v>=0?'g':'r'}">${v>=0?'+':''}${v}%</b>`;
  let h=`<div class="lbl">🏛 AI Berkshire checklist (xbtlin/ai-berkshire) · ${rec.calls||0} calls · ${esc(rec.verdict||'')}</div><table><thead><tr><th>Verdict</th><th>Calls</th><th>20 days vs market</th><th>60 days</th><th>120 days</th></tr></thead><tbody>`+
    ['PASS','GREY','FAIL'].map(v=>{const b=bv[v]||{};return `<tr><td>${v}</td><td>${b.calls||0}</td><td>${pc(b.avg20)} <span class="m">n=${b.n20||0}</span></td><td>${pc(b.avg60)} <span class="m">n=${b.n60||0}</span></td><td>${pc(b.avg120)} <span class="m">n=${b.n120||0}</span></td></tr>`}).join('')+'</tbody></table>';
  const ev=(d.recent||[]).slice(-12).reverse();
  if(ev.length) h+=`<table style="margin-top:10px"><tbody>`+ev.map(e=>`<tr><td class="m">${esc((e.at||'').slice(0,10))}</td><td><b>${esc(e.ticker)}</b></td><td>${esc(e.verdict)}</td><td class="m">${esc(e.buy_zone||'')}</td><td>${esc(String(e.one_line||'').slice(0,140))}</td></tr>`).join('')+'</tbody></table>';
  el.innerHTML=h;
}
async function loadAltData(){
  const el=$('#altBox'); if(!el) return;
  let d; try{ d=await (await fetch('/api/alt-data')).json(); }catch(e){ el.innerHTML='<div class="empty">Unavailable.</div>'; return; }
  const rec=d.record||{}, pc=v=>v==null?'—':`<b class="${v>=0?'g':'r'}">${v>=0?'+':''}${v}%</b>`;
  let h=`<table><thead><tr><th>Source</th><th>Events</th><th>5 days vs S&amp;P</th><th>20 days vs S&amp;P</th><th>Beat S&amp;P</th><th>Verdict</th></tr></thead><tbody>`+
    Object.values(rec).map(r=>`<tr><td>${esc(r.label)}</td><td>${r.events}</td><td>${pc(r.avg_r5)} <span class="m">n=${r.n_r5}</span></td>
      <td>${pc(r.avg_r20)} <span class="m">n=${r.n_r20}${r.band_r20!=null?' ±'+r.band_r20:''}</span></td><td>${r.beat_r20==null?'—':r.beat_r20+'%'}</td>
      <td class="${r.verdict==='EDGE'?'g':r.verdict==='NEGATIVE'?'r':'m'}">${esc(r.verdict)}</td></tr>`).join('')+'</tbody></table>';
  const ev=(d.recent||[]).slice(0,15);
  if(ev.length) h+=`<table style="margin-top:12px"><tbody>`+ev.map(e=>`<tr><td class="m">${esc(e.date||'')}</td><td><b>${esc(e.ticker)}</b></td>
    <td class="m">${esc((rec[e.source]||{}).label||e.source)}</td><td>${esc(e.detail||'')}</td>
    <td>${e.r20!=null?pc(e.r20):e.r5!=null?pc(e.r5):''}</td></tr>`).join('')+'</tbody></table>';
  el.innerHTML=h;
}
async function loadAccuracy(){
  const box=$('#accBox'); if(!box) return;
  let d; try{ d=await (await fetch('/api/model-accuracy')).json(); }catch(e){ box.innerHTML='<div class="empty">Could not load.</div>'; return; }
  if(d.error||!d.rows){ box.innerHTML='<div class="empty">'+esc(d.error||'No records yet.')+'</div>'; return; }
  const pc=x=>x==null?'—':(x>0?'+':'')+x+'%', cl=x=>x==null?'':(x>=0?'g':'r');
  const tag=v=>v==='ahead of index'?'<span class="g">ahead of index</span>':v==='behind index'?'<span class="r">behind index</span>':'<span class="m">'+esc(v)+'</span>';
  const rows=d.rows.slice().sort((a,b)=>(b.n>=d.min_n)-(a.n>=d.min_n)||b.n-a.n);
  box.innerHTML=`<div class="m" style="margin-bottom:8px">${d.judged} of ${d.parts} parts have enough graded calls (${d.min_n}+) to judge. The rest are shown, but not trusted yet.</div>
  <div class="tblwrap"><table><thead><tr><th>Part</th><th>Graded</th><th>Right</th><th>Avg result</th><th>vs index</th><th>Read</th><th>Action</th></tr></thead><tbody>
  ${rows.map(r=>`<tr><td>${esc(r.part)}</td><td>${r.n}</td><td>${r.win_pct==null?'—':Math.round(r.win_pct)+'%'}</td><td class="${cl(r.avg_ret)}">${pc(r.avg_ret)}</td><td class="${cl(r.vs_index)}">${pc(r.vs_index)}</td><td>${tag(r.verdict)}</td><td>${r.action==='KEEP'?'<b class="g">KEEP</b>':r.action==='CUT OR FIX'?'<b class="r">CUT OR FIX</b>':'<span class="m">too early</span>'}</td></tr>`).join('')}</tbody></table></div>
  <div class="m" style="font-size:11.5px;margin-top:8px">${esc(d.note)}</div>`;
  const bt=d.backtests;
  if(bt&&bt.rows){ box.innerHTML+=`<h3 style="margin:18px 0 6px;font-size:13px">Backtests, re-run ${esc(bt.as_of)} (prices to ${esc(bt.data_to)})</h3>
  <div class="tblwrap"><table><thead><tr><th>Setup</th><th>Hold</th><th>Trades</th><th>Avg</th><th>Win</th><th>Edge vs avg stock</th><th>Result</th><th>Live</th></tr></thead><tbody>
  ${bt.rows.map(r=>`<tr><td>${esc(r.setup)}</td><td>${r.hold}d</td><td>${r.n}</td><td>${pc(r.avg)}</td><td>${r.win}%</td><td class="${cl(r.edge)}">${pc(r.edge)} <span class="m">(±${r.band})</span></td><td>${r.status==='PASS'?'<b class="g">PASS</b>':'<b class="r">FAIL</b>'}</td><td class="m">${esc(r.live)}</td></tr>`).join('')}</tbody></table></div>
  <div class="m" style="font-size:11.5px;margin-top:8px">${esc(bt.note)} A pass here is a tested base rate, not a live result.</div>`; }
}
async function loadPerf(fresh){
  loadAccuracy();
  loadStrategySearch();
  const box=$('#perfBox');
  $('#perfRefresh').onclick=()=>loadPerf(true);
  box.innerHTML='<div class="panel"><div class="empty"><span class="spin"></span> grading every signal against real prices…</div></div>';
  let d; try{ d=await (await fetch('/api/performance'+(fresh?'?fresh=1':''))).json(); }catch(e){ box.innerHTML='<div class="empty a">Could not load.</div>'; return; }
  const ch=d.chain||{};
  let h=`<div class="flagbox" style="margin:0 0 12px;${ch.ok?'color:var(--grn);border-color:rgba(34,211,168,.3);background:rgba(34,211,168,.06)':''}">
    ${ch.ok?`🔒 Ledger verified — ${ch.entries} signals, hash chain intact (head ${esc((ch.head||'').slice(0,12))}…)`:`⛔ LEDGER BROKEN at entry ${ch.broken_at}: ${esc(ch.reason||'')}`}</div>`;
  const pp=d.paper||{}, pr=(x)=>x&&x.n?`${x.n} closed · <b>${x.win_rate}%</b> win · avg <b class="${x.avg_ret_pct>=0?'g':'r'}">${x.avg_ret_pct>=0?'+':''}${x.avg_ret_pct}%</b>/trade · profit factor ${x.profit_factor??'—'}`:'0 closed yet';
  h+=`<div class="panel" style="margin-bottom:12px;border-color:rgba(99,102,241,.5)"><div class="lbl">Current engine · v2 — rules adopted ${esc(d.engine_v2_start||'')}</div>
    <div style="font-size:14px;margin:4px 0"><b>${d.live_issued||0}</b> live signals issued since then (${(d.live&&d.live.n)||0} graded so far, ${d.open||0} still open). Paper trades opened since then: ${pr(pp.v2)}.</div>
    <div class="m" style="font-size:12px">The record below the line is the <b>retired v1 engine</b>: it is shown for honesty, it is not a forecast of v2. A record only means something after 50+ closed trades — v2 is still building it. Nothing here is edited or hidden; the ledger is hash-chained.</div></div>`;
  h+=`<div class="panel"><div class="tblwrap"><table><thead><tr><th></th><th>Signals</th><th>Win rate</th><th>Avg per trade</th><th>Total</th><th>Profit factor</th><th>Worst drawdown</th><th>Beat S&P same days</th></tr></thead><tbody>
    ${perfStatRow('Engine v2 — live (locked when issued)',d.live)}${perfStatRow('Engine v1 — RETIRED (old signal log, backfilled)',d.backfilled)}
    ${perfStatRow('8-10 conviction',(d.by_conviction||{})['8-10'])}${perfStatRow('6-7 conviction',(d.by_conviction||{})['6-7'])}${perfStatRow('≤5 conviction',(d.by_conviction||{})['≤5'])}
    </tbody></table></div><div class="m" style="font-size:12px;margin-top:8px">Paper trades (real, closed only) — v1 period: ${pr(pp.v1)} · v2 period: ${pr(pp.v2)} · all: ${pr(pp.all)}</div><div class="m" style="font-size:11.5px;margin-top:6px">${esc(d.method||'')} · ${d.open||0} still open · graded ${esc(d.generated||'')}. "R" = multiples of the risk to the stop (+1R = made what you risked).</div></div>`;
  h+=`<div class="panel" style="margin-top:12px"><div class="lbl">Latest signals</div><div class="tblwrap"><table style="font-size:12.5px"><thead><tr><th>When</th><th>Stock</th><th>Call</th><th>Conv</th><th>Entry/Stop/T1</th><th>Result</th></tr></thead><tbody>${
    (d.recent||[]).map(r=>{const g=r.grade||{};return `<tr><td>${esc((r.ts||'').slice(0,16).replace('T',' '))}${r.kind==='backfilled'?' <span class="m">(backfilled)</span>':''}</td><td><b>${esc(r.ticker)}</b></td><td>${esc(r.signal)}</td><td>${r.conviction??''}</td>
      <td>$${r.entry??'?'} / $${r.stop??'?'} / $${r.target_1??'?'}</td>
      <td>${g.status==='closed'?`<span class="${g.r>0?'g':'r'}">${g.r>=0?'+':''}${g.r}R (${g.ret_pct>=0?'+':''}${g.ret_pct}%)</span> <span class="m">${esc(g.reason)} · ${g.days}d</span>`:g.status==='open'?`<span class="m">open ${g.r>=0?'+':''}${g.r}R</span>`:'<span class="m">pending</span>'}</td></tr>`;}).join('')
  }</tbody></table></div></div>`;
  box.innerHTML=h;
  try{
    const w=await (await fetch('/api/walkforward')).json();
    if(w&&w.live_rules_oos){
      const r=(x)=>x&&x.n?`${x.win}% win · <b class="${(x.avg_ret_pct??x.exp_r)>0?'g':'r'}">${x.avg_ret_pct!=null?((x.avg_ret_pct>=0?'+':'−')+'$'+Math.abs(x.avg_ret_pct*10).toFixed(2)+' per $1,000 traded'):((x.exp_r>=0?'+':'')+x.exp_r+'R/trade')}</b> · ${x.n} trades`:'—';
      h+=`<div class="panel" style="margin-top:12px"><div class="lbl">2-year walk-forward test of the scan rules (${esc(w.period)}, ${w.stocks} stocks)</div>
        <table style="font-size:13px"><tr><td>Old rules</td><td>${r(w.live_rules_oos)}</td></tr>
        <tr><td>Walk-forward tuned (never fitted on the period it's scored on)</td><td>${r(w.walkforward_oos)}</td></tr>
        <tr><td>Best settings, full 2 years</td><td>${r((w.best_full_period||[])[0])}</td></tr>
        <tr><td>S&amp;P 500 buy &amp; hold</td><td>${w.spy_buy_hold_pct>=0?'+':''}${w.spy_buy_hold_pct}% over the period</td></tr></table>
        <div style="margin-top:6px">${w.decision?`${w.decision.adopted?'✅':'⏸'} ${esc(w.decision.reason)} · live settings: <code>${esc(JSON.stringify(w.decision.params))}</code>`:''}</div>
        <div class="m" style="font-size:11px;margin-top:4px">${esc(w.method||'')}. Re-tested automatically every month.</div></div>`;
      box.innerHTML=h;
    }
  }catch(e){}
  try{
    const s=await (await fetch('/api/strategy-hunt')).json();
    if(s&&s.combos_tested){
      const r=(x)=>x&&x.n?`${x.win}% win · <b class="${x.avg_ret_pct>0?'g':'r'}">${x.avg_ret_pct>=0?'+':'−'}$${Math.abs(x.avg_ret_pct*10).toFixed(2)} per $1,000 traded</b> (${x.avg_ret_pct>=0?'+':''}${x.avg_ret_pct}%) · ${x.n} trades`:'none qualified';
      const w70=(s.walkforward_win70||{}).oos, bx=(s.walkforward_best_expectancy||{}).oos;
      const rows=(s.best_per_strategy_in_sample||[]).map(x=>`<tr><td>${esc(x.params.strategy)}</td><td class="m">stop ${x.params.stop_mult}× · target ${x.params.target_r}R · ${x.params.hold}d</td><td>${r(x)}</td></tr>`).join('');
      h+=`<div class="panel" style="margin-top:12px"><div class="lbl">Strategy hunt — ${s.combos_tested} technical setups tested (${esc(s.period)}, ${s.stocks} stocks)</div>
        <table style="font-size:13px"><tr><td>Goal: ≥${s.win_goal}% win AND profitable, out-of-sample</td><td>${w70&&w70.n?r(w70):'<b class="r">Nothing qualified</b>'}</td></tr>
        <tr><td>Best honest result (walk-forward, picked on expectancy)</td><td>${r(bx)}</td></tr></table>
        <div class="m" style="font-size:12px;margin:6px 0"><b>By stock type</b> (walk-forward, out-of-sample):</div>
        <div class="tblwrap"><table style="font-size:12.5px"><thead><tr><th>Type</th><th>Stocks</th><th>Best profitable pick</th><th>Best pick that kept ≥70% win in training</th></tr></thead><tbody>${Object.entries(s.segments||{}).map(([k,v])=>`<tr><td><b>${esc(k.replace(/_/g,' '))}</b></td><td>${v.stocks}</td><td>${r((v.walkforward_best_expectancy||{}).oos)}</td><td>${r((v.walkforward_win70||{}).oos)}</td></tr>`).join('')}</tbody></table></div>
        
        <div class="tblwrap"><table style="font-size:12.5px"><tbody>${rows}</tbody></table></div>
        <div class="m" style="font-size:11px;margin-top:4px">${esc(s.method||'')}. Re-run automatically every month; it never changes live rules by itself. Not financial advice.</div></div>`;
      box.innerHTML=h;
    }
  }catch(e){}
}
// ---------- Portfolio risk (portfolio_risk.py) ----------
async function loadRisk(){
  const box=$('#riskBox');
  box.innerHTML='<div class="panel"><div class="empty"><span class="spin"></span> measuring your portfolio…</div></div>';
  let j; try{ j=await (await fetch('/api/portfolio-risk',{method:'POST'})).json(); }catch(e){ box.innerHTML='<div class="empty a">Server unreachable.</div>'; return; }
  poll(j.id,st=>{},r=>{
    if(!r||r.error){ box.innerHTML=`<div class="panel"><div class="empty a">${esc((r&&r.error)||'No result')}</div></div>`; return; }
    const $$f=v=>(v>=0?'+':'')+'$'+fmt(Math.abs(v)).replace(/^/, v<0?'−':'');
    let h='';
    h+=(r.flags||[]).length?`<div class="flagbox" style="margin:0 0 12px">${r.flags.map(f=>`<div>⚠ ${esc(f)}</div>`).join('')}</div>`
                           :`<div class="flagbox" style="margin:0 0 12px;color:var(--grn);border-color:rgba(34,211,168,.3);background:rgba(34,211,168,.06)">No concentration or correlation warnings.</div>`;
    h+=`<div class="scnrow" style="gap:12px;flex-wrap:wrap;margin-bottom:12px">
      <div class="scnread"><div class="k">Portfolio value</div><div class="t">${window.__CUR}${fmt(r.total_value)}</div></div>
      <div class="scnread"><div class="k">Volatility (yearly)</div><div class="t">${r.volatility_pct??'—'}%</div><div class="d">S&P is usually ~15–20%</div></div>
      <div class="scnread"><div class="k">1-day 95% VaR</div><div class="t r">${window.__CUR}${fmt(r.var95_1d||0)}</div><div class="d">a loss this big ~1 day in 20</div></div>
      <div class="scnread"><div class="k">$ at risk to exit lines</div><div class="t r">${window.__CUR}${fmt(Math.abs(r.dollars_at_risk_to_exit_lines||0))}</div><div class="d">if every holding hits its exit line</div></div>
      <div class="scnread"><div class="k">Avg correlation</div><div class="t">${r.avg_correlation??'—'}</div><div class="d">0 = independent · 1 = one bet</div></div></div>`;
    h+=`<div class="panel"><div class="lbl">Stress tests</div><table style="font-size:13px">${(r.stress||[]).map(x=>`<tr><td>${esc(x.name)}</td><td class="r" style="text-align:right"><b>${x.loss<0?'−':''}${window.__CUR}${fmt(Math.abs(x.loss))}</b></td><td class="r">${x.pct}%</td></tr>`).join('')}</table></div>`;
    h+=`<div class="panel" style="margin-top:12px"><div class="lbl">Positions</div><div class="tblwrap"><table style="font-size:12.5px"><thead><tr><th>Stock</th><th>Value</th><th>Weight</th><th>Sector</th><th>Beta (S&P)</th><th>Exit line</th><th>Loss to exit</th></tr></thead><tbody>${
      (r.positions||[]).map(p=>`<tr><td><b>${esc(p.ticker)}</b></td><td>${window.__CUR}${fmt(p.value)}</td><td class="${p.weight>20?'a':''}">${p.weight}%</td><td>${esc(p.sector)}</td><td>${p.beta_spy??p.beta??'—'}</td><td>${p.exit_line?'$'+p.exit_line:'—'}</td><td class="r">${p.loss_to_exit!=null?'−$'+fmt(Math.abs(p.loss_to_exit)):'—'}</td></tr>`).join('')
    }</tbody></table></div>
    <div class="m" style="margin-top:6px">Sectors: ${Object.entries(r.sectors||{}).map(([k,v])=>`${esc(k)} ${v}%`).join(' · ')}</div>
    ${(r.correlated_pairs||[]).length?`<div class="m">Move together: ${r.correlated_pairs.map(p=>`${esc(p.a)}–${esc(p.b)} ${p.corr}`).join(' · ')}</div>`:''}
    <div class="m" style="font-size:11px;margin-top:6px">${esc(r.note||'')}</div></div>`;
    box.innerHTML=h;
  });
}
// ---------- Notable Voices ----------
async function loadVoices(){
  let d;
  try{ d=await (await fetch('/api/voices')).json(); }
  catch(e){ $('#nvResult').innerHTML='<div class="empty a">Could not reach the server.</div>'; return; }
  renderVoicePeople(d.voices||[]);
  const bx=d.x_budget;
  $('#nvStatus').innerHTML = d.x_source==='X API'
    ? `<div class="flagbox" style="color:var(--grn);border-color:rgba(34,211,168,.3);background:rgba(34,211,168,.06);margin:0 0 12px">● Live X is ON — official X API. Only market-related posts from the handles below are read (people without a handle are covered by news).
       ${bx?`Today: <b>RM${bx.spent_myr.toFixed(2)}</b> of RM${bx.budget_myr.toFixed(2)} daily limit used (${bx.posts} posts read, ~${bx.left_posts} left).`:''}</div>`
    : d.x_enabled
    ? `<div class="flagbox" style="color:var(--grn);border-color:rgba(34,211,168,.3);background:rgba(34,211,168,.06);margin:0 0 12px">● Live X search is ON — through xAI's official API; only posts with a real, cited x.com link are shown.</div>`
    : `<div class="flagbox" style="margin:0 0 12px">News mode — every person is tracked through live news coverage (this is also how Trump's Truth Social posts get picked up, since Truth Social has no API). To add live X posts, put your X API <b>X_BEARER_TOKEN</b> in .env and restart.</div>`;
  $('#nvAddBtn').onclick=async()=>{
    const h=$('#nvAdd').value.trim(); if(!h) return;
    const isHandle=/^@?[A-Za-z0-9_]{1,15}$/.test(h) && !/\s/.test(h);
    const q=isHandle?`handle=${encodeURIComponent(h.replace(/^@/,''))}`:`name=${encodeURIComponent(h)}`;
    const r=await (await fetch('/api/voices/watchlist?'+q,{method:'POST'})).json();
    if(r.error){ alert(r.error); return; }
    $('#nvAdd').value=''; renderVoicePeople(r.voices||[]);
  };
  $('#nvAdd').onkeydown=e=>{if(e.key==='Enter')$('#nvAddBtn').click();};
  $('#nvRunBtn').onclick=()=>scanVoices(true);
  // Show the cached scan instantly only if it's fresh; an old one (found in
  // live testing showing yesterday's prices) triggers a real rescan.
  const age=d.cached&&d.cached.generated?Date.now()-new Date(d.cached.generated).getTime():Infinity;
  // 2026-09-28: never auto-scan — only when you click Scan now.
  if(d.cached) renderVoices(d.cached);
  else $('#nvResult').innerHTML='<div class="panel"><div class="empty">Click <b>Scan now</b> to read the voices and build today\'s buy list.</div></div>';
}
function renderVoicePeople(v){
  $('#nvPeople').innerHTML=v.map(p=>`<span class="chip" title="${esc(p.note||'')}">${esc(p.name)}${p.handle?` <span class="m">@${esc(p.handle)}</span>`:''}<span class="x" data-rm="${esc(p.name)}" title="Stop watching">×</span></span>`).join('');
  $$('#nvPeople [data-rm]').forEach(x=>x.onclick=async ev=>{
    ev.stopPropagation();
    const r=await (await fetch('/api/voices/watchlist?remove='+encodeURIComponent(x.dataset.rm),{method:'POST'})).json();
    renderVoicePeople(r.voices||[]);
  });
}
async function scanVoices(force){
  const box=$('#nvResult');
  box.innerHTML='<div class="panel"><div class="empty"><span class="spin"></span> starting…</div></div>';
  let r;
  try{ r=await (await fetch(`/api/voices/scan?days=${$('#nvWindow').value}&lang=${curLang()}&force=${force?1:0}`,{method:'POST'})).json(); }
  catch(e){ box.innerHTML='<div class="empty a">Could not start the scan.</div>'; return; }
  poll(r.id,st=>{
    box.innerHTML=`<div class="panel"><div class="empty"><span class="spin"></span> ${esc(st.status)}</div><div class="prog"><i style="width:${st.pct||10}%"></i></div></div>`;
  },res=>{
    if(!res||res.error){ box.innerHTML=`<div class="panel"><div class="empty a">${esc((res&&res.error)||'No result.')}</div></div>`; return; }
    renderVoices(res);
  });
}
function timeAgo(iso){
  if(!iso) return '';
  const s=(Date.now()-new Date(iso).getTime())/1000;
  if(isNaN(s)) return iso;
  if(s<3600) return Math.max(1,Math.round(s/60))+'m ago';
  if(s<86400) return Math.round(s/3600)+'h ago';
  return Math.round(s/86400)+'d ago';
}
function tkChip(t){
  const cls=t.stance==='bullish'?'g':t.stance==='bearish'?'r':'m';
  const arrow=t.stance==='bullish'?'▲':t.stance==='bearish'?'▼':'•';
  const mv=t.chg_pct!=null?` <span class="${t.chg_pct>=0?'g':'r'}" style="font-weight:600">${t.chg_pct>=0?'+':''}${t.chg_pct}% today</span>`:'';
  return `<span class="tk ${cls}" data-tk="${esc(t.symbol)}" title="Open in Research">${arrow} ${esc(t.symbol)}${mv}</span>`;
}
function renderVoices(res){
  const zh=curLang()==='zh';
  const feed=res.feed||[];
  let h='';
  if((res.top_tickers||[]).length){
    h+=`<div class="panel" style="margin-bottom:12px"><div class="lbl">Most-mentioned right now</div><div class="scnchips">`+
      res.top_tickers.map(t=>{
        const net=t.bullish-t.bearish;
        return `<span class="tk ${net>0?'g':net<0?'r':'m'}" data-tk="${esc(t.symbol)}" style="font-size:12px;padding:6px 10px">${esc(t.symbol)} · ${t.mentions}×${t.chg_pct!=null?` · <span class="${t.chg_pct>=0?'g':'r'}">${t.chg_pct>=0?'+':''}${t.chg_pct}%</span>`:''} <span class="m" style="font-weight:500">${esc((t.people||[]).join(', '))}</span></span>`;
      }).join('')+`</div></div>`;
  }
  if(!feed.length) h+='<div class="panel"><div class="empty">Nothing market-moving from these people in this window.</div></div>';
  feed.forEach(it=>{
    const title=(zh&&it.title_zh)||it.title, why=(zh&&it.why_zh)||it.why;
    const act={bought:'🟢 BOUGHT',sold:'🔴 SOLD',said:'💬 SAID',policy:'🏛 POLICY'}[it.action]||'';
    h+=`<div class="vcard">
      <div class="scnrow" style="justify-content:space-between">
        <span><span class="who">${esc(it.person)}</span> ${act?`<span class="badge hold" style="margin-left:6px">${act}</span>`:''}
          <span class="m" style="margin-left:6px">${it.source_type==='x'?'𝕏 post':'📰 '+esc(it.publisher||'news')}</span></span>
        <span class="when">${esc(timeAgo(it.date))}</span>
      </div>
      <div class="quote"><a href="${esc(it.url)}" target="_blank" rel="noopener" style="color:var(--txt);text-decoration:none">${esc(title)} ↗</a>
        ${it.quote?`<div class="m" style="margin-top:4px">“${esc(it.quote)}”</div>`:''}</div>
      ${why?`<div class="sub" style="margin-top:6px">→ ${esc(why)}</div>`:''}
      ${(it.tickers||[]).length?`<div class="tks">${it.tickers.map(tkChip).join('')}</div>`:''}
    </div>`;
  });
  h+=`<div class="sub" style="margin-top:8px">${esc(res.note||'')} · updated ${esc(timeAgo(res.generated))}${res.cached?' (cached)':''} · ${res.dropped_irrelevant||0} off-topic stories filtered out. Stance is how the headline reads for the stock, not a buy/sell call.</div>`;
  $('#nvResult').innerHTML=`<div class="nvgrid"><div>${h}</div><div>${renderBrief(res.brief, res.generated)}</div></div>`;
  $$('#nvResult [data-tk]').forEach(el=>el.onclick=()=>openResearch(el.dataset.tk));
}
// Today's Buy List (daily_brief.py): voices → prediction model → chart gate.
function renderBrief(b, gen){
  if(!b) return `<div class="panel nvbrief"><div class="lbl">Today's Buy List</div><div class="empty">Click <b>Scan now</b> to build it.</div></div>`;
  if(b.error) return `<div class="panel nvbrief"><div class="lbl">Today's Buy List</div><div class="empty a">${esc(b.error)}</div></div>`;
  const row=(r,cls)=>`<div class="nvb ${cls}">
    <div class="nvbh"><span class="tk ${cls==='buy'?'g':cls==='avoid'?'r':'m'}" data-tk="${esc(r.symbol)}">${esc(r.symbol)}</span>
      <b>${esc(r.verdict)}</b><span class="m"> · ${esc(r.verdict_why)}</span></div>
    ${cls==='buy'?`<div class="m" style="margin:4px 0">Buy zone <b>${esc(r.buy_zone)}</b> · stop <b>$${r.stop}</b>${r.size?`<br>Size: <b>${esc(r.size)}</b>`:''}</div>`:''}
    <div class="m" style="font-size:12px">${esc(r.chart)}</div>
    <ul>${(r.reasons||[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul></div>`;
  let h=`<div class="panel nvbrief"><div class="lbl">Today's Buy List <span class="m">· ${esc(timeAgo(b.generated||gen))}</span></div>`;
  if((b.scenario_live||[]).length) h+=`<div class="m" style="margin-bottom:8px">${b.scenario_live.map(esc).join('<br>')}</div>`;
  const rd=b.readings||{};
  if(rd.vix!=null) h+=`<div class="m" style="margin-bottom:8px">VIX ${rd.vix}${rd.oil_5d_pct!=null?` · oil 5-day ${rd.oil_5d_pct>=0?'+':''}${rd.oil_5d_pct}%`:''}</div>`;
  h+= (b.buys||[]).length ? b.buys.map(r=>row(r,'buy')).join('')
      : `<div class="empty" style="padding:10px 0">No clean BUY today.</div>`;
  if((b.watch||[]).length) h+=`<div class="lbl" style="margin-top:12px">Watch — good story, wrong moment</div>`+b.watch.map(r=>row(r,'watch')).join('');
  if((b.avoid||[]).length) h+=`<details style="margin-top:10px"><summary class="m">Avoid (${b.avoid.length})</summary>${b.avoid.map(r=>row(r,'avoid')).join('')}</details>`;
  const tr=b.track_record||{};
  h+=`<div class="lbl" style="margin-top:12px">How this list has actually done</div>`+
     (tr.d5||tr.d20 ? `<div class="m">${tr.d5?`After 5 days: <b>${tr.d5.win_pct}%</b> up, avg ${tr.d5.avg_pct>=0?'+':''}${tr.d5.avg_pct}% (${tr.d5.n} picks)`:''}${tr.d20?`<br>After 20 days: <b>${tr.d20.win_pct}%</b> up, avg ${tr.d20.avg_pct>=0?'+':''}${tr.d20.avg_pct}% (${tr.d20.n} picks)`:''}</div>`
      : ``);
  const pwk=Object.entries(b.person_weights||{});
  if(pwk.length) h+=`<div class="m" style="font-size:12px">Weighting: ${pwk.map(([k,v])=>`${esc(k)} ×${v}`).join(' · ')}</div>`;
  h+=`<div class="m" style="font-size:11px;margin-top:10px">${esc(b.note||'')}</div></div>`;
  return h;
}
// Jump to Research with the ticker pre-filled. Deliberately doesn't
// auto-run: a full debate takes minutes and costs LLM calls, so one stray
// click on a chip shouldn't kick one off — Analyse / Deep Dive are one
// more click away.
function openResearch(tk){
  $('.navtab[data-page="research"]').click();
  const inp=$('#rTicker');
  if(inp){ inp.value=tk; inp.focus(); window.scrollTo({top:0,behavior:'smooth'});
    const m=$('#rMeta'); if(m) m.innerHTML=`<b>${esc(tk)}</b> ready — hit <b>Analyse</b> for the full debate or <b>Deep Dive</b> for the report.`; }
}

async function loadCasefile(ticker){
  const el=$('#cfResult');
  el.innerHTML='<div class="empty"><span class="spin"></span> loading…</div>';
  let d;
  try{ d=await (await fetch('/api/casefile/'+encodeURIComponent(ticker))).json(); }
  catch(e){ el.innerHTML='<div class="empty a">Could not load case file.</div>'; return; }
  if(d.empty){
    el.innerHTML=`<div class="empty">No history yet for ${esc(d.ticker)} — nothing logged from a debate, scan, or paper trade so far.</div>`;
    return;
  }
  const c=d.counts||{};
  el.innerHTML=`<div class="panel edge vio">
    <div class="lbl" style="margin-bottom:8px">${esc(d.ticker)} <span class="m" style="text-transform:none;letter-spacing:0">
      · ${c.debates||0} debate${c.debates===1?'':'s'} · ${c.signals||0} logged signal${c.signals===1?'':'s'} · ${c.paper_trades||0} paper trade${c.paper_trades===1?'':'s'}</span></div>
    ${d.timeline.map(cfEntryHTML).join('')}
  </div>`;
}
$('#cfBtn').onclick=()=>{
  const tk=$('#cfTicker').value.trim().toUpperCase();
  if(tk)loadCasefile(tk);
};

// ---------- track record (Research tab): TradingAgents' own decision log ----------

// ---------- pre-earnings watch (Research tab): mid-cap Bursa volume-anomaly watch, added 2026-09-18 ----------
$('#peSaveBtn').onclick=async()=>{
  const ticker=$('#peTicker').value.trim().toUpperCase();
  const date=$('#peDate').value;
  const quarter=$('#peQuarter').value.trim();
  const meta=$('#peMeta');
  if(!ticker||!date){ meta.textContent='Ticker and date are both required.'; return; }
  meta.textContent='Saving…';
  try{
    const r=await (await fetch('/api/bursa-earnings/set',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({ticker,earnings_date:date,quarter})})).json();
    if(r.ok){
      meta.textContent=`Saved: ${r.ticker} → ${r.earnings_date}${r.quarter?' ('+r.quarter+')':''}`;
      $('#peTicker').value=''; $('#peDate').value=''; $('#peQuarter').value='';
    } else {
      meta.textContent='Could not save: '+(r.error||'unknown error');
    }
  } catch(e){ meta.textContent='Could not save (network error).'; }
};
function renderBwTrack(tr){
  const box=$('#bwTrack'), status=$('#bwTrackStatus');
  if(!tr || tr.n===0){
    status.textContent='';
    box.innerHTML=`<div class="empty">${esc((tr&&tr.note)||'No fires have resolved yet — nothing to measure.')}</div>`;
    return;
  }
  const pct=(tr.win_rate*100).toFixed(1);
  status.textContent=tr.reliable ? '· enough samples to mean something' : '· still building — not enough samples yet';
  const fmtBucket=(b,label)=>!b?'' : `<div class="kv" style="margin-bottom:4px"><span>${label} (n=${b.n})</span><b>${(b.win_rate*100).toFixed(1)}% win · ${b.avg_return_pct}% avg</b></div>`;
  box.innerHTML=`
    <div class="kv" style="margin-bottom:6px"><span>Resolved trades</span><b>${tr.n}</b></div>
    <div class="kv" style="margin-bottom:6px"><span>Real win rate</span><b>${pct}%</b></div>
    <div class="kv" style="margin-bottom:6px"><span>Avg return per trade</span><b>${tr.avg_return_pct}%</b></div>
    ${(tr.psychology_confirmed||tr.psychology_not_confirmed) ? `<div class="lbl" style="margin-top:10px;margin-bottom:6px">Split by human-psychology confirmation (not yet enough samples to trust either side alone)</div>
      ${fmtBucket(tr.psychology_confirmed,'Psychology confirmed')}
      ${fmtBucket(tr.psychology_not_confirmed,'Psychology did not confirm')}` : ''}
    ${tr.note ? `<div class="m" style="margin-top:8px">${esc(tr.note)}</div>` : ''}
  `;
}
function bwStockCard(r){
  const nameLine=`<b>${esc(r.company_name||r.ticker)}</b> <span class="m">(${esc(r.ticker)})</span>`
    +(r.chart_url ? ` <a href="${esc(r.chart_url)}" target="_blank" rel="noopener" class="m" style="text-decoration:underline">chart ↗</a>` : '');
  const earnLine=r.earnings_date
    ? `Financial report (earnings): <b>${esc(r.earnings_date)}</b>`
      +(r.days_to_earnings!=null ? ` — ${r.days_to_earnings>=0?r.days_to_earnings+' days away':Math.abs(r.days_to_earnings)+' days ago'}` : '')
      +` <span class="m">(source: ${esc(r.earnings_source||'?')})</span>`
    : 'Financial report (earnings): <span class="m">not known yet</span>';
  let volLine='';
  if(r.volume_ratio!=null){
    volLine=`Volume today: <b>${r.volume_ratio}x</b> its trailing 20-day average`
      +(r.today_volume!=null && r.trailing_avg_volume!=null ? ` (${Math.round(r.today_volume).toLocaleString()} vs avg ${Math.round(r.trailing_avg_volume).toLocaleString()})` : '')
      +` <span class="m">— source: ${esc(r.volume_source||'?')}, needs ≥${r.threshold||2}x + a green close to fire</span>`
      +(r.closed_up!=null ? (r.closed_up ? ' · closed up ✓' : ' · did not close up ✗') : '');
  }
  const psych=r.psychology;
  const psychLine=(psych && !psych.error) ? `Crowd/news reaction: <span class="m">${esc(psych.note||'—')}</span>` : '';
  const b=r.buy, f=b&&b.financials;
  const finLine=f&&f.grade&&f.grade!=='UNKNOWN'
    ? `Financials (${esc(f.period||'')}): <b class="${f.grade==='STRONG'?'g':f.grade==='WEAK'?'r':'a'}">${f.grade}</b> — profit ${f.profit_yoy!=null?(f.profit_yoy>=0?'+':'')+f.profit_yoy+'% vs last year':'n/a'}, ${f.profit_qoq!=null?(f.profit_qoq>=0?'+':'')+f.profit_qoq+'% vs last quarter':''}, revenue ${f.revenue_yoy!=null?(f.revenue_yoy>=0?'+':'')+f.revenue_yoy+'% vs last year':'n/a'}`
    : (b&&b.financials?`Financials: <span class="m">${esc((f&&f.note)||'unavailable')}</span>`:'');
  const verdictLine=b?(b.verdict==='BUY'
      ? `<div style="margin-top:6px"><span class="btn sm grn" style="pointer-events:none">BUY — conviction ${b.conviction}/10</span> <span class="m">entry ~${b.levels.entry} · stop ${b.levels.stop} · target ${b.levels.target} · sell by ${b.levels.exit_by}</span><div class="m" style="margin-top:4px">${(b.why||[]).map(esc).join(' · ')}</div>${(b.warnings||[]).map(x=>`<div class="m a" style="margin-top:4px">⚠ ${esc(x)}</div>`).join('')}</div>`
      : `<div class="m" style="margin-top:6px">${b.verdict==='WAIT'?'<b>WAIT</b> — financials fine but: ':'SKIP — '}${esc((b.blockers||[]).join('; ')||'')}</div>`):'';
  const statusBadge=r.flagged ? '<span class="btn sm amb" style="pointer-events:none">VOLUME SPIKE fired</span>' : '';
  return `<div class="panel${(b&&b.verdict==='BUY')?' edge grn':r.flagged?' edge amb':''}" style="margin-bottom:10px">
    <div style="margin-bottom:6px">${nameLine}</div>
    <div class="m" style="margin-bottom:4px">${earnLine}</div>
    ${finLine ? `<div class="m" style="margin-bottom:4px">${finLine}</div>` : ''}
    ${volLine ? `<div class="m" style="margin-bottom:4px">${volLine}</div>` : ''}
    ${psychLine ? `<div class="m" style="margin-bottom:4px">${psychLine}</div>` : ''}
    ${verdictLine}
    <div style="margin-top:6px">${statusBadge}</div>
  </div>`;
}
// ---------- Bursa Right Now ----------
let blLiveQuery='', blLiveTimer=0;
async function loadBursaLivePrices(){
  const meta=$('#blLiveMeta'), rows=$('#blLiveRows');
  if(!meta||!rows)return;
  try{
    const q=blLiveQuery?`?q=${encodeURIComponent(blLiveQuery)}&limit=250`:'?limit=120';
    const d=await (await fetch('/api/bursa-live-prices'+q)).json();
    const quotes=d.quotes||[];
    const latest=quotes.reduce((v,r)=>Math.max(v,new Date(r.updated_at||0).getTime()),0);
    const age=latest?Math.max(0,Math.round((Date.now()-latest)/1000)):null;
    const state=(d.status||'idle').replaceAll('_',' ');
    const statusLine=d.status==='connected'&&age!=null&&age<20?'LIVE ticks':d.status==='connected'?'Connected · awaiting trades':state;
    meta.textContent=`${statusLine} · ${d.count||0} matching${d.security_count?` of ${d.security_count} securities`:''}${latest?` · last tick ${age<60?age+'s ago':new Date(latest).toLocaleTimeString()}`:''}${d.last_error?` · ${d.last_error}`:''}`;
    if(!quotes.length){
      rows.innerHTML=`<tr><td colspan="5" class="empty">${d.status==='needs_token'?'Add STOCKER_API_TOKEN to the project .env file and restart XANTHUM Malaysia to enable authenticated live quotes.':d.status==='unavailable'?'Live feed dependency unavailable.':'No Bursa ticks received yet. The feed updates during market activity; delayed summaries remain below.'}</td></tr>`;
      return;
    }
    rows.innerHTML=quotes.map(r=>{
      const pct=r.chg_pct, cls=pct==null?'':pct>=0?'g':'r';
      const chg=pct==null?'—':`${pct>=0?'+':''}${pct.toFixed(2)}%`;
      const when=new Date(r.updated_at).toLocaleTimeString();
      return `<tr data-livetk="${esc(r.symbol)}" title="Open ${esc(r.symbol)} research" style="cursor:pointer;border-top:1px solid var(--line)">
        <td style="padding:6px"><b>${esc(r.symbol)}</b></td><td style="padding:6px">${esc(r.name)}</td>
        <td style="padding:6px;text-align:right;font-variant-numeric:tabular-nums">${fmt(r.price,3)}</td>
        <td class="${cls}" style="padding:6px;text-align:right">${chg}</td>
        <td class="m" style="padding:6px;text-align:right">${esc(when)}</td></tr>`;
    }).join('');
    $$('tr[data-livetk]').forEach(el=>el.onclick=()=>{
      const sym=el.dataset.livetk.includes('.')?el.dataset.livetk:el.dataset.livetk+'.KL';
      openResearch(sym);
    });
  }catch(e){meta.textContent='Live Bursa feed unavailable; delayed summaries are shown below.';}
}
$('#blLiveSearch').oninput=e=>{
  blLiveQuery=e.target.value.trim(); clearTimeout(blLiveTimer);
  blLiveTimer=setTimeout(loadBursaLivePrices,250);
};
setInterval(()=>{ const bw=$('#page-bursawatch'); if(bw&&!bw.classList.contains('hidden')) loadBursaLivePrices(); },2000);
function sparkPath(vals,w=220,h=46){
  if(!vals||vals.length<2) return '';
  const mn=Math.min(...vals), mx=Math.max(...vals), rg=(mx-mn)||1;
  return vals.map((v,i)=>`${i?'L':'M'}${(i/(vals.length-1)*w).toFixed(1)},${(h-(v-mn)/rg*h).toFixed(1)}`).join(' ');
}
async function loadBursaLive(force){
  let d;
  try{ d=await (await fetch('/api/bursa-live'+(force?'?force=1':''))).json(); }
  catch(e){ $('#blTop').innerHTML='<div class="empty a">Bursa data unavailable.</div>'; return; }
  const k=d.klci, m=d.myr;
  let top='';
  if(k){
    const c=k.chg_pct>=0?'g':'r', col=k.chg_pct>=0?'var(--grn)':'var(--red)';
    top+=`<div class="scnread" style="grid-column:span 2;display:flex;justify-content:space-between;align-items:center;gap:14px">
      <div><div class="k">FBM KLCI</div><div class="t" style="font-size:24px">${fmt(k.level)}</div>
        <div class="d ${c}" style="font-size:12px;font-weight:700">${k.chg_pts>=0?'+':''}${fmt(k.chg_pts)} (${k.chg_pct>=0?'+':''}${k.chg_pct}%) today</div></div>
      <svg width="220" height="46" viewBox="0 0 220 46" style="flex-shrink:0"><path d="${sparkPath(k.path)}" fill="none" stroke="${col}" stroke-width="1.6"/></svg></div>`;
  }
  if(m) top+=`<div class="scnread"><div class="k">USD / MYR</div><div class="t">${m.rate}</div><div class="d ${m.chg_pct<=0?'g':'r'}">${m.chg_pct>=0?'+':''}${m.chg_pct}% · ${m.chg_pct<=0?'ringgit stronger':'ringgit weaker'}</div></div>`;
  const g=(d.gainers||[]).length?d.gainers[0]:null;
  if(g) top+=`<div class="scnread"><div class="k">Top gainer</div><div class="t g">${esc(g.name)}</div><div class="d">${esc(g.symbol)} · +${g.chg_pct}%${g.vol_ratio?` · ${g.vol_ratio}× normal volume`:''}</div></div>`;
  $('#blTop').innerHTML=top||'<div class="empty">No KLCI data right now.</div>';
  const list=(title,rows,sub)=>`<div class="panel"><div class="lbl">${title}</div><div class="bllist">${
    (rows||[]).length?rows.map(r=>`<div class="blrow" data-tk="${esc(r.symbol)}" title="${esc(r.long_name||r.name)}">
      <span class="nm"><b>${esc(r.name)}</b><span class="cd">${esc(r.symbol.replace('.KL',''))}</span></span>
      <span class="m">${sub(r)}</span>
      <b class="${r.chg_pct>=0?'g':'r'}">${r.chg_pct>=0?'+':''}${r.chg_pct}%</b></div>`).join(''):'<div class="empty">—</div>'}</div></div>`;
  $('#blMovers').innerHTML=
    list('Top gainers',d.gainers,r=>'RM'+fmt(r.price,3))+
    list('Top losers',d.losers,r=>'RM'+fmt(r.price,3))+
    list('Most active',d.active,r=>(r.volume/1e6).toFixed(1)+'M sh')+
    list('Unusual volume',d.unusual,r=>`<b style="color:var(--amb)">${r.vol_ratio}×</b> avg`);
  $$('#blMovers [data-tk]').forEach(el=>el.onclick=()=>openResearch(el.dataset.tk));
  $('#blNews').innerHTML=(d.news||[]).length?d.news.map(n=>`<div class="newsitem"><div class="src">${esc(n.publisher)} · ${esc(timeAgo(n.date))}</div>
    <a href="${esc(n.url)}" target="_blank" rel="noopener">${esc(n.title)} ↗</a></div>`).join(''):'<div class="empty">No Bursa headlines in the last 2 days.</div>';
  $('#blMeta').textContent=`· ${d.note||''} Updated ${new Date().toLocaleTimeString()}.`;
}
setInterval(()=>{ const _bw=$('#page-bursawatch'); if(_bw && !_bw.classList.contains('hidden')) loadBursaLive(false); },60000);  // 2026-10-30: page only exists in MY → TypeError every minute in US/HK

async function runPreEarningsWatch(){
  const el=$('#peResult');
  el.innerHTML='<div class="empty"><span class="spin"></span> scanning the mid-cap Bursa watchlist…</div>';
  $('#bwTrack').innerHTML='<div class="empty"><span class="spin"></span> loading…</div>';
  let d;
  try{ d=await (await fetch('/api/pre-earnings-watch',{method:'POST'})).json(); }
  catch(e){ el.innerHTML='<div class="empty a">Watch scan failed.</div>'; renderBwTrack(null); return; }
  const results=d.results||[];
  const flagged=d.flagged||[];
  const labels=d.category_labels||{};
  renderBwTrack(d.track_record);

  const order=['near_report','watching','outside_window','no_date'];
  let html=`<div class="m" style="margin-bottom:12px">${flagged.length}/${results.length} tickers fired this scan. Grouped below by how close each is to its next report — focus on the first group.</div>`;
  for(const cat of order){
    const group=results.filter(r=>r.category===cat);
    if(!group.length) continue;
    const open = cat==='near_report' ? 'open' : '';
    html+=`<details ${open} style="margin-bottom:10px">
      <summary style="cursor:pointer;font-weight:600;padding:8px 0">${esc(labels[cat]||cat)} <span class="m">(${group.length})</span></summary>
      <div style="margin-top:8px">${group.map(bwStockCard).join('')}</div>
    </details>`;
  }
  el.innerHTML=html;
}
$('#peScanBtn').onclick=runPreEarningsWatch;

// ---------- market review (Dashboard): daily overall market-breadth snapshot ----------
// ---------- 2026-10-11: Market Review = dotted world map (land dots generated once from global-land-mask) ----------
const GLOBE_DOTS='55,198,1 62,194,1 70,191,2 77,188,2 174,148,4 181,145,4 189,143,4 323,103,6 330,101,6 338,100,6 345,98,6 353,96,6 360,95,6 367,93,6 375,92,6 382,90,6 390,89,6 397,88,6 405,86,6 412,85,6 419,84,7 427,83,7 434,82,7 442,81,7 449,80,7 457,79,7 762,81,7 769,82,7 888,106,6 896,108,5 903,110,5 911,112,5 918,114,5 925,116,5 933,118,5 940,120,5 948,122,5 955,124,5 963,127,5 978,131,4 1074,167,3 55,206,1 62,202,2 70,199,2 77,195,2 85,192,2 92,189,2 100,186,2 107,182,2 114,179,3 122,176,3 129,173,3 152,164,3 159,161,3 196,148,4 211,143,4 219,140,4 233,136,5 241,133,5 248,131,5 323,111,6 330,109,6 338,107,6 345,106,6 353,104,6 360,103,6 367,101,6 375,100,6 382,98,6 390,97,6 397,95,6 405,94,7 412,93,7 419,92,7 427,91,7 434,90,7 442,89,7 449,88,7 747,87,7 754,88,7 814,97,6 821,99,6 836,102,6 851,105,6 866,108,6 873,110,6 881,112,6 888,114,6 896,115,6 903,117,5 911,119,5 918,121,5 925,123,5 933,125,5 940,128,5 948,130,5 955,132,5 963,134,5 970,137,5 978,139,4 985,142,4 992,144,4 1000,147,4 1007,149,4 1015,152,4 1022,154,4 1030,157,4 1037,160,3 1044,163,3 1097,184,2 1104,187,2 1111,190,2 1119,194,2 1126,197,2 92,197,2 100,193,2 107,190,3 114,187,3 122,184,3 129,181,3 137,178,3 166,166,4 174,164,4 181,161,4 204,153,4 211,151,4 219,148,5 226,146,5 241,141,5 248,139,5 256,137,5 263,134,5 330,117,6 338,115,6 345,113,6 353,112,6 360,110,6 367,109,6 375,107,6 382,106,6 390,105,7 397,103,7 405,102,7 412,101,7 419,100,7 427,98,7 442,96,7 628,86,7 635,86,7 643,86,7 650,87,7 658,87,7 806,104,7 814,105,7 821,107,6 836,110,6 844,111,6 851,113,6 858,114,6 866,116,6 873,118,6 881,119,6 888,121,6 896,123,6 903,125,6 911,127,5 918,129,5 925,131,5 933,133,5 940,135,5 948,138,5 955,140,5 963,142,5 970,144,5 978,147,5 985,149,4 992,152,4 1000,154,4 1007,157,4 1015,160,4 1022,162,4 1030,165,4 1037,168,4 1044,171,3 1052,173,3 1059,176,3 1067,179,3 1074,182,3 1082,185,3 1089,189,3 1097,192,2 1104,195,2 1111,198,2 1119,201,2 1126,205,2 1134,208,2 1141,212,2 1149,215,1 1156,219,1 40,228,1 47,225,1 55,221,2 62,218,2 70,214,2 77,211,2 85,208,2 92,204,2 129,189,3 159,177,4 174,171,4 181,169,4 189,166,4 196,163,4 211,158,5 256,144,5 263,142,5 271,140,5 338,123,6 345,121,6 353,120,6 360,118,6 367,117,6 375,115,7 382,114,7 390,112,7 397,111,7 405,110,7 412,108,7 419,107,7 427,106,7 598,93,8 605,93,8 613,93,8 620,93,8 628,94,8 635,94,8 643,94,8 650,94,8 658,95,7 665,95,7 672,96,7 680,96,7 687,97,7 717,99,7 747,103,7 762,105,7 769,106,7 777,107,7 784,108,7 791,109,7 799,110,7 806,112,7 814,113,7 821,114,7 836,117,6 851,120,6 858,122,6 866,124,6 873,125,6 881,127,6 888,129,6 896,131,6 903,133,6 911,135,6 918,137,6 925,139,5 933,141,5 940,143,5 948,145,5 955,148,5 963,150,5 970,152,5 978,155,5 985,157,5 992,160,4 1000,162,4 1007,165,4 1015,167,4 1022,170,4 1030,173,4 1037,175,4 1044,178,4 1052,181,3 1059,184,3 1067,187,3 1074,190,3 1082,193,3 1089,196,3 1097,199,3 1104,203,2 1111,206,2 1119,209,2 1126,213,2 1134,216,2 1141,219,2 1149,223,2 1156,226,1 40,236,1 47,232,2 55,229,2 62,225,2 70,222,2 77,219,2 85,215,2 92,212,2 100,209,3 107,206,3 114,203,3 122,199,3 129,196,3 137,193,3 144,190,3 152,188,4 159,185,4 166,182,4 174,179,4 181,176,4 189,174,4 196,171,4 211,166,5 256,152,5 263,150,5 271,148,5 278,146,6 286,144,6 293,142,6 338,131,6 345,129,6 353,127,6 360,126,7 367,124,7 375,123,7 382,121,7 390,120,7 397,119,7 405,117,7 479,107,7 598,101,8 605,101,8 613,101,8 620,101,8 628,101,8 635,102,8 643,102,8 650,102,8 658,102,8 665,103,8 672,103,8 687,104,8 695,105,7 717,107,7 725,108,7 732,109,7 739,109,7 747,110,7 754,111,7 762,112,7 769,113,7 777,114,7 784,116,7 791,117,7 799,118,7 806,119,7 814,121,7 829,124,7 836,125,7 844,127,6 851,128,6 858,130,6 866,131,6 873,133,6 881,135,6 888,137,6 896,139,6 903,141,6 911,143,6 918,145,6 925,147,6 933,149,5 940,151,5 948,153,5 955,155,5 963,158,5 970,160,5 978,162,5 985,165,5 992,167,5 1000,170,4 1007,172,4 1015,175,4 1022,178,4 1030,180,4 1037,183,4 1044,186,4 1052,189,4 1059,192,3 1067,195,3 1074,198,3 1082,201,3 1089,204,3 1097,207,3 1104,210,3 1111,214,2 1119,217,2 1126,220,2 1134,224,2 1141,227,2 1149,231,2 1156,234,1 40,244,1 47,240,2 55,237,2 62,233,2 70,230,2 77,226,2 85,223,2 92,220,3 100,217,3 107,213,3 114,210,3 122,207,3 129,204,3 137,201,3 144,198,4 152,195,4 159,192,4 166,190,4 174,187,4 181,184,4 189,182,4 196,179,5 204,176,5 211,174,5 219,171,5 241,164,5 248,162,5 256,160,5 263,158,6 271,155,6 278,153,6 338,138,6 353,135,7 360,134,7 367,132,7 375,131,7 457,118,7 464,117,7 472,116,7 479,115,7 591,109,8 598,109,8 605,109,8 613,109,8 620,109,8 643,110,8 650,110,8 658,110,8 665,111,8 672,111,8 687,112,8 695,113,8 702,113,8 710,114,8 717,115,8 725,115,7 732,116,7 739,117,7 747,118,7 754,119,7 762,120,7 769,121,7 777,122,7 784,123,7 791,125,7 799,126,7 806,127,7 814,128,7 821,130,7 829,131,7 836,133,7 844,134,7 851,136,7 858,138,6 866,139,6 873,141,6 881,143,6 888,145,6 896,146,6 903,148,6 911,150,6 918,152,6 925,154,6 933,156,6 940,159,5 948,161,5 955,163,5 963,165,5 970,168,5 978,170,5 985,173,5 992,175,5 1000,178,5 1007,180,4 1015,183,4 1022,186,4 1030,188,4 1037,191,4 1044,194,4 1052,197,4 1059,200,4 1067,203,3 1074,206,3 1082,209,3 1089,212,3 1097,215,3 1104,218,3 1111,221,3 1119,225,2 1126,228,2 1134,231,2 1141,235,2 1149,238,2 1156,242,2 40,252,2 47,248,2 55,244,2 62,241,2 70,238,2 77,234,2 85,231,3 92,228,3 100,224,3 107,221,3 114,218,3 122,215,3 129,212,3 137,209,4 144,206,4 152,203,4 159,200,4 166,197,4 174,195,4 181,192,4 219,179,5 271,163,6 278,161,6 345,145,7 353,143,7 360,141,7 367,140,7 576,117,8 583,117,8 591,117,8 598,117,8 605,117,8 628,117,8 635,117,8 643,117,8 650,118,8 658,118,8 665,118,8 672,119,8 680,119,8 687,120,8 695,120,8 702,121,8 710,122,8 717,122,8 725,123,8 732,124,8 739,125,8 747,126,7 754,127,7 762,128,7 769,129,7 777,130,7 784,131,7 791,132,7 799,134,7 806,135,7 814,136,7 821,138,7 829,139,7 836,141,7 844,142,7 851,144,7 858,145,7 866,147,6 873,149,6 881,150,6 888,152,6 896,154,6 903,156,6 911,158,6 918,160,6 925,162,6 933,164,6 940,166,6 948,169,5 955,171,5 963,173,5 970,176,5 978,178,5 985,180,5 992,183,5 1000,185,5 1007,188,5 1015,191,4 1022,193,4 1030,196,4 1037,199,4 1044,202,4 1052,204,4 1059,207,4 1067,210,4 1074,213,3 1082,216,3 1089,220,3 1097,223,3 1104,226,3 1111,229,3 1119,232,2 1126,236,2 1134,239,2 1141,243,2 1149,246,2 1156,250,2 40,259,2 47,256,2 55,252,2 62,249,2 70,245,2 77,242,3 85,239,3 92,235,3 100,232,3 107,229,3 114,226,3 122,223,3 129,220,4 137,217,4 144,214,4 152,211,4 159,208,4 166,205,4 241,180,5 248,178,6 256,175,6 263,173,6 367,148,7 561,125,8 568,125,8 576,125,8 583,124,8 591,124,8 598,124,8 605,124,8 628,125,8 635,125,8 643,125,8 650,125,8 658,126,8 665,126,8 672,127,8 680,127,8 687,128,8 695,128,8 702,129,8 710,129,8 717,130,8 725,131,8 732,132,8 739,133,8 747,134,8 754,135,8 762,136,8 769,137,7 777,138,7 784,139,7 791,140,7 799,141,7 806,143,7 814,144,7 821,145,7 829,147,7 836,148,7 844,150,7 851,151,7 858,153,7 866,155,7 873,156,7 881,158,6 888,160,6 896,162,6 903,164,6 911,166,6 918,168,6 925,170,6 933,172,6 940,174,6 948,176,6 955,179,5 963,181,5 970,183,5 978,186,5 985,188,5 992,191,5 1000,193,5 1007,196,5 1015,198,5 1022,201,4 1030,204,4 1037,207,4 1044,209,4 1052,212,4 1059,215,4 1067,218,4 1074,221,4 1082,224,3 1089,227,3 1097,230,3 1104,234,3 1111,237,3 1119,240,3 1126,244,2 1134,247,2 1141,250,2 1149,254,2 40,267,2 47,264,2 55,260,2 62,257,2 70,253,2 77,250,3 85,246,3 92,243,3 100,240,3 107,237,3 114,234,3 122,230,4 129,227,4 137,224,4 144,222,4 152,219,4 159,216,4 166,213,4 233,190,5 241,188,6 248,185,6 256,183,6 263,181,6 271,179,6 286,175,6 293,173,6 568,132,8 576,132,8 591,132,8 598,132,8 605,132,8 635,133,8 643,133,8 650,133,8 658,133,8 665,134,8 672,134,8 680,135,8 687,135,8 695,136,8 702,137,8 710,137,8 717,138,8 725,139,8 732,140,8 739,140,8 747,141,8 754,142,8 762,143,8 769,144,8 777,145,8 784,147,7 791,148,7 799,149,7 806,150,7 814,152,7 821,153,7 829,155,7 836,156,7 844,158,7 851,159,7 858,161,7 866,163,7 873,164,7 881,166,7 888,168,6 896,170,6 903,172,6 911,174,6 918,176,6 925,178,6 933,180,6 940,182,6 948,184,6 955,186,6 963,189,6 970,191,5 978,193,5 985,196,5 992,198,5 1000,201,5 1007,203,5 1015,206,5 1022,209,5 1030,212,4 1037,214,4 1044,217,4 1052,220,4 1059,223,4 1067,226,4 1074,229,4 1082,232,3 1089,235,3 1097,238,3 40,275,2 47,271,2 55,268,2 62,264,2 70,261,3 77,257,3 85,254,3 92,251,3 100,248,3 107,244,3 114,241,4 122,238,4 129,235,4 137,232,4 144,229,4 152,226,4 159,224,4 166,221,4 174,218,5 181,215,5 189,213,5 248,193,6 256,191,6 263,189,6 271,187,6 278,184,6 286,182,6 293,180,6 300,178,6 524,142,8 531,142,8 576,140,8 591,140,8 598,140,8 605,140,8 628,140,8 635,140,8 643,141,8 650,141,8 658,141,8 665,142,8 672,142,8 680,143,8 687,143,8 695,144,8 702,144,8 710,145,8 717,146,8 725,147,8 732,147,8 739,148,8 747,149,8 754,150,8 762,151,8 769,152,8 777,153,8 784,154,8 791,156,8 799,157,7 806,158,7 814,160,7 821,161,7 829,162,7 836,164,7 844,165,7 851,167,7 858,169,7 866,170,7 873,172,7 881,174,7 888,176,7 896,177,7 903,179,6 911,181,6 918,183,6 925,185,6 933,188,6 940,190,6 948,192,6 955,194,6 963,196,6 970,199,6 978,201,5 985,204,5 992,206,5 1000,209,5 1007,211,5 1015,214,5 1022,217,5 1030,219,5 1037,222,4 1044,225,4 1052,228,4 1059,231,4 1067,234,4 1074,237,4 1082,240,4 1156,273,2 40,283,2 47,279,2 55,276,2 62,272,3 70,269,3 77,265,3 85,262,3 92,259,3 100,255,3 107,252,3 114,249,4 122,246,4 129,243,4 137,240,4 144,237,4 152,234,4 159,231,4 166,228,5 174,226,5 181,223,5 189,220,5 196,218,5 204,215,5 211,213,5 219,210,5 241,203,6 248,201,6 256,199,6 263,196,6 271,194,6 278,192,6 286,190,6 293,188,6 300,186,7 509,151,8 516,151,8 524,150,8 531,150,8 576,148,8 628,148,8 635,148,8 643,148,8 650,149,8 658,149,8 665,149,8 672,150,8 680,150,8 687,151,8 695,151,8 702,152,8 710,153,8 717,153,8 725,154,8 732,155,8 739,156,8 747,157,8 754,158,8 762,159,8 769,160,8 777,161,8 784,162,8 791,163,8 799,165,8 806,166,8 814,167,7 821,169,7 829,170,7 836,172,7 844,173,7 851,175,7 858,176,7 866,178,7 873,180,7 881,182,7 888,183,7 896,185,7 903,187,7 911,189,6 918,191,6 925,193,6 933,195,6 940,197,6 948,200,6 955,202,6 963,204,6 970,207,6 978,209,6 985,211,5 992,214,5 1000,216,5 1007,219,5 1015,222,5 1022,224,5 1030,227,5 1037,230,5 1044,233,4 1052,236,4 1059,238,4 1067,241,4 1082,247,4 1156,281,2 40,290,2 47,287,2 55,283,3 62,280,3 70,276,3 77,273,3 85,270,3 92,266,3 100,263,3 107,260,4 114,257,4 122,254,4 129,251,4 137,248,4 144,245,4 152,242,4 159,239,5 166,236,5 174,233,5 181,231,5 189,228,5 196,226,5 204,223,5 211,220,5 219,218,6 233,213,6 241,211,6 248,209,6 256,206,6 263,204,6 271,202,6 278,200,6 286,198,7 293,196,7 300,194,7 308,192,7 315,190,7 509,159,8 516,158,8 531,157,8 539,157,8 568,156,8 576,156,8 583,155,8 591,155,8 598,155,8 605,155,8 613,155,8 620,156,8 628,156,8 635,156,8 643,156,8 650,156,8 658,157,8 665,157,8 672,158,8 680,158,8 687,159,8 695,159,8 702,160,8 710,161,8 717,161,8 725,162,8 732,163,8 739,164,8 747,165,8 754,166,8 762,167,8 769,168,8 777,169,8 784,170,8 791,171,8 799,172,8 806,174,8 814,175,8 821,176,8 829,178,7 836,179,7 844,181,7 851,182,7 858,184,7 866,186,7 873,188,7 881,189,7 888,191,7 896,193,7 903,195,7 911,197,7 918,199,6 925,201,6 933,203,6 940,205,6 948,207,6 955,210,6 963,212,6 970,214,6 978,217,6 985,219,6 992,222,5 1000,224,5 1007,227,5 1015,229,5 1022,232,5 1030,235,5 1037,238,5 1044,240,5 1052,243,4 1059,246,4 1067,249,4 1074,252,4 1082,255,4 1089,258,4 1156,288,2 47,295,2 55,291,3 62,288,3 70,284,3 77,281,3 85,277,3 92,274,3 100,271,4 107,268,4 114,265,4 122,262,4 129,258,4 137,255,4 144,253,4 152,250,5 159,247,5 166,244,5 174,241,5 181,239,5 189,236,5 196,233,5 204,231,5 211,228,6 219,226,6 226,223,6 233,221,6 241,219,6 248,216,6 256,214,6 263,212,6 271,210,6 278,208,7 286,206,7 293,204,7 300,202,7 308,200,7 323,196,7 531,165,9 539,165,9 546,164,9 553,164,9 561,164,9 568,164,9 576,163,9 583,163,9 591,163,9 598,163,9 605,163,9 613,163,9 620,163,9 628,163,9 635,164,9 643,164,9 650,164,9 658,165,9 665,165,9 672,165,9 680,166,8 687,166,8 695,167,8 702,168,8 710,168,8 717,169,8 725,170,8 732,171,8 739,171,8 747,172,8 754,173,8 762,174,8 769,175,8 777,177,8 784,178,8 791,179,8 799,180,8 806,181,8 814,183,8 821,184,8 829,186,8 836,187,7 844,189,7 851,190,7 858,192,7 866,194,7 873,195,7 881,197,7 888,199,7 896,201,7 903,203,7 911,205,7 918,207,7 925,209,6 933,211,6 940,213,6 948,215,6 955,217,6 963,220,6 970,222,6 978,224,6 985,227,6 992,229,6 1000,232,5 1007,235,5 1015,237,5 1022,240,5 1030,243,5 1037,245,5 1044,248,5 1052,251,5 1059,254,4 1067,257,4 1074,260,4 1082,263,4 1089,266,4 1156,296,2 47,302,3 55,299,3 62,295,3 70,292,3 77,289,3 85,285,3 92,282,4 100,279,4 107,276,4 114,272,4 122,269,4 129,266,4 137,263,4 144,260,5 152,257,5 159,255,5 166,252,5 174,249,5 181,246,5 189,244,5 196,241,5 204,238,6 211,236,6 219,233,6 226,231,6 233,229,6 241,226,6 248,224,6 256,222,6 263,220,6 271,218,7 315,206,7 323,204,7 330,202,7 539,172,9 546,172,9 553,172,9 561,172,9 568,171,9 576,171,9 583,171,9 591,171,9 598,171,9 605,171,9 613,171,9 620,171,9 628,171,9 635,171,9 643,172,9 650,172,9 658,172,9 665,173,9 672,173,9 680,174,9 687,174,9 695,175,9 702,175,9 710,176,8 717,177,8 725,178,8 732,178,8 739,179,8 747,180,8 754,181,8 762,182,8 769,183,8 777,184,8 784,185,8 791,187,8 799,188,8 806,189,8 814,191,8 821,192,8 829,193,8 836,195,8 844,196,8 851,198,7 858,200,7 866,201,7 873,203,7 881,205,7 888,207,7 896,208,7 903,210,7 911,212,7 918,214,7 925,216,7 933,219,7 940,221,6 948,223,6 955,225,6 963,227,6 970,230,6 978,232,6 985,235,6 992,237,6 1000,240,6 1007,242,5 1015,245,5 1022,248,5 1030,250,5 1037,253,5 1044,256,5 1052,259,5 1059,262,4 1067,265,4 1074,268,4 1082,271,4 1089,274,4 1104,280,4 55,307,3 62,303,3 70,300,3 77,296,3 85,293,4 92,290,4 100,286,4 107,283,4 114,280,4 122,277,4 129,274,4 137,271,5 144,268,5 152,265,5 159,262,5 166,260,5 174,257,5 181,254,5 189,251,5 196,249,6 204,246,6 211,244,6 219,241,6 226,239,6 233,236,6 241,234,6 248,232,6 256,230,6 263,227,7 271,225,7 278,223,7 286,221,7 539,180,9 546,180,9 553,180,9 561,179,9 568,179,9 576,179,9 583,179,9 591,179,9 598,179,9 605,179,9 613,179,9 620,179,9 628,179,9 635,179,9 643,179,9 650,180,9 658,180,9 665,180,9 672,181,9 680,181,9 687,182,9 695,182,9 702,183,9 710,184,9 717,185,9 725,185,9 732,186,9 739,187,8 747,188,8 754,189,8 762,190,8 769,191,8 777,192,8 784,193,8 791,194,8 799,196,8 806,197,8 814,198,8 821,200,8 829,201,8 836,203,8 844,204,8 851,206,8 858,207,8 866,209,7 873,211,7 881,213,7 888,214,7 896,216,7 903,218,7 911,220,7 918,222,7 925,224,7 933,226,7 940,228,7 948,231,6 955,233,6 963,235,6 970,238,6 978,240,6 985,242,6 992,245,6 1000,247,6 1007,250,6 1015,253,5 1022,255,5 1030,258,5 1037,261,5 1044,264,5 1052,267,5 1059,269,5 1067,272,4 1074,275,4 1082,278,4 62,311,3 70,307,3 77,304,3 85,301,4 92,297,4 100,294,4 107,291,4 114,288,4 122,285,4 129,282,5 137,279,5 144,276,5 152,273,5 159,270,5 166,267,5 174,265,5 181,262,5 189,259,6 196,257,6 204,254,6 211,251,6 219,249,6 226,247,6 233,244,6 241,242,6 248,240,6 256,237,7 263,235,7 271,233,7 278,231,7 286,229,7 293,227,7 300,225,7 539,188,9 546,188,9 553,187,9 561,187,9 568,187,9 576,187,9 583,186,9 591,186,9 598,186,9 605,186,9 613,186,9 620,187,9 628,187,9 635,187,9 643,187,9 650,187,9 672,189,9 695,190,9 702,191,9 710,192,9 717,192,9 725,193,9 732,194,9 739,195,9 747,196,9 754,197,8 762,198,8 769,199,8 777,200,8 784,201,8 791,202,8 799,203,8 806,205,8 814,206,8 821,207,8 829,209,8 836,210,8 844,212,8 851,214,8 858,215,8 866,217,8 873,219,7 881,220,7 888,222,7 896,224,7 903,226,7 911,228,7 918,230,7 925,232,7 933,234,7 940,236,7 948,238,7 955,241,6 963,243,6 970,245,6 978,248,6 985,250,6 992,253,6 1000,255,6 1007,258,6 1015,260,6 1022,263,5 1030,266,5 1037,269,5 1044,271,5 1052,274,5 1059,277,5 1067,280,5 1074,283,4 55,322,3 62,319,3 70,315,3 77,312,4 85,308,4 92,305,4 100,302,4 107,299,4 114,296,4 122,293,4 129,290,5 137,287,5 144,284,5 152,281,5 159,278,5 166,275,5 174,272,5 181,270,5 189,267,6 196,264,6 204,262,6 211,259,6 219,257,6 226,254,6 233,252,6 241,250,6 248,247,7 256,245,7 263,243,7 539,196,9 546,195,9 553,195,9 561,195,9 568,195,9 583,194,9 591,194,9 605,194,9 613,194,9 620,194,9 628,194,9 635,195,9 643,195,9 650,195,9 702,199,9 710,199,9 717,200,9 725,201,9 732,202,9 739,203,9 747,203,9 754,204,9 762,205,8 769,206,8 777,208,8 784,209,8 791,210,8 799,211,8 806,212,8 814,214,8 821,215,8 829,217,8 836,218,8 844,220,8 851,221,8 858,223,8 866,225,8 873,226,7 881,228,7 888,230,7 896,232,7 903,234,7 911,236,7 918,238,7 925,240,7 933,242,7 940,244,7 948,246,7 955,248,6 963,251,6 970,253,6 978,255,6 985,258,6 992,260,6 1000,263,6 1007,266,6 1015,268,6 1022,271,5 1030,274,5 1037,276,5 1044,279,5 1052,282,5 1059,285,5 1067,288,5 1097,300,4 1104,303,4 62,326,3 70,323,3 77,320,4 85,316,4 92,313,4 100,310,4 107,307,4 114,303,4 122,300,4 129,297,5 137,294,5 144,291,5 152,288,5 159,286,5 166,283,5 174,280,5 181,277,5 189,275,6 196,272,6 204,270,6 211,267,6 219,265,6 226,262,6 233,260,6 241,257,6 248,255,7 256,253,7 263,251,7 509,205,9 516,205,9 524,204,9 531,204,9 539,204,9 546,203,9 591,202,9 598,202,9 620,202,9 628,202,9 635,202,9 643,203,9 650,203,9 672,204,9 710,207,9 717,208,9 725,209,9 732,209,9 739,210,9 747,211,9 754,212,9 762,213,8 769,214,8 777,215,8 784,216,8 791,218,8 799,219,8 806,220,8 814,222,8 821,223,8 829,224,8 836,226,8 844,227,8 851,229,8 858,231,8 866,232,8 873,234,7 881,236,7 888,238,7 896,240,7 903,241,7 911,243,7 918,245,7 925,247,7 933,250,7 940,252,7 948,254,7 955,256,6 963,259,6 970,261,6 978,263,6 985,266,6 992,268,6 1000,271,6 1007,273,6 1015,276,6 1022,279,5 1030,281,5 1037,284,5 1044,287,5 62,334,3 70,331,3 77,327,4 85,324,4 92,321,4 100,317,4 107,314,4 114,311,4 122,308,4 129,305,5 137,302,5 144,299,5 152,296,5 159,293,5 166,291,5 174,288,5 181,285,5 189,282,6 196,280,6 204,277,6 211,275,6 219,272,6 226,270,6 233,267,6 241,265,6 248,263,7 509,213,9 516,213,9 524,212,9 531,212,9 539,211,9 553,211,9 576,210,9 605,210,9 620,210,9 628,210,9 650,211,9 658,211,9 665,211,9 672,212,9 680,212,9 687,213,9 695,214,9 702,214,9 710,215,9 717,216,9 725,216,9 732,217,9 739,218,9 747,219,9 754,220,9 762,221,8 769,222,8 777,223,8 784,224,8 791,225,8 799,227,8 806,228,8 814,229,8 821,231,8 829,232,8 836,234,8 844,235,8 851,237,8 858,238,8 866,240,8 873,242,7 881,244,7 888,245,7 896,247,7 903,249,7 911,251,7 918,253,7 925,255,7 933,257,7 940,260,7 948,262,7 955,264,6 963,266,6 970,269,6 978,271,6 985,273,6 992,276,6 1000,278,6 1007,281,6 1022,286,5 1030,289,5 1037,292,5 1097,316,4 62,342,3 70,338,3 77,335,4 85,332,4 92,328,4 100,325,4 107,322,4 114,319,4 122,316,4 129,313,5 137,310,5 144,307,5 152,304,5 159,301,5 166,298,5 174,296,5 181,293,5 189,290,6 196,288,6 204,285,6 211,283,6 219,280,6 226,278,6 233,275,6 241,273,6 509,221,9 516,220,9 524,220,9 531,219,9 591,217,9 598,217,9 628,218,9 635,218,9 650,218,9 658,219,9 665,219,9 672,220,9 680,220,9 687,221,9 695,221,9 702,222,9 710,223,9 717,223,9 725,224,9 732,225,9 739,226,9 747,227,9 754,228,9 762,229,8 769,230,8 777,231,8 784,232,8 791,233,8 799,234,8 806,236,8 814,237,8 821,238,8 829,240,8 836,241,8 844,243,8 851,245,8 858,246,8 866,248,8 873,250,7 881,251,7 888,253,7 896,255,7 903,257,7 911,259,7 918,261,7 925,263,7 933,265,7 940,267,7 948,269,7 955,272,6 963,274,6 970,276,6 978,279,6 985,281,6 992,284,6 1000,286,6 1007,289,6 1037,300,5 1044,302,5 1089,320,4 70,346,3 77,343,4 85,340,4 92,336,4 100,333,4 107,330,4 114,327,4 122,324,4 129,321,5 137,318,5 144,315,5 152,312,5 159,309,5 166,306,5 174,303,5 181,301,5 189,298,6 196,295,6 204,293,6 211,290,6 219,288,6 226,285,6 233,283,6 241,281,6 546,226,9 553,226,9 561,226,9 568,226,9 576,225,9 650,226,9 687,228,9 695,229,9 702,230,9 710,230,9 717,231,9 725,232,9 732,233,9 739,234,9 747,234,9 754,235,9 762,236,8 769,237,8 777,239,8 784,240,8 791,241,8 799,242,8 806,244,8 814,245,8 821,246,8 829,248,8 836,249,8 844,251,8 851,252,8 858,254,8 866,256,8 873,257,7 881,259,7 888,261,7 896,263,7 903,265,7 911,267,7 918,269,7 925,271,7 933,273,7 940,275,7 948,277,7 955,279,6 963,282,6 970,284,6 978,287,6 985,289,6 992,291,6 1000,294,6 1007,297,6 1044,310,5 1074,322,4 1082,325,4 1089,328,4 77,351,4 85,347,4 92,344,4 100,341,4 107,338,4 114,334,4 122,331,4 129,328,5 137,325,5 144,322,5 152,319,5 159,317,5 166,314,5 174,311,5 181,308,5 189,306,6 196,303,6 204,301,6 211,298,6 219,296,6 226,293,6 233,291,6 516,236,9 524,235,9 531,235,9 539,235,9 546,234,9 553,234,9 561,234,9 568,233,9 576,233,9 687,236,9 695,237,9 702,237,9 710,238,9 717,239,9 725,240,9 732,240,9 739,241,9 747,242,9 754,243,9 762,244,8 769,245,8 777,246,8 784,248,8 791,249,8 799,250,8 806,251,8 814,253,8 821,254,8 829,255,8 836,257,8 844,258,8 851,260,8 858,262,8 866,263,8 873,265,7 881,267,7 888,269,7 896,271,7 903,272,7 911,274,7 918,276,7 925,279,7 933,281,7 940,283,7 948,285,7 955,287,6 963,290,6 970,292,6 978,294,6 985,297,6 992,299,6 1000,302,6 1007,304,6 1067,327,5 1074,330,4 85,355,4 92,352,4 100,349,4 107,345,4 114,342,4 122,339,4 129,336,5 137,333,5 144,330,5 152,327,5 159,324,5 166,322,5 174,319,5 181,316,5 189,313,6 196,311,6 204,308,6 211,306,6 219,303,6 509,244,9 516,244,9 524,243,9 531,243,9 539,242,9 546,242,9 553,242,9 561,241,9 568,241,9 576,241,9 583,241,9 591,241,9 598,241,9 620,241,9 628,241,9 680,243,9 687,244,9 695,245,9 702,245,9 710,246,9 717,247,9 725,247,9 732,248,9 739,249,9 747,250,9 754,251,9 762,252,8 769,253,8 777,254,8 784,255,8 791,256,8 799,258,8 806,259,8 814,260,8 821,262,8 829,263,8 836,265,8 844,266,8 851,268,8 858,269,8 866,271,8 873,273,7 881,275,7 888,276,7 896,278,7 903,280,7 911,282,7 918,284,7 925,286,7 933,288,7 940,291,7 948,293,7 955,295,6 963,297,6 970,300,6 978,302,6 985,304,6 992,307,6 1000,310,6 1007,312,6 1015,315,6 1052,329,5 92,359,4 100,356,4 107,353,4 114,350,4 122,347,4 129,344,5 137,341,5 144,338,5 152,335,5 159,332,5 166,329,5 174,327,5 181,324,5 211,314,6 219,311,6 509,252,9 516,251,9 524,251,9 531,250,9 539,250,9 546,250,9 553,249,9 561,249,9 568,249,9 576,249,9 583,249,9 591,248,9 598,248,9 605,248,9 613,249,9 620,249,9 628,249,9 635,249,9 643,249,9 650,250,9 658,250,9 665,250,9 672,251,9 680,251,9 687,252,9 695,252,9 702,253,9 710,254,9 717,254,9 725,255,9 732,256,9 739,257,9 747,258,9 754,259,9 762,260,8 769,261,8 777,262,8 784,263,8 791,264,8 799,265,8 806,267,8 814,268,8 821,270,8 829,271,8 836,272,8 844,274,8 851,276,8 858,277,8 866,279,8 873,281,7 881,282,7 888,284,7 896,286,7 903,288,7 911,290,7 918,292,7 925,294,7 933,296,7 940,298,7 948,300,7 955,303,6 963,305,6 970,307,6 978,310,6 985,312,6 992,315,6 1000,317,6 1007,320,6 107,361,4 114,358,4 122,355,4 129,352,5 137,349,5 144,346,5 152,343,5 159,340,5 219,319,6 486,262,9 501,260,9 509,260,9 516,259,9 524,259,9 531,258,9 539,258,9 546,257,9 553,257,9 561,257,9 568,257,9 576,256,9 583,256,9 591,256,9 598,256,9 605,256,9 613,256,9 620,256,9 628,257,9 635,257,9 643,257,9 650,257,9 658,258,9 665,258,9 672,258,9 680,259,9 687,259,9 695,260,9 702,261,9 710,261,9 717,262,9 725,263,9 747,265,9 754,266,9 762,267,8 769,269,8 777,270,8 784,271,8 791,272,8 799,273,8 806,275,8 814,276,8 821,277,8 829,279,8 836,280,8 844,282,8 851,283,8 858,285,8 866,287,8 873,288,7 881,290,7 888,292,7 896,294,7 903,296,7 911,298,7 918,300,7 925,302,7 933,304,7 940,306,7 948,308,7 955,311,6 963,313,6 970,315,6 978,318,6 985,320,6 992,322,6 1000,325,6 1007,328,6 1015,330,6 100,372,4 114,365,4 122,362,4 129,359,5 137,356,5 144,353,5 152,351,5 159,348,5 226,324,6 494,269,9 501,268,9 509,268,9 516,267,9 524,266,9 531,266,9 539,266,9 546,265,9 553,265,9 561,265,9 568,264,9 576,264,9 583,264,9 591,264,9 598,264,9 605,264,9 613,264,9 620,264,9 628,264,9 635,264,9 643,265,9 650,265,9 658,265,9 665,266,9 672,266,9 687,267,9 695,268,9 702,268,9 710,269,9 717,270,9 725,271,9 732,271,9 769,276,8 777,277,8 784,279,8 791,280,8 799,281,8 806,282,8 814,284,8 821,285,8 829,286,8 836,288,8 844,289,8 851,291,8 858,293,8 866,294,8 873,296,7 881,298,7 888,300,7 896,302,7 903,304,7 911,305,7 918,307,7 925,310,7 933,312,7 940,314,7 948,316,7 955,318,6 963,321,6 970,323,6 978,325,6 985,328,6 992,330,6 1000,333,6 1007,335,6 107,376,4 122,370,4 129,367,5 137,364,5 144,361,5 152,358,5 486,277,9 494,277,9 501,276,9 509,275,9 516,275,9 524,274,9 531,274,9 539,273,9 546,273,9 553,273,9 561,272,9 568,272,9 576,272,9 583,272,9 591,272,9 598,272,9 605,272,9 613,272,9 620,272,9 628,272,9 635,272,9 643,273,9 650,273,9 658,273,9 665,274,9 672,274,9 695,276,9 702,276,9 710,277,9 717,278,9 725,278,9 732,279,9 739,280,9 762,283,8 806,290,8 814,291,8 821,293,8 829,294,8 836,296,8 844,297,8 851,299,8 858,300,8 866,302,8 873,304,7 881,306,7 888,307,7 896,309,7 903,311,7 911,313,7 918,315,7 925,317,7 933,319,7 940,322,7 948,324,7 955,326,6 963,328,6 970,331,6 978,333,6 985,336,6 992,338,6 1000,341,6 1015,346,6 129,375,5 137,372,5 144,369,5 152,366,5 219,342,6 226,340,6 479,286,9 486,285,9 494,284,9 501,284,9 509,283,9 516,282,9 524,282,9 531,282,9 539,281,9 546,281,9 553,280,9 561,280,9 568,280,9 576,280,9 583,280,9 591,280,9 598,279,9 605,279,9 613,280,9 620,280,9 628,280,9 635,280,9 643,280,9 650,281,9 658,281,9 665,281,9 672,282,9 680,282,9 695,283,9 702,284,9 710,285,9 717,285,9 725,286,9 732,287,9 739,288,9 747,289,9 754,290,9 762,291,8 769,292,8 821,301,8 829,302,8 836,303,8 844,305,8 851,307,8 858,308,8 866,310,8 873,312,7 881,313,7 888,315,7 896,317,7 903,319,7 911,321,7 918,323,7 925,325,7 933,327,7 940,329,7 948,332,7 955,334,6 963,336,6 970,338,6 978,341,6 985,343,6 1015,354,6 129,383,5 137,380,5 144,377,5 152,374,5 159,371,5 189,360,6 196,357,6 241,343,6 479,294,9 486,293,9 494,292,9 501,291,9 509,291,9 516,290,9 524,290,9 531,289,9 539,289,9 546,288,9 553,288,9 561,288,9 568,288,9 576,287,9 583,287,9 591,287,9 598,287,9 605,287,9 613,287,9 620,287,9 628,288,9 635,288,9 643,288,9 650,288,9 658,289,9 665,289,9 672,289,9 680,290,9 702,292,9 710,292,9 717,293,9 725,294,9 732,295,9 739,296,9 747,297,9 754,297,9 762,298,8 769,300,8 829,310,8 836,311,8 844,313,8 851,314,8 858,316,8 866,318,8 873,319,7 881,321,7 903,327,7 911,329,7 918,331,7 925,333,7 933,335,7 940,337,7 948,339,7 955,342,6 137,387,5 144,384,5 152,382,5 159,379,5 189,368,6 196,365,6 263,344,7 271,342,7 479,301,9 486,301,9 494,300,9 501,299,9 509,299,9 516,298,9 524,298,9 531,297,9 539,297,9 546,296,9 553,296,9 561,296,9 568,295,9 576,295,9 583,295,9 591,295,9 598,295,9 605,295,9 613,295,9 620,295,9 628,295,9 635,296,9 643,296,9 650,296,9 658,296,9 665,297,9 672,297,9 680,298,9 687,298,9 710,300,9 717,301,9 725,302,9 732,302,9 739,303,9 747,304,9 754,305,9 762,306,8 829,318,8 836,319,8 844,321,8 851,322,8 858,324,8 866,325,8 911,337,7 918,339,7 925,341,7 933,343,7 940,345,7 948,347,7 970,354,6 152,389,5 159,386,5 166,384,5 174,381,5 181,378,5 189,376,6 479,309,9 486,308,9 494,308,9 501,307,9 509,306,9 516,306,9 524,305,9 531,305,9 539,304,9 546,304,9 553,304,9 561,303,9 568,303,9 576,303,9 583,303,9 591,303,9 598,303,9 605,303,9 613,303,9 620,303,9 628,303,9 635,303,9 643,304,9 650,304,9 658,304,9 665,305,9 672,305,9 680,305,9 687,306,9 710,308,9 717,309,9 725,309,9 732,310,9 739,311,9 747,312,9 829,325,8 836,327,8 844,328,8 851,330,8 858,332,8 918,346,7 925,348,7 933,350,7 940,353,7 948,355,7 955,357,6 1015,377,6 181,386,5 189,383,6 196,381,6 204,378,6 211,376,6 479,317,9 486,316,9 494,315,9 501,315,9 509,314,9 516,314,9 524,313,9 531,313,9 539,312,9 546,312,9 553,311,9 561,311,9 568,311,9 576,311,9 583,311,9 591,311,9 598,311,9 605,311,9 613,311,9 620,311,9 628,311,9 635,311,9 643,311,9 650,312,9 658,312,9 665,312,9 672,313,9 680,313,9 687,314,9 695,314,9 710,316,9 717,316,9 725,317,9 732,318,9 739,319,9 836,335,8 844,336,8 851,338,8 925,356,7 933,358,7 940,360,7 948,363,7 955,365,6 963,367,6 1015,385,6 196,388,6 204,386,6 211,383,6 308,355,7 479,325,9 486,324,9 494,323,9 501,322,9 509,322,9 516,321,9 524,321,9 531,320,9 539,320,9 546,320,9 553,319,9 561,319,9 568,319,9 576,319,9 583,318,9 591,318,9 598,318,9 605,318,9 613,318,9 620,318,9 628,319,9 635,319,9 643,319,9 650,319,9 658,320,9 665,320,9 672,321,9 680,321,9 687,322,9 695,322,9 702,323,9 717,324,9 836,342,8 844,344,8 851,345,8 933,366,7 940,368,7 948,370,7 955,373,6 963,375,6 1015,392,6 211,391,6 256,377,7 271,373,7 486,332,9 494,331,9 501,330,9 509,330,9 516,329,9 524,329,9 531,328,9 539,328,9 546,327,9 553,327,9 561,327,9 568,326,9 576,326,9 583,326,9 591,326,9 598,326,9 605,326,9 613,326,9 620,326,9 628,326,9 635,327,9 643,327,9 650,327,9 658,327,9 665,328,9 672,328,9 680,329,9 687,329,9 695,330,9 702,331,9 710,331,9 732,334,9 739,334,9 844,352,8 851,353,8 948,378,7 955,380,6 963,383,6 1022,403,5 1030,405,5 219,396,6 233,392,6 248,387,7 256,385,7 263,383,7 271,380,7 278,378,7 286,376,7 293,374,7 300,372,7 494,339,9 501,338,9 509,337,9 516,337,9 524,336,9 531,336,9 539,335,9 546,335,9 553,335,9 561,334,9 568,334,9 576,334,9 583,334,9 591,334,9 598,334,9 605,334,9 613,334,9 620,334,9 628,334,9 635,334,9 643,335,9 650,335,9 658,335,9 665,336,9 672,336,9 680,337,9 687,337,9 695,338,9 702,338,9 710,339,9 717,340,9 725,340,9 732,341,9 739,342,9 844,359,8 955,388,6 1022,411,5 226,402,6 241,397,6 248,395,7 256,393,7 263,390,7 271,388,7 278,386,7 286,384,7 293,382,7 300,380,7 308,378,7 494,346,9 501,346,9 509,345,9 516,345,9 524,344,9 531,344,9 539,343,9 546,343,9 553,342,9 561,342,9 568,342,9 576,342,9 583,342,9 591,342,9 598,342,9 605,342,9 613,342,9 620,342,9 628,342,9 635,342,9 643,342,9 650,343,9 658,343,9 665,343,9 672,344,9 680,344,9 687,345,9 695,345,9 702,346,9 710,347,9 717,347,9 725,348,9 732,349,9 858,370,8 933,389,7 1022,418,5 1030,421,5 241,405,6 248,403,7 256,400,7 263,398,7 271,396,7 278,394,7 286,392,7 293,390,7 300,388,7 308,386,7 315,384,7 323,382,7 330,381,8 509,353,9 516,352,9 524,352,9 531,351,9 539,351,9 568,350,9 576,350,9 583,349,9 591,349,9 598,349,9 605,349,9 613,349,9 620,349,9 628,350,9 635,350,9 643,350,9 650,350,9 658,351,9 665,351,9 672,352,9 680,352,9 687,353,9 695,353,9 702,354,9 710,354,9 717,355,9 725,356,9 732,357,9 940,399,7 1000,418,6 241,413,6 248,410,7 256,408,7 263,406,7 271,404,7 278,402,7 286,400,7 293,398,7 300,396,7 308,394,7 315,392,7 323,390,7 330,388,8 338,387,8 576,357,9 583,357,9 591,357,9 598,357,9 605,357,9 613,357,9 620,357,9 628,357,9 635,358,9 643,358,9 650,358,9 658,358,9 665,359,9 672,359,9 680,360,9 687,360,9 695,361,9 702,362,9 710,362,9 717,363,9 725,364,9 925,403,7 940,407,7 992,423,6 1000,426,6 241,420,6 248,418,7 256,416,7 263,414,7 271,412,7 278,409,7 286,407,7 293,405,7 300,403,7 308,402,7 315,400,7 323,398,7 330,396,8 338,394,8 583,365,9 591,365,9 598,365,9 605,365,9 613,365,9 620,365,9 628,365,9 635,365,9 643,366,9 650,366,9 658,366,9 665,367,9 672,367,9 680,368,9 687,368,9 695,369,9 702,369,9 710,370,9 717,371,9 829,387,8 933,413,7 948,417,7 970,424,6 978,426,6 985,429,6 992,431,6 1000,434,6 233,430,6 241,428,6 248,426,7 256,424,7 263,421,7 271,419,7 278,417,7 286,415,7 293,413,7 300,411,7 308,409,7 315,407,7 323,406,7 330,404,8 338,402,8 583,373,9 591,373,9 598,373,9 605,373,9 613,373,9 620,373,9 628,373,9 635,373,9 643,373,9 650,374,9 658,374,9 665,374,9 672,375,9 680,375,9 687,376,9 695,376,9 702,377,9 933,420,7 940,422,7 970,432,6 978,434,6 985,436,6 992,439,6 1000,441,6 226,441,6 233,438,6 241,436,6 248,434,7 256,431,7 263,429,7 271,427,7 278,425,7 286,423,7 293,421,7 300,419,7 308,417,7 315,415,7 323,413,7 330,412,8 338,410,8 345,408,8 353,407,8 360,405,8 583,380,9 591,380,9 598,380,9 605,380,9 613,380,9 620,381,9 628,381,9 635,381,9 643,381,9 650,381,9 658,382,9 665,382,9 672,383,9 680,383,9 687,384,9 695,384,9 940,430,7 948,432,7 955,435,6 978,442,6 985,444,6 992,447,6 1015,454,6 1059,471,5 1082,480,4 226,448,6 233,446,6 241,444,6 248,441,7 256,439,7 263,437,7 271,435,7 278,433,7 286,431,7 293,429,7 300,427,7 308,425,7 315,423,7 323,421,7 330,419,8 338,418,8 345,416,8 353,414,8 360,413,8 367,411,8 375,410,8 382,409,8 390,407,8 591,388,9 598,388,9 605,388,9 613,388,9 620,388,9 628,388,9 635,389,9 643,389,9 650,389,9 658,390,9 665,390,9 672,390,9 680,391,9 687,391,9 695,392,9 948,440,7 955,442,6 992,454,6 1067,482,5 1074,485,4 1082,488,4 1089,491,4 1097,494,4 1104,497,4 226,456,6 233,454,6 241,451,6 248,449,7 256,447,7 263,445,7 271,443,7 278,440,7 286,438,7 293,436,7 300,434,7 308,433,7 315,431,7 323,429,7 330,427,8 338,425,8 345,424,8 353,422,8 360,421,8 367,419,8 375,418,8 382,416,8 390,415,8 397,414,8 591,396,9 598,396,9 605,396,9 613,396,9 620,396,9 628,396,9 635,396,9 643,397,9 650,397,9 658,397,9 665,398,9 672,398,9 680,399,9 687,399,9 955,450,6 1067,490,5 1089,499,4 1097,502,4 1104,505,4 1111,508,4 1126,515,3 1134,518,3 1149,525,3 233,461,6 241,459,6 248,457,7 256,455,7 263,452,7 271,450,7 278,448,7 286,446,7 293,444,7 300,442,7 308,440,7 315,439,7 323,437,7 330,435,8 338,433,8 345,432,8 353,430,8 360,428,8 367,427,8 375,425,8 382,424,8 390,423,8 397,421,8 405,420,8 598,404,9 605,404,9 613,404,9 620,404,9 628,404,9 635,404,9 643,404,9 650,405,9 658,405,9 665,405,9 672,406,9 680,406,9 687,407,9 695,407,9 970,463,6 978,465,6 1037,486,5 1082,503,4 1089,507,4 1097,510,4 1104,513,4 1111,516,4 1119,520,4 241,467,6 248,465,7 256,462,7 263,460,7 271,458,7 278,456,7 286,454,7 293,452,7 300,450,7 308,448,7 315,446,7 323,444,7 330,443,8 338,441,8 345,439,8 353,438,8 360,436,8 367,435,8 375,433,8 382,432,8 390,430,8 397,429,8 598,411,9 605,411,9 613,411,9 620,412,9 628,412,9 635,412,9 643,412,9 650,412,9 658,413,9 665,413,9 672,414,9 680,414,9 687,415,9 695,415,9 1007,483,6 1030,491,5 1119,527,4 1126,531,3 241,475,6 248,472,7 256,470,7 263,468,7 271,466,7 278,464,7 286,462,7 293,460,7 300,458,7 308,456,7 315,454,7 323,452,7 330,450,8 338,449,8 345,447,8 353,445,8 360,444,8 367,442,8 375,441,8 382,440,8 390,438,8 598,419,9 605,419,9 613,419,9 620,419,9 628,419,9 635,420,9 643,420,9 650,420,9 658,421,9 665,421,9 672,421,9 680,422,9 687,422,9 695,423,9 248,480,7 256,478,7 263,476,7 271,474,7 278,471,7 286,469,7 293,467,7 300,466,7 308,464,7 315,462,7 323,460,7 330,458,8 338,457,8 345,455,8 353,453,8 360,452,8 367,450,8 375,449,8 382,447,8 591,427,9 598,427,9 605,427,9 613,427,9 620,427,9 628,427,9 635,427,9 643,428,9 650,428,9 658,428,9 665,429,9 672,429,9 680,430,9 687,430,9 695,431,9 1052,515,5 1059,518,5 1067,521,5 1097,533,4 248,488,7 256,486,7 263,483,7 271,481,7 278,479,7 286,477,7 293,475,7 300,473,7 308,471,7 315,470,7 323,468,7 330,466,8 338,464,8 345,463,8 353,461,8 360,459,8 367,458,8 375,456,8 382,455,8 591,435,9 598,435,9 605,435,9 613,435,9 620,435,9 628,435,9 635,435,9 643,435,9 650,436,9 658,436,9 665,436,9 672,437,9 680,437,9 687,438,9 695,439,9 725,441,9 732,442,9 1030,514,5 1037,517,5 1044,520,5 1052,523,5 1059,525,5 1067,528,5 1097,541,4 1104,544,4 263,491,7 271,489,7 278,487,7 286,485,7 293,483,7 300,481,7 308,479,7 315,477,7 323,475,7 330,474,8 338,472,8 345,470,8 353,469,8 360,467,8 367,466,8 375,464,8 382,463,8 591,442,9 598,442,9 605,442,9 613,442,9 620,443,9 628,443,9 635,443,9 643,443,9 650,443,9 658,444,9 665,444,9 672,445,9 680,445,9 687,446,9 717,448,9 725,449,9 732,450,9 1022,519,5 1030,522,5 1037,525,5 1044,527,5 1052,530,5 1059,533,5 1067,536,5 1074,539,4 1082,542,4 1097,549,4 1104,552,4 1111,555,4 271,497,7 278,495,7 286,493,7 293,491,7 300,489,7 308,487,7 315,485,7 323,483,7 330,481,8 338,480,8 345,478,8 353,477,8 360,475,8 367,473,8 375,472,8 382,471,8 591,450,9 598,450,9 605,450,9 613,450,9 620,450,9 628,450,9 635,451,9 643,451,9 650,451,9 658,452,9 665,452,9 672,452,9 680,453,9 717,456,9 725,457,9 732,458,9 1022,527,5 1030,530,5 1037,532,5 1044,535,5 1052,538,5 1059,541,5 1067,544,5 1074,547,4 1082,550,4 1089,553,4 1097,556,4 1104,560,4 1111,563,4 271,505,7 278,503,7 286,500,7 293,498,7 300,497,7 308,495,7 315,493,7 323,491,7 330,489,8 338,488,8 345,486,8 353,484,8 360,483,8 367,481,8 375,480,8 598,458,9 605,458,9 613,458,9 620,458,9 628,458,9 635,458,9 643,459,9 650,459,9 658,459,9 665,460,9 672,460,9 717,464,9 725,465,9 1000,527,6 1007,529,6 1015,532,6 1022,535,5 1030,537,5 1037,540,5 1044,543,5 1052,546,5 1059,549,5 1067,552,5 1074,555,4 1082,558,4 1089,561,4 1097,564,4 1104,567,4 1111,571,4 1119,574,4 271,512,7 278,510,7 286,508,7 293,506,7 300,504,7 308,502,7 315,501,7 323,499,7 330,497,8 338,495,8 345,494,8 353,492,8 360,490,8 367,489,8 375,488,8 605,466,9 613,466,9 620,466,9 628,466,9 635,466,9 643,466,9 650,467,9 658,467,9 665,467,9 672,468,9 680,468,9 717,472,9 725,472,9 992,532,6 1000,534,6 1007,537,6 1015,540,6 1022,542,5 1030,545,5 1037,548,5 1044,551,5 1052,554,5 1059,557,5 1067,559,5 1074,562,4 1082,566,4 1089,569,4 1097,572,4 1104,575,4 1111,578,4 1119,582,4 1126,585,3 271,520,7 278,518,7 286,516,7 293,514,7 300,512,7 308,510,7 315,508,7 323,507,7 330,505,8 338,503,8 345,501,8 353,500,8 605,473,9 613,474,9 620,474,9 628,474,9 635,474,9 643,474,9 650,475,9 658,475,9 665,475,9 672,476,9 717,479,9 725,480,9 992,540,6 1000,542,6 1007,545,6 1015,547,6 1022,550,5 1030,553,5 1037,556,5 1044,558,5 1052,561,5 1059,564,5 1067,567,5 1074,570,4 1082,573,4 1089,576,4 1097,580,4 1104,583,4 1111,586,4 1119,589,4 1126,593,3 1134,596,3 1141,600,3 271,528,7 278,526,7 286,524,7 293,522,7 300,520,7 308,518,7 315,516,7 323,514,7 330,513,8 338,511,8 345,509,8 605,481,9 613,481,9 620,481,9 628,482,9 635,482,9 643,482,9 650,482,9 658,483,9 665,483,9 992,547,6 1000,550,6 1007,553,6 1015,555,6 1022,558,5 1030,561,5 1037,563,5 1044,566,5 1052,569,5 1059,572,5 1067,575,5 1074,578,4 1082,581,4 1089,584,4 1097,587,4 1104,591,4 1111,594,4 1119,597,4 1126,600,3 1134,604,3 263,538,7 271,536,7 278,534,7 286,532,7 293,530,7 300,528,7 308,526,7 315,524,7 323,522,7 330,520,8 338,519,8 345,517,8 605,489,9 613,489,9 620,489,9 628,489,9 635,489,9 643,490,9 650,490,9 658,490,9 665,491,9 992,555,6 1000,558,6 1007,560,6 1015,563,6 1022,566,5 1030,568,5 1037,571,5 1044,574,5 1052,577,5 1059,580,5 1067,583,5 1074,586,4 1082,589,4 1089,592,4 1097,595,4 1104,598,4 1111,602,4 1119,605,4 1126,608,3 1134,612,3 1141,615,3 263,546,7 271,543,7 278,541,7 286,539,7 293,537,7 300,535,7 308,533,7 315,532,7 323,530,7 330,528,8 338,526,8 613,497,9 620,497,9 628,497,9 635,497,9 643,497,9 650,498,9 658,498,9 992,563,6 1000,566,6 1007,568,6 1015,571,6 1022,573,5 1030,576,5 1037,579,5 1044,582,5 1052,585,5 1059,588,5 1067,591,5 1074,594,4 1082,597,4 1089,600,4 1097,603,4 1104,606,4 1111,609,4 1119,613,4 1126,616,3 1134,619,3 263,553,7 271,551,7 278,549,7 286,547,7 293,545,7 300,543,7 308,541,7 315,539,7 323,538,7 330,536,8 620,505,9 628,505,9 635,505,9 643,505,9 650,506,9 1000,573,6 1007,576,6 1015,579,6 1022,581,5 1030,584,5 1067,598,5 1074,601,4 1082,604,4 1089,607,4 1097,611,4 1104,614,4 1111,617,4 1119,620,4 1126,624,3 1134,627,3 263,561,7 271,559,7 278,557,7 286,555,7 293,553,7 300,551,7 308,549,7 315,547,7 323,545,7 330,544,8 620,512,9 992,579,6 1000,581,6 1007,584,6 1074,609,4 1082,612,4 1089,615,4 1097,618,4 1104,622,4 1111,625,4 1119,628,4 1126,631,3 263,569,7 271,567,7 278,565,7 286,563,7 293,561,7 300,559,7 308,557,7 315,555,7 1089,623,4 1097,626,4 1104,629,4 1111,633,4 1119,636,4 1126,639,3 256,579,7 263,577,7 271,574,7 278,572,7 286,570,7 293,568,7 300,566,7 308,564,7 315,563,7 1097,634,4 1104,637,4 1111,640,4 1119,644,4 256,587,7 263,584,7 271,582,7 278,580,7 286,578,7 293,576,7 256,594,7 263,592,7 271,590,7 278,588,7 286,586,7 1111,656,4 1119,659,4 256,602,7 263,600,7 271,598,7 278,596,7 256,610,7 263,608,7 271,605,7';
const GLOBE_PINS=[ // symbol, label, dot x,y, label x,y, anchor
 ['^IXIC','NASDAQ',251,258,232,176,'end'],['^GSPC','S&P 500',251,258,150,250,'end'],['^DJI','Dow Jones',251,258,232,322,'end'],
 ['^FTSE','FTSE 100',541,163,492,96,'middle'],['^GDAXI','DAX',575,168,626,84,'middle'],['^FCHI','CAC 40',550,174,600,238,'start'],
 ['000001.SS','Shanghai',1017,320,980,250,'end'],['^KS11','Korea',1039,302,1080,226,'middle'],['^HSI','HSI',988,346,950,356,'end'],
 ['^N225','Nikkei 225',1088,329,1172,388,'end'],['^KLSE','Malaysia',940,409,905,438,'end'],['^STI','Singapore',948,419,990,500,'middle'],
 ['^AXJO','ASX 200',1133,633,1172,566,'end']];
function globeSVG(world, sectors){
  const by={}; (world||[]).forEach(w=>by[w.symbol]=w);
  const op=['0','.06','.1','.14','.18','.22','.27','.32','.38','.45'];
  let d='';
  GLOBE_DOTS.split(' ').forEach(p=>{const [x,y,a]=p.split(',');d+=`<circle cx="${x}" cy="${y}" r="2.6" fill-opacity="${op[a]}"/>`;});
  let pins='';
  // 2026-10-19 owner: same globe, but the labels are SECTORS (energy, utilities, staples…) instead of world indices.
  // Sectors have no country → 11 evenly spread slots, best performer first; dot above each name.
  const slots=[[270,165],[450,145],[630,145],[810,145],[980,170],[300,330],[520,330],[740,330],[960,330],[410,520],[830,520]];  // every dot ≥ 25px inside the globe's top curve
  const short={'Communication Services':'Comm. Services','Consumer Discretionary':'Cons. Discretionary'};
  (sectors||[]).slice(0,slots.length).forEach((w,i)=>{
    const [lx,ly]=slots[i]; const up=w.change_pct>=0, col=up?'var(--grn)':'var(--red)';
    let nm=String(w.name||w.symbol).replace(/ \(.*\)$/,''); nm=short[nm]||nm;
    pins+=`<circle cx="${lx}" cy="${ly-34}" r="7" fill="${col}"><title>${esc(w.name)} (${esc(w.symbol)})</title></circle>
      <text x="${lx}" y="${ly}" text-anchor="middle" class="gl-n">${esc(nm)}</text>
      <text x="${lx}" y="${ly+26}" text-anchor="middle" class="gl-p" fill="${col}">${up?'+':''}${w.change_pct.toFixed(2)}%</text>`;
  });
  return `<svg class="globe" viewBox="0 0 1200 680" role="img" aria-label="Sectors today">
    <defs><radialGradient id="glg" cx="50%" cy="0%" r="80%"><stop offset="0" stop-color="#ffffff" stop-opacity=".09"/>
      <stop offset="1" stop-color="#ffffff" stop-opacity="0"/></radialGradient></defs>
    <path d="M-40 216 L0 195 L40 175 L80 156 L120 139 L160 123 L200 109 L240 96 L280 84 L320 74 L360 65 L400 57 L440 51 L480 46 L520 43 L560 41 L600 40 L640 41 L680 43 L720 46 L760 51 L800 57 L840 65 L880 74 L920 84 L960 96 L1000 109 L1040 123 L1080 139 L1120 156 L1160 175 L1200 195 L1240 216 L1240 680 L-40 680 Z" fill="url(#glg)"/>
    <path d="M-40 216 L0 195 L40 175 L80 156 L120 139 L160 123 L200 109 L240 96 L280 84 L320 74 L360 65 L400 57 L440 51 L480 46 L520 43 L560 41 L600 40 L640 41 L680 43 L720 46 L760 51 L800 57 L840 65 L880 74 L920 84 L960 96 L1000 109 L1040 123 L1080 139 L1120 156 L1160 175 L1200 195 L1240 216" fill="none" stroke="#ffffff" stroke-opacity=".10" stroke-width="1.5"/>
    <g fill="#ffffff">${d}</g>${pins}</svg>`;
}
async function loadMarketReview(){
  const el=$('#mktReview');
  let d;
  try{ d=await (await fetch('/api/market-review')).json(); }
  catch(e){ el.innerHTML='<div class="empty">Market review unavailable right now.</div>'; return; }
  const sectors=(d.sectors||[]).filter(w=>w.change_pct!=null);
  if(!sectors.length){ el.innerHTML='<div class="empty">No sector data available right now.</div>'; return; }
  el.innerHTML=globeSVG([], sectors);
}

// ---------- Today strip (Dashboard) ----------
// One glance at what matters right now, pulled from the same endpoints the
// Scenarios / Bursa Watch / Notable Voices tabs use — each card jumps there.
// 2026-11-14: pages hidden from the menu are not fetched (Scenarios 3 s, Voices) — their cards would link nowhere
function _navOn(p){ const t=document.querySelector('.navtab[data-page="'+p+'"]'); return !!t&&getComputedStyle(t).display!=='none'; }
async function loadToday(){
  const box=$('#todayStrip');
  const [cat,bl,nv]=await Promise.all([
    _navOn('scenario')?fetch('/api/scenario/catalog').then(r=>r.json()).catch(()=>null):Promise.resolve(null),
    window.__MKT!=='MY'?Promise.resolve(null):fetch('/api/bursa-live').then(r=>r.json()).catch(()=>null),
    _navOn('voices')?fetch('/api/voices').then(r=>r.json()).catch(()=>null):Promise.resolve(null),
  ]);
  const go=p=>`onclick="document.querySelector('.navtab[data-page=&quot;${p}&quot;]').click()"`;
  let h='';
  const ctx=(cat&&cat.context)||{}, rd=ctx.readings||{};
  const rec=(ctx.recent||[])[0];
  if(rec){
    const ev=((cat.events||[]).find(e=>e.key===rec.event)||{});
    h+=`<div class="scnlive" ${go('scenario')}><div class="k">● ${esc(t('today.justHappened'))} · ${rec.days_ago}d</div>
      <div class="t">${esc(ev.emoji||'')} ${esc(rec.detail)}</div><div class="d">${esc(t('today.seeHistory'))} →</div></div>`;
  }
  if(bl&&bl.klci&&window.__MKT==='MY'){
    const k=bl.klci;
    h+=`<div class="scnread" style="cursor:pointer" ${go('bursawatch')}><div class="k">FBM KLCI</div>
      <div class="t">${fmt(k.level)} <span class="${k.chg_pct>=0?'g':'r'}" style="font-size:13px">${k.chg_pct>=0?'+':''}${k.chg_pct}%</span></div>
      <div class="d">${bl.gainers&&bl.gainers[0]?`${esc(t('today.topGainer'))}: <b>${esc(bl.gainers[0].name)}</b> +${bl.gainers[0].chg_pct}%`:''}</div></div>`;
  }
  if(rd.vix!=null) h+=`<div class="scnread" style="cursor:pointer" ${go('scenario')}><div class="k">VIX</div>
    <div class="t ${rd.vix>=30?'r':rd.vix>=20?'a':'g'}">${rd.vix}</div><div class="d">${esc(t(rd.vix>=30?'today.vixPanic':rd.vix>=20?'today.vixElev':'today.vixCalm'))}</div></div>`;
  const nvFresh=nv&&nv.cached&&nv.cached.generated&&(Date.now()-new Date(nv.cached.generated).getTime())<12*3600e3;
  const top=nvFresh&&(nv.cached.top_tickers||[]).slice(0,3);
  h+=`<div class="scnread" style="cursor:pointer" ${go('voices')}><div class="k">${esc(t('nav.voices'))}</div>
    ${top&&top.length?`<div class="t" style="font-size:14px">${top.map(x=>`<span class="${x.bullish>x.bearish?'g':x.bearish>x.bullish?'r':''}">${esc(x.symbol)}</span>`).join(' · ')}</div>
      <div class="d">${esc(t('today.mostMentioned'))} — ${esc((top[0].people||[]).join(', '))}</div>`
    :`<div class="t" style="font-size:14px">${esc(t('today.scanVoices'))}</div><div class="d">Trump · Musk · Buffett · Jensen Huang…</div>`}</div>`;
  box.innerHTML=h||'<div class="empty">—</div>';
}

loadToday();
loadMarketReview();
loadPortfolio();
loadAllocation();

setInterval(loadPortfolio,30000);   // full broker re-sync, real MooMoo call
setInterval(tickQuotes,2000);       // fast price tick — real quotes, flickers the UI
setInterval(()=>{
  if(pulseLoaded && !$('#page-pulse').classList.contains('hidden')){loadPulse();loadMacroTracker();}
  if(!$('#page-pm').classList.contains('hidden'))loadPmgr();
},90000);
 // market pulse: real headlines, refreshed every 90s while the tab is open

// ---------- 2026-10-11: ONE page, market filter (US / Malaysia / Hong Kong) ----------
// Each market keeps its own terminal + data (paper trades, track record, history, risk, scans). The filter just
// switches which one this page talks to — records are never merged, so nothing can mix.
(async function(){
  let i={market:'US',label:'🇺🇸 US'};
  try{ i=await (await fetch('/api/instance')).json()||i; }catch(e){}
  const mk=(i.market||'US');
  const MK=[['US','🇺🇸','US',''],['MY','🇲🇾','Malaysia','mk/my/'],['HK','🇭🇰','Hong Kong','mk/hk/']];
  const b=document.getElementById('mkFlags');
  if(b){ b.innerHTML=MK.map(([k,f,l])=>`<button class="mkf${k===mk?' on':''}" data-mk="${k}" title="${l}" aria-label="${l}">${f}</button>`).join('');
    b.querySelectorAll('.mkf').forEach(x=>x.onclick=()=>{ const m=MK.find(z=>z[0]===x.dataset.mk);
      if(m[0]===mk) return;
      location.href=location.protocol+'//'+location.hostname+':8777/'+m[3]; }); }
  document.title='XANTHUM · '+(i.label||mk);
  const drop=sel=>document.querySelectorAll(sel).forEach(e=>e.remove());
  if(mk!=='MY') drop('.navtab[data-page="bursawatch"],#page-bursawatch');       // Bursa Watch = Malaysia only
  if(mk!=='US') drop('.navtab[data-page="voices"]');   // Voices = US only (Grok preview shows in every market)
  const sm=document.getElementById('scanMarket'); if(sm){ sm.value=mk; [...sm.options].forEach(x=>{ if(x.value!==mk) x.remove(); }); }
  const pm=document.getElementById('ptMarket'); if(pm){ pm.value=mk; pm.style.display='none'; }
  // remember which page you were on, so switching market keeps you on the same page
  document.querySelectorAll('.navtab').forEach(t=>t.addEventListener('click',()=>{ try{localStorage.setItem('xPage',t.dataset.page);}catch(e){} }));
  try{ if(!localStorage.getItem('xSigDef')){ localStorage.setItem('xSigDef','1'); localStorage.setItem('xPage','signals'); } }catch(e){}
  try{ const p=localStorage.getItem('xPage'); const t=p&&document.querySelector('.navtab[data-page="'+p+'"]');
    // 2026-10-28: on a phone, a page saved on the desktop (Calendar, Charts, Voices, Grok, Lab…) is hidden -> blank screen
    const phoneOk=['dash','signals','pm','scan','research','pulse','paper','history','bursawatch'];
    const phone=window.matchMedia&&matchMedia('(max-width:700px)').matches;
    if(t&&p!=='dash'&&(!phone||phoneOk.includes(p))) t.click(); }catch(e){}
})();

// 2026-10-03: keyboard shortcut — press "/" anywhere to jump to Research and type a ticker.
document.addEventListener('keydown',e=>{
  if(e.target.matches('input,textarea,select')||e.metaKey||e.ctrlKey||e.altKey) return;
  if(e.key==='/'){ e.preventDefault(); const t=document.querySelector('.navtab[data-page="research"]'); if(t) t.click(); setTimeout(()=>{const i=$('#rTicker'); if(i) i.focus();},50); }
});

// 2026-10-03: Morning Scan horizon filter — All / Short-term (swing) / Long-term. Remembered between visits.
function setHz(h){ document.body.dataset.hz=h; document.querySelectorAll('#hzSeg button').forEach(b=>b.classList.toggle('on',b.dataset.hz===h)); try{localStorage.setItem('xHz',h);}catch(e){} }
document.addEventListener('click',e=>{ const b=e.target.closest('#hzSeg button'); if(b){ setHz(b.dataset.hz); if(b.dataset.hz==='long') runLongBerkshire(); } });
try{ setHz(localStorage.getItem('xHz')||'all'); }catch(e){ setHz('all'); }

// 2026-10-03: Scenarios merged under the "Voices · Prediction · Scenarios" nav tab (one menu item, two sub-tabs).
document.addEventListener('click',e=>{ const b=e.target.closest('.vpsSeg button'); if(!b) return;
  const p=b.dataset.vps; $('#page-voices').classList.toggle('hidden',p!=='voices'); $('#page-scenario').classList.toggle('hidden',p!=='scenario');
  if(p==='scenario' && !scnLoaded){scnLoaded=true;loadScenarioCatalog();}
  if(p==='voices' && !nvLoaded){nvLoaded=true;loadVoices();} });

// 2026-10-03: Strategy Search — target 70% win AND 20%+/yr; backtest table + LIVE paper record of the winner.
async function loadStrategySearch(){
  const box=$('#ssBox'); if(!box) return;
  let d; try{ d=await (await fetch('/api/strategy-search')).json(); }catch(e){ box.innerHTML=''; return; }
  const s=d.search||{}, L=d.live||{}, T=s.targets||{win_rate:70,cagr:20};
  const ok=(v,t)=>v!=null&&v>=t?'color:var(--grn)':'color:var(--red)';
  const pct=v=>v==null?'—':(v>0?'+':'')+v+'%';
  const live=`<div class="scnrow" style="gap:12px;flex-wrap:wrap;margin:8px 0 12px">
     <div class="scnread"><div class="k">Live strategy</div><div class="t" style="font-size:13px">${esc(L.strategy||'—')}</div><div class="d">since ${esc((L.since||'not started').slice(0,10))}</div></div>
     <div class="scnread"><div class="k">Win rate (target ${T.win_rate}%)</div><div class="t" style="${ok(L.win_rate,T.win_rate)}">${L.win_rate==null?'—':L.win_rate+'%'}</div><div class="d">${L.closed||0} closed · ${L.open||0} open</div></div>
     <div class="scnread"><div class="k">Profit on account</div><div class="t">${pct(L.account_return_pct)}</div><div class="d">$${(L.profit_usd||0).toLocaleString()}</div></div>
     <div class="scnread"><div class="k">Per year (target ${T.cagr}%)</div><div class="t" style="${ok(L.annualized_pct,T.cagr)}">${pct(L.annualized_pct)}</div><div class="d">${L.annualized_pct==null?'needs 30+ days':'annualized'}</div></div></div>
     ${L.enough_data?'':''}`;
  const rows=(s.results||[]).map(r=>{const i=r.in_sample||{},o=r.out_of_sample||{};return `<tr><td>${r.passes?'✅':'❌'}</td><td>${esc(r.strategy)}</td>
     <td style="${ok(i.win_rate,T.win_rate)}">${i.win_rate??'—'}%</td><td style="${ok(i.cagr,T.cagr)}">${pct(i.cagr)}</td><td>${i.max_dd??'—'}%</td>
     <td style="${ok(o.win_rate,T.win_rate)}">${o.win_rate??'—'}%</td><td style="${ok(o.cagr,T.cagr)}">${pct(o.cagr)}</td><td>${o.max_dd??'—'}%</td><td>${o.trades??''}</td></tr>`}).join('');
  box.innerHTML=`<div class="panel"><div class="scnrow"><div class="lbl" style="margin:0">Strategy Search · target ≥${T.win_rate}% win AND ≥${T.cagr}%/yr</div><span style="flex:1"></span>
     <button class="btn sm" id="ssRun">Re-run search</button></div>${live}
     <div class="tblwrap"><table style="font-size:12px"><thead><tr><th></th><th>Strategy</th><th>Win ${esc(s.from||'')}→2022</th><th>/yr</th><th>Worst</th><th>Win 2023→now</th><th>/yr</th><th>Worst</th><th>Trades</th></tr></thead><tbody>${rows||'<tr><td colspan="9" class="m">Not run yet — click Re-run search.</td></tr>'}</tbody></table></div>
     <div class="m" style="margin-top:6px">S&amp;P 500 over the same period: ${pct(s.spy_cagr)}/yr · ${esc(s.note||'')} Last run ${esc(s.at||'never')}.</div></div>`;
  $('#ssRun').onclick=async()=>{ $('#ssRun').disabled=true; $('#ssRun').textContent='running…';
    const j=await (await fetch('/api/strategy-search/run',{method:'POST'})).json(); poll(j.id,()=>{},()=>loadStrategySearch()); };
}
// ---------- Grok page: AI-brain picker + live fund tabs ----------
(function(){
  const $g=s=>document.getElementById(s);
  document.addEventListener('click',e=>{const b=e.target.closest('#gkDemo .gkTab');if(!b)return;
    document.querySelectorAll('#gkDemo .gkTab').forEach(x=>x.classList.toggle('on',x===b));
    const p=b.dataset.gk;document.querySelectorAll('#gkDemo .gkPane').forEach(x=>x.classList.toggle('on',x.dataset.gkp===p));
    const live=$g('gkLive');if(live)live.style.display=p==='live'?'block':'none';
    if(p==='live'&&typeof loadFund==='function')loadFund();
    if(p==='brain')loadBrain();});
  async function loadBrain(){
    const box=$g('brainCards');if(!box)return;box.innerHTML='<div style="color:#888">Loading…</div>';
    let d;try{d=await (await fetch('/api/ai-brain')).json();}catch(e){box.innerHTML='<div style="color:#f66">Could not load ('+e+')</div>';return;}
    const esc=x=>String(x==null?'':x).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
    box.innerHTML=d.providers.map(p=>`<div class="gkCard" style="border:1px solid ${p.selected?'#fff':'#222'}">
      <h4>${p.selected?'● IN USE':'&nbsp;'}</h4><div class="gkBig" style="font-size:17px">${esc(p.label)}</div>
      <div style="color:#8a8a93;font-size:12px;margin-bottom:8px">model ${esc(p.model)}</div>
      <div class="gkRow"><span>Good at</span><span style="text-align:right">${esc(p.good)}</span></div>
      <div class="gkRow"><span>Watch</span><span style="text-align:right">${esc(p.watch)}</span></div>
      <div class="gkRow"><span>Key</span><span class="${p.has_key?'gkPos':'gkAmb'}">${p.has_key?'✓ saved':'not set'}</span></div>
      <div style="display:flex;gap:6px;margin-top:10px"><input data-bk="${p.id}" type="password" placeholder="paste API key" style="flex:1;background:#0c0c0e;border:1px solid #2a2a2e;color:#ddd;border-radius:8px;padding:6px 8px;font-size:12px">
        <button data-bsave="${p.id}" class="gkTab" style="padding:5px 10px">Save</button></div>
      <div style="display:flex;gap:6px;margin-top:8px">
        <button data-buse="${p.id}" class="gkTab ${p.selected?'on':''}" style="flex:1">${p.selected?'In use':'Use this'}</button>
        <button data-btest="${p.id}" class="gkTab" style="flex:1" ${p.has_key?'':'disabled'}>Test</button></div>
      <div data-bmsg="${p.id}" style="font-size:11.5px;color:#9a9aa2;margin-top:6px;min-height:14px"><a href="${esc(p.get_key)}" target="_blank" style="color:#8ab4ff">get a key</a></div></div>`).join('');
    $g('brainNote').textContent=(d.agent_on?'Live analyst is ON':'Live analyst is OFF (GROK_ANALYST=0 in .env) — choosing a brain is saved for when you switch it on')+' · the Talk / Chat tabs stay a scripted demo.';
  }
  document.addEventListener('click',async e=>{
    const t=e.target;const post=(u,b)=>fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)}).then(r=>r.json());
    const msg=(id,txt,ok)=>{const m=document.querySelector(`[data-bmsg="${id}"]`);if(m){m.textContent=txt;m.style.color=ok?'#5fd38d':'#ff8a8a';}};
    if(t.dataset.buse){const r=await post('/api/ai-brain/select',{provider:t.dataset.buse});if(r.ok)loadBrain();else msg(t.dataset.buse,r.error,false);}
    else if(t.dataset.bsave){const id=t.dataset.bsave,inp=document.querySelector(`[data-bk="${id}"]`);const r=await post('/api/ai-brain/key',{provider:id,key:inp.value});
      if(r.ok){inp.value='';loadBrain();}else msg(id,r.error,false);}
    else if(t.dataset.btest){const id=t.dataset.btest;msg(id,'testing…',true);const r=await post('/api/ai-brain/test',{provider:id});
      msg(id,r.ok?('✓ works — '+(r.reply||'').slice(0,40)):('✗ '+(r.error||r.reply||'failed')),r.ok);}
  });
})();

</script>
<script>
/* 2026-10-25 — XANTHUM app: notification inbox, Web Push, quick stock search */
(function(){
const NB={items:[],filter:'all',last:'',first:true};
const NE=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const ago=t=>{const d=(Date.now()-new Date(t).getTime())/60000;return d<1?'now':d<60?Math.round(d)+'m':d<1440?Math.round(d/60)+'h':Math.round(d/1440)+'d'};
// 2026-10-28: badge = unread alerts that arrived since you last opened Alerts (was every unread alert ever → stuck at 99+)
function badge(){ let seen=''; try{ seen=localStorage.getItem('xAlSeen')||''; }catch(_){}
  const n=NB.items.filter(x=>!x.read&&x.at>seen).length;
  const b=document.getElementById('bellN'); if(b){ b.textContent=n>99?'99+':n; b.classList.toggle('hidden',!n); }
  const mb=document.getElementById('mbN'); if(mb){ mb.textContent=n>99?'99+':n; mb.classList.toggle('hidden',!n); } return n; }
async function nload(){
  let r; try{ r=await (await fetch('/api/notifications?limit=150')).json(); }catch(_){ return; }
  const fresh=(r.items||[]).filter(x=>NB.last&&x.at>NB.last);
  NB.items=(r.items||[]).filter(x=>!/EARNINGS|INSIDER|ACTIVIST|13D|FORM 4|DIRECTOR/i.test((x.title||'')+' '+(x.desk||''))); if(NB.items.length) NB.last=NB.items[0].at;
  const n=badge();
  document.title=(n?'('+n+') ':'')+'XANTHUM — AI Investment Terminal';
  /* 2026-11-10 owner: no pop-up toasts — the bell badge is enough */
  NB.first=false; NB.push=r.push||{};
  if(document.getElementById('inbox').classList.contains('open')) render();
}
function toast(x){ const t=document.createElement('div'); t.className='toast';
  t.innerHTML='<b>'+NE(x.desk)+' · '+NE(x.title)+'</b>'+NE(x.body||''); t.onclick=()=>{inboxToggle(true,x.id);t.remove();};
  document.getElementById('toasts').appendChild(t); setTimeout(()=>t.remove(),9000); }
const DESK_COL={'Urgent':'#ff4d4f','Morning Scan':'#c6f432','Insider Desk':'#ff8a3d','News Desk':'#5cc8ff','Holdings Watch':'#f2b90d','Macro Desk':'#b18cff','Bursa Desk':'#33d69f','Research':'#ff6fa8','Voices & Prediction':'#7ee0ff','Earnings':'#9aa3ad'};
const deskCol=d=>DESK_COL[d]||'#9aa0a6';
const deskAbbr=d=>(d||'X').split(/\s|&/).filter(Boolean).map(w=>w[0]).join('').slice(0,2).toUpperCase();
const cleanTx=t=>String(t||'').replace(/^\[[^\]]{1,12}\]\s*/,'');
function dayLabel(t){ const d=new Date(t), n=new Date(); const y=new Date(n); y.setDate(n.getDate()-1);
  return d.toDateString()===n.toDateString()?'Today':d.toDateString()===y.toDateString()?'Yesterday':d.toLocaleDateString(undefined,{weekday:'short',day:'numeric',month:'short'}); }
function render(){
  const desks=['all'].concat([...new Set(NB.items.map(x=>x.desk))].sort((a,b)=>(b==='Urgent')-(a==='Urgent')));
  document.getElementById('ibF').innerHTML=desks.map(d=>'<span class="'+(NB.filter===d?'on':'')+'" data-d="'+NE(d)+'">'+(d==='all'?'All':NE(d))+'</span>').join('');
  document.querySelectorAll('#ibF span').forEach(e=>e.onclick=()=>{NB.filter=e.dataset.d;render();});
  const L=NB.items.filter(x=>NB.filter==='all'||x.desk===NB.filter);
  let lastDay='', h='';
  L.forEach(x=>{ const dl=dayLabel(x.at); if(dl!==lastDay){ h+='<div class="ibDay">'+dl+'</div>'; lastDay=dl; }
    h+='<div class="ibCard'+(x.read?'':' unread')+'" data-id="'+x.id+'"><div class="ibDot" style="background:'+deskCol(x.desk)+'">'+deskAbbr(x.desk)+'</div><div class="ibC">'+
      '<div class="ibTop"><span>'+NE(x.desk)+(x.market?' · '+NE(x.market):'')+'</span><span class="t">'+ago(x.at)+'</span></div>'+
      '<div class="ibT">'+NE(cleanTx(x.title).replace(/^(URGENT RED FLAG|MUST-LOOK)\s*[—-]\s*/i,''))+'</div>'+(x.body?'<div class="ibP">'+NE(x.body)+'</div>':'')+'</div></div>'; });
  document.getElementById('ibList').innerHTML=h||'<div class="m" style="padding:18px;text-align:center">No alerts yet — they appear here the moment XANTHUM sends them.</div>';
  document.querySelectorAll('.ibCard').forEach(e=>e.onclick=()=>openAlert(e.dataset.id));
  pushPanel();
}
function fmtAlert(t,tickers){ const tk=new Set(tickers||[]);
  const rows=cleanTx(t).split(/\n+/).map(l=>l.trim()).filter(Boolean).slice(1).map(l=>{
    const only=l.match(/^(?:🔗\s*)?(https?:\/\/\S+)$/);
    if(only){ let h='source'; try{h=new URL(only[1]).hostname.replace(/^www\./,'').replace(/^news\.google\.com$/,'Google News')}catch(_){}
      return '<p><a class="src" href="'+NE(only[1])+'" target="_blank" rel="noopener">Read on '+NE(h)+' ↗</a></p>'; }
    let e=NE(l).replace(/(https?:\/\/[^\s<]+)/g,u=>{let h='link';try{h=new URL(u.replace(/&amp;/g,'&')).hostname.replace(/^www\./,'')}catch(_){}return '<a href="'+u+'" target="_blank" rel="noopener">'+h+' ↗</a>';})
      .replace(/\$([A-Z][A-Z0-9.\-]{0,9})\b/g,(m,s)=>'<a class="tk" href="#" data-t="'+s+'">$'+s+'</a>');
    const head=/^[A-Z][A-Z &/·\-]{3,40}:?$/.test(l)||/:$/.test(l)&&l.length<40;
    return '<p'+(head?' class="h"':'')+'>'+e+'</p>'; });
  const SHOW=6; if(rows.length<=SHOW+1) return rows.join('');
  return rows.slice(0,SHOW).join('')+'<details class="more"><summary>Show all details ('+(rows.length-SHOW)+' more lines)</summary>'+rows.slice(SHOW).join('')+'</details>'; }
window.openAlert=id=>{ const x=NB.items.find(i=>i.id===id); if(!x) return; NB.open=id; if(!x.read) markRead([id]);
  const el=document.getElementById('ibDetail'); const tks=(x.tickers||[]).slice(0,4);
  el.innerHTML='<div class="ibDH"><button class="ibIco" onclick="closeAlert()" aria-label="Back"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M15 18l-6-6 6-6"/></svg></button><b style="font-size:15px">'+NE(x.desk)+'</b></div>'+
   '<div class="ibDB"><div class="meta"><span class="chip" style="background:'+deskCol(x.desk)+'">'+NE(x.desk)+'</span><span>'+NE(x.market||'')+'</span><span>'+new Date(x.at).toLocaleString(undefined,{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})+'</span></div>'+
   '<h3>'+NE(cleanTx(x.title))+'</h3>'+(fmtAlert(x.text,x.tickers)||'<p>'+NE(x.body||'')+'</p>')+'</div>'+
   '<div class="ibDF">'+
   (tks.length?'<div class="row">'+tks.map(t=>'<button data-t="'+NE(t)+'">Research '+NE(t)+'</button>').join('')+'</div>':'')+'</div>';
  el.classList.add('on');
  el.querySelectorAll('[data-t]').forEach(b=>b.onclick=ev=>{ ev.preventDefault(); closeAlert(); inboxToggle(false); openStock(b.dataset.t); }); };
window.openPdf=url=>{ let v=document.getElementById('pdfView'); if(v) v.remove();
  v=document.createElement('div'); v.id='pdfView';
  v.style.cssText='position:fixed;inset:0;z-index:500;background:#000;display:flex;flex-direction:column;padding-top:env(safe-area-inset-top)';
  v.innerHTML='<div style="display:flex;align-items:center;gap:12px;padding:10px 14px;border-bottom:1px solid #222"><button id="pdfX" style="background:#fff;color:#000;border:0;border-radius:8px;padding:9px 16px;font-weight:600;font-size:14px">Close</button><span style="flex:1"></span><a href="'+url+'" target="_blank" rel="noopener" style="color:#9aa0a6;font-size:13px">Open in browser</a></div>'+
   '<div id="pdfPages" style="flex:1;overflow:auto;-webkit-overflow-scrolling:touch;background:#1a1b1e;padding:10px 0"><div style="color:#9aa0a6;font-size:13px;text-align:center;padding:40px 0">Loading report…</div></div>';
  document.body.appendChild(v); const x=()=>{ v.remove(); }; v.querySelector('#pdfX').onclick=x;
  /* 2026-10-28: draw pages with pdf.js — a PDF inside an <iframe> renders BLANK in the iPhone home-screen app */
  const box=v.querySelector('#pdfPages');
  const fail=()=>{ box.innerHTML='<iframe src="'+url+'" style="width:100%;height:100%;border:0;background:#fff"></iframe>'; box.style.padding='0'; };
  const lib=()=>window.pdfjsLib?Promise.resolve(window.pdfjsLib):new Promise((ok,no)=>{ const sc=document.createElement('script');
    sc.src='https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js'; sc.onload=()=>{ try{ window.pdfjsLib.GlobalWorkerOptions.workerSrc='https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js'; ok(window.pdfjsLib);}catch(e){no(e);} }; sc.onerror=no; document.head.appendChild(sc); });
  (async()=>{ try{
    const [pj,buf]=await Promise.all([lib(), fetch(url).then(r=>{ if(!r.ok) throw new Error(r.status); return r.arrayBuffer(); })]);
    const doc=await pj.getDocument({data:buf}).promise; if(!document.body.contains(v)) return;
    box.innerHTML=''; const W=Math.min(box.clientWidth-16, 820), dpr=Math.min(window.devicePixelRatio||1,3);
    for(let i=1;i<=doc.numPages;i++){ const pg=await doc.getPage(i); const vp0=pg.getViewport({scale:1}); const sc=W/vp0.width; const vp=pg.getViewport({scale:sc*dpr});
      const c=document.createElement('canvas'); c.width=vp.width; c.height=vp.height; c.style.cssText='display:block;margin:0 auto 10px;width:'+W+'px;height:'+(vp.height/dpr)+'px;background:#fff;border-radius:4px';
      box.appendChild(c); await pg.render({canvasContext:c.getContext('2d'),viewport:vp}).promise; }
  }catch(e){ console.warn('pdf view',e); fail(); } })(); };
window.closeAlert=()=>{ NB.open=null; document.getElementById('ibDetail').classList.remove('on'); render(); };
async function markRead(ids){ const it=NB.items.filter(x=>!ids||ids.includes(x.id)); it.forEach(x=>x.read=true);
  try{ await fetch('/api/notifications/read',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ids:ids})}); }catch(_){}
  badge(); }
window.inboxReadAll=()=>{ markRead(null); render(); };
window.inboxToggle=(on,id)=>{ const d=document.getElementById('inbox'); const open=on===undefined?!d.classList.contains('open'):on;
  d.classList.toggle('open',open); if(open){ try{ if(NB.items.length) localStorage.setItem('xAlSeen',NB.items[0].at); }catch(_){} badge(); document.body.classList.remove('sbOpen'); render(); if(id) openAlert(id); window.scrollTo(0,0); } else { document.getElementById('ibDetail').classList.remove('on'); }
  setTimeout(mSync,0); };
/* 2026-11-04: on the laptop the bell opens the Calendar page (alerts live there); the drawer is only the detail viewer */
(()=>{ const _it=window.inboxToggle;
  window.inboxToggle=(on,id)=>{ const d=document.getElementById('inbox');
    if(false && window.innerWidth>700 && !id && on!==false && !d.classList.contains('open') && (localStorage.getItem('xMode')||'pro')!=='simple'){
      const t=document.querySelector('.navtab[data-page="terminal"]'); if(t){ t.click(); try{ if(NB.items.length) localStorage.setItem('xAlSeen',NB.items[0].at); }catch(_){} badge(); return; } }
    return _it(on,id); }; })();
/* ---- Web Push ---- */
const b64=s=>{const p='='.repeat((4-s.length%4)%4),r=atob((s+p).replace(/-/g,'+').replace(/_/g,'/'));return Uint8Array.from([...r].map(c=>c.charCodeAt(0)));};
const isIOS=/iPhone|iPad|iPod/.test(navigator.userAgent)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1);
const isStandalone=(window.matchMedia&&matchMedia('(display-mode: standalone)').matches)||navigator.standalone===true;
async function swReady(ms){ if(!('serviceWorker' in navigator)) return null;
  try{ if(!(await navigator.serviceWorker.getRegistration())) await navigator.serviceWorker.register('/sw.js'); }catch(_){ return null; }
  return await Promise.race([navigator.serviceWorker.ready, new Promise(r=>setTimeout(()=>r(null),ms||5000))]); }
async function pushState(){
  if(!window.isSecureContext) return 'insecure';
  if(isIOS&&!isStandalone) return 'ios-install';
  if(!('serviceWorker' in navigator)||!('PushManager' in window)||typeof Notification==='undefined') return 'unsupported';
  const reg=await swReady(5000); if(!reg) return 'nosw';
  let sub=null; try{ sub=await reg.pushManager.getSubscription(); }catch(_){}
  return sub?'on':(Notification.permission==='denied'?'denied':'off'); }
window.pushState=pushState;
const SHARE_ICO='<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px"><path d="M12 3v12"/><path d="M8 7l4-4 4 4"/><path d="M5 12v8h14v-8"/></svg>';
function pushHTML(st,dv){
  const dev='<span class="m">'+dv+' device'+(dv===1?'':'s')+' getting alerts</span>';
  if(st==='on') return '<div class="pushCard"><div class="pcRow"><b style="flex:1">🔔 Notifications are ON on this device</b></div><div class="pcRow"><button onclick="pushTest()">Send a test</button><button onclick="pushOff()">Turn off</button>'+dev+'</div></div>';
  if(st==='off') return '<div class="pushCard"><b>Get XANTHUM alerts on this device</b><div class="pcRow"><button class="big" onclick="pushOn()">🔔 Turn on notifications</button>'+dev+'</div><span class="m">Your phone will ask “Allow notifications?” — tap Allow. A test alert arrives right after.</span></div>';
  if(st==='ios-install') return '<div class="pushCard"><b>One step first: install XANTHUM on your Home Screen</b><span class="m">iPhone only sends notifications to apps opened from the Home Screen, not from a Safari tab.</span><ol><li>Tap the Share button '+SHARE_ICO+' at the bottom of Safari</li><li>Choose <b>Add to Home Screen</b> → <b>Add</b></li><li>Close Safari and open <b>XANTHUM</b> from the new icon</li><li>Tap the bell 🔔 → <b>Turn on notifications</b></li></ol><span class="m">Needs iOS 16.4 or newer.</span></div>';
  if(st==='denied') return '<div class="pushCard"><b>Notifications are blocked for XANTHUM</b><span class="m">'+(isIOS?'iPhone: Settings → Notifications → XANTHUM → Allow Notifications, then come back and tap Retry.':'Allow notifications for this site in the browser settings (lock icon next to the address), then tap Retry.')+'</span><div class="pcRow"><button onclick="pushPanel()">Retry</button></div></div>';
  if(st==='insecure') return '<div class="pushCard"><b>Notifications need the secure link</b><span class="m">On the phone open the https://…ts.net address (Tailscale on). On the Mac use http://localhost:8777.</span></div>';
  if(st==='nosw') return '<div class="pushCard"><b>Couldn’t start the notification helper</b><span class="m">Reload the page once. If it keeps happening, close the app fully and open it again.</span><div class="pcRow"><button onclick="location.reload()">Reload</button></div></div>';
  return '<div class="pushCard"><b>This browser can’t receive notifications</b><span class="m">Use Safari on iPhone (from the Home Screen icon) or Chrome on Android/Mac. Alerts still appear in this inbox.</span></div>'; }
async function pushPanel(){ const el=document.getElementById('ibPush'); if(!el) return;
  if(!el.innerHTML) el.innerHTML='<span class="m">Checking notifications…</span>';
  let st='unsupported'; try{ st=await pushState(); }catch(_){}
  NB.pushSt=st; el.classList.toggle('compact',st==='on'); el.innerHTML=st==='on'?'<span style="flex:1">Notifications on</span><button onclick="prefsToggle()">Choose</button><button onclick="pushTest()">Test</button><button onclick="pushOff()">Turn off</button>':pushHTML(st,(NB.push&&NB.push.devices)||0); mBannerRender(); }
window.prefsToggle=async(elId)=>{ const el=document.getElementById(typeof elId==='string'?elId:'ibPrefs'); if(!el.classList.contains('hidden')){ el.classList.add('hidden'); return; }
  let d; try{ d=await (await fetch((window.__MKP||'')+'/api/push/prefs')).json(); }catch(_){ return; }
  el.innerHTML='<div style="font-size:13px;font-weight:600;margin-bottom:6px">Send me a notification for:</div>'+(d.kinds||[]).map(k=>
    '<label style="display:flex;align-items:center;gap:10px;padding:9px 0;font-size:14px;border-bottom:1px solid rgba(255,255,255,.06)"><input type="checkbox" data-k="'+k.id+'" '+(k.on?'checked':'')+' style="width:20px;height:20px"> <span>'+NE(k.label)+'</span></label>').join('')+
    '<div class="m" style="font-size:12px;margin-top:8px">Everything still shows up in this Alerts list. This only controls what buzzes your phone.</div>';
  el.classList.remove('hidden');
  el.querySelectorAll('input[data-k]').forEach(c=>c.onchange=async()=>{ const kinds={}; el.querySelectorAll('input[data-k]').forEach(i=>kinds[i.dataset.k]=i.checked);
    try{ await fetch((window.__MKP||'')+'/api/push/prefs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kinds})}); }catch(_){} }); };
window.pushOn=async()=>{ try{ if(await Notification.requestPermission()!=='granted'){ pushPanel(); return; }
  const k=(await (await fetch('/api/push/key')).json()).key; const reg=await swReady(8000); if(!reg) throw new Error('notification helper did not start — reload and try again');
  const sub=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:b64(k)});
  const dev=(/iPhone|iPad/.test(navigator.userAgent)?'iPhone':/Android/.test(navigator.userAgent)?'Android':/Mac/.test(navigator.userAgent)?'Mac':'Device')+' · '+(navigator.userAgent.match(/(Chrome|Safari|Firefox|Edg)\/[\d]+/)||[''])[0];
  await fetch('/api/push/subscribe',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({subscription:sub.toJSON(),device:dev})});
  await nload(); pushPanel(); pushTest(); }catch(e){ alert('Could not turn on notifications: '+e.message); } };
window.pushOff=async()=>{ const reg=await swReady(5000); if(!reg) return; const sub=await reg.pushManager.getSubscription();
  if(sub){ await fetch('/api/push/unsubscribe',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({endpoint:sub.endpoint})}); await sub.unsubscribe(); }
  await nload(); pushPanel(); };
window.pushTest=async()=>{ try{ const r=await (await fetch('/api/push/test',{method:'POST'})).json(); if(!r.sent) alert('Test push not delivered: '+((r.errors||[]).join('; ')||'no device')); }catch(e){} };
if('serviceWorker' in navigator) navigator.serviceWorker.addEventListener('message',e=>{ if(e.data&&e.data.inbox) inboxToggle(true); });
/* ---- phone: bottom bar + More sheet + install/notify banner ---- */
window.mGo=p=>{ document.body.classList.remove('sbOpen');
  if(p!=='alerts') inboxToggle(false);
  if(p==='more'){ document.body.classList.add('sbOpen'); mSync(); return; }
  if(p==='alerts'){ const open=document.getElementById('inbox').classList.contains('open'); inboxToggle(!open); return; }
  const t=document.querySelector('.navtab[data-page="'+p+'"]'); if(t) t.click(); window.scrollTo(0,0); mSync(); };
function mSync(){ const on=(document.querySelector('.navtab.on')||{}).dataset; const cur=on?on.page:'dash';
  const sheet=document.body.classList.contains('sbOpen'); const ibx=document.getElementById('inbox').classList.contains('open');
  document.querySelectorAll('#mbar button').forEach(b=>{ const g=b.dataset.go;
    if(ibx&&!sheet){ b.classList.toggle('on',g==='alerts'); return; }
    b.classList.toggle('on', sheet? g==='more' : (g===cur || (g==='more' && !['dash','signals','research'].includes(cur)))); }); }
document.querySelectorAll('#mbar button').forEach(b=>b.onclick=()=>{ if(b.dataset.go==='more'&&document.body.classList.contains('sbOpen')){document.body.classList.remove('sbOpen');mSync();return;} mGo(b.dataset.go); });
document.querySelectorAll('.navtab').forEach(t=>t.addEventListener('click',()=>{ document.body.classList.remove('sbOpen'); inboxToggle(false); setTimeout(mSync,0); }));
setTimeout(mSync,300);
function mBannerRender(){ const el=document.getElementById('mBanner'); if(!el) return;
  if(window.innerWidth>700){ el.classList.add('hidden'); return; }
  let k=null, html='';
  try{ if(localStorage.getItem('xBannerOff_'+NB.pushSt)) { el.classList.add('hidden'); return; } }catch(_){}
  if(NB.pushSt==='ios-install'){ k='ios-install'; html='<div><b>Install XANTHUM for alerts</b>Tap '+SHARE_ICO+' Share → <b>Add to Home Screen</b>, then open it from the icon.</div>'; }
  else if(NB.pushSt==='off'){ k='off'; html='<div><b>Get alerts on this phone</b>Same alerts as Telegram, as notifications.</div><button class="go" onclick="pushOn()">Turn on</button>'; }
  if(!k){ el.classList.add('hidden'); return; }
  el.innerHTML=html+'<button class="x" aria-label="Dismiss" onclick="try{localStorage.setItem(\'xBannerOff_'+k+'\',\'1\')}catch(_){};this.parentNode.classList.add(\'hidden\')">✕</button>';
  el.classList.remove('hidden'); }
setTimeout(pushPanel,1500);
/* ---- quick stock search (top bar) ---- */
let QT=null, QR=[], QI=-1; const box=document.getElementById('qsBox'), sg=document.getElementById('qsSug');
window.openStock=t=>{ if(typeof openResearch==='function') openResearch(t); };
function qsRender(){ sg.innerHTML=QR.map((x,i)=>'<div class="qsOpt'+(i===QI?' on':'')+'" data-i="'+i+'"><b>'+NE(x.symbol)+'</b> <span class="m">'+NE(x.name||'')+'</span></div>').join('')||'<div class="m" style="padding:7px">Press Enter to open '+NE(box.value.trim().toUpperCase())+'</div>';
  sg.classList.remove('hidden'); sg.querySelectorAll('.qsOpt').forEach(e=>e.onmousedown=ev=>{ev.preventDefault();pick(QR[+e.dataset.i].symbol);}); }
function pick(t){ sg.classList.add('hidden'); box.value=''; box.blur(); openStock(t); }
if(box){ box.addEventListener('input',()=>{ clearTimeout(QT); const q=box.value.trim(); QI=-1; if(!q){sg.classList.add('hidden');return;}
  QT=setTimeout(async()=>{ try{ QR=((await (await fetch('/api/symbol-search?q='+encodeURIComponent(q))).json()).results||[]).slice(0,8); }catch(_){QR=[];} qsRender(); },180); });
  box.addEventListener('keydown',e=>{ if(e.key==='ArrowDown'){QI=Math.min(QR.length-1,QI+1);qsRender();e.preventDefault();}
    else if(e.key==='ArrowUp'){QI=Math.max(-1,QI-1);qsRender();e.preventDefault();}
    else if(e.key==='Enter'){ const t=QI>=0&&QR[QI]?QR[QI].symbol:(QR[0]&&QR[0].symbol.toUpperCase()===box.value.trim().toUpperCase()?QR[0].symbol:box.value.trim().toUpperCase()); if(t) pick(t); }
    else if(e.key==='Escape'){ sg.classList.add('hidden'); box.blur(); } });
  box.addEventListener('blur',()=>setTimeout(()=>sg.classList.add('hidden'),150));
  document.addEventListener('keydown',e=>{ if(e.key==='/'&&!/INPUT|TEXTAREA|SELECT/.test((document.activeElement||{}).tagName||'')){e.preventDefault();box.focus();} }); }
nload(); setInterval(nload,20000);
const qp=new URLSearchParams(location.search); if(qp.get('inbox')) setTimeout(()=>inboxToggle(true,qp.get('inbox').length===12?qp.get('inbox'):undefined),600);
})();
</script><script id="modeJs">
/* 2026-10-27 Simple / Pro modes + Terminal page */
(function(){
const $=s=>document.querySelector(s), E=x=>String(x==null?'':x).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const px=n=>n==null||n===''?'–':Number(n).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});
const wide=()=>window.innerWidth>700;
window.applyMode=function(m,go){
  document.body.classList.toggle('mode-simple',m==='simple'&&wide());
  const b=$('#modeBtn'); if(b) b.textContent=m==='simple'?'Pro':'Simple';
  try{localStorage.setItem('xMode',m);}catch(_){}
  if(!wide()) return;
  const cur=document.querySelector('.navtab.on'); const pg=cur&&cur.dataset.page;
  if(m==='simple'&&(go||!['simple','research'].includes(pg))){ const t=document.querySelector('.navtab[data-page="simple"]'); if(t) t.click(); }
  if(m!=='simple'&&(pg==='simple')){ const t=document.querySelector('.navtab[data-page="dash"]'); if(t) t.click(); }
};
window.toggleMode=function(){ let m='pro'; try{m=localStorage.getItem('xMode')||'pro';}catch(_){} applyMode(m==='simple'?'pro':'simple',true); };
setTimeout(()=>{ let m='pro'; try{m=localStorage.getItem('xMode')||'pro';}catch(_){} applyMode(m,m==='simple'); },500);

/* ---------- SIMPLE = INVESTOR COCKPIT (2026-10-28) ---------- */
const ACT={'SELL OFF':['SELL','sell'],'SELL':['SELL','sell'],'TRIM':['TRIM','trim'],'TAKE SOME PROFIT':['TAKE PROFIT','trim'],'DCA':['ADD','add'],'ADD':['ADD','add'],'HOLD':['HOLD','hold']};
const actOf=a=>{ a=String(a||'').toUpperCase(); for(const k in ACT){ if(a.startsWith(k)) return ACT[k]; } return [a.replace(/—.*/,'').trim()||'HOLD','hold']; };
const KIND={SELL:['SELL','sell'],TRIM:['TRIM','trim'],PROFIT:['TAKE PROFIT','trim'],EARN:['EARNINGS','earn'],EXIT:['PROTECT','trim'],ADD:['ADD','add']};
const ckM=v=>{ if(v==null||isNaN(v)) return '—'; const n=Number(v); return (n<0?'−':'')+'$'+Math.abs(n).toLocaleString(undefined,{maximumFractionDigits:0}); };
const ckS=v=>{ if(v==null||isNaN(v)) return ''; const n=Number(v); return (n>=0?'+':'−')+'$'+Math.abs(n).toLocaleString(undefined,{maximumFractionDigits:0}); };
const ckC=v=>v==null?'':(Number(v)>=0?'#22c55e':'#ef4444');
window.ckAsk=q=>{ const f=document.getElementById('chatFab'), p=document.getElementById('chatPanel'), i=document.getElementById('chatInput'), s=document.getElementById('chatSend');
  if(f&&(!p||p.classList.contains('hidden')||getComputedStyle(p).display==='none')) f.click();
  setTimeout(()=>{ if(i){ i.value=q; if(s) s.click(); } },250); };
window.ckCopy=(b,t)=>{ try{ navigator.clipboard.writeText(t); b.textContent='Copied'; setTimeout(()=>b.textContent='Copy',1200);}catch(_){} };
let smT=null;
window.loadSimple=async function(){
  const box=$('#smBox'); if(!box) return;
  let d; try{ const ac=new AbortController(); const tm=setTimeout(()=>ac.abort(),25000); d=await (await fetch('/api/simple',{signal:ac.signal})).json(); clearTimeout(tm); }catch(e){ box.innerHTML='<div class="sm-empty">Could not load ('+E(e.name||'error')+'). <a href="#" onclick="loadSimple();return false" style="color:#5cc8ff">Try again</a></div>'; clearTimeout(smT); smT=setTimeout(()=>{ const pg=$('#page-simple'); if(pg&&!pg.classList.contains('hidden')) loadSimple(); },15000); return; }
  const ck=d.cockpit||{}, a=ck.account||{}, m=d.mood||{};
  const plan=String(m.plan||'').split('. ')[0].replace(/\.$/,'');
  let h='<div class="ck">';
  /* account strip */
  h+=`<div class="ck-acct">
    <div><i>Portfolio</i><b>${ckM(a.total)}</b><small>${a.n||0} stocks${a.source?' · '+E(a.source):''}</small></div>
    <div><i>Today</i><b style="color:${ckC(a.day_pl)}">${a.day_pl==null?'—':ckS(a.day_pl)}</b><small>since yesterday's close</small></div>
    <div><i>Open profit / loss</i><b style="color:${ckC(a.open_pl)}">${ckS(a.open_pl)}</b><small>on what you hold now</small></div>
    <div><i>Cash</i><b>${ckM(a.cash)}</b><small>${a.cash_pct!=null?a.cash_pct+'% of the account':''}</small></div>
  </div>`;
  h+=`<div class="ck-mood"><b>MARKET</b><span>${E(String(m.label||'—').replace(/\s*\+\s*/g,' · '))}${plan?' — '+E(plan):''}</span></div>`;
  h+='<div class="ck-grid"><div class="ck-main">';
  /* to-do */
  const td=ck.todo||[];
  h+=`<div class="ck-h">Do this today <span>${td.length?td.length+' action'+(td.length>1?'s':''):'nothing urgent'}</span></div>`;
  h+=td.length?td.map((t,i)=>{ const [lab,cls]=KIND[t.kind]||[t.kind,'hold']; const steps=(t.moomoo||[]).filter(Boolean);
    const copy=steps.join(' | ').replace(/'/g,'’').replace(/"/g,'”');
    return `<div class="ck-todo">
      <div class="ck-n">${i+1}</div>
      <div class="ck-body">
        <div class="ck-top"><span class="ck-tag ${cls}">${E(lab)}</span><b>${E(t.title)}</b>
          <span class="ck-pos">${t.value?ckM(t.value)+' held':''}${t.pnl_pct!=null?` · <em style="color:${ckC(t.pnl_pct)}">${t.pnl_pct>=0?'+':''}${Number(t.pnl_pct).toFixed(1)}%</em>`:''}</span></div>
        <div class="ck-why">${E(t.why||'')}</div>
        ${t.memory?`<div class="ck-mem"><b>Last time</b> ${E(t.memory)}</div>`:''}
        ${steps.length?`<div class="ck-mm"><div class="ck-mmh">In Moomoo <button onclick="ckCopy(this,'${E(copy)}')">Copy</button></div><ol>${steps.map(s=>`<li>${E(s)}</li>`).join('')}</ol></div>`:''}
        <div class="ck-links"><a href="#" onclick="openStock('${E(t.ticker)}');return false">Full analysis</a><a href="#" onclick="ckAsk('Should I ${t.kind==='ADD'?'add to':t.kind==='SELL'?'sell':'keep'} ${E(t.ticker)}? Explain simply.');return false">Ask XANTHUM</a></div>
      </div></div>`; }).join('')
    :'<div class="sm-empty">None of your stocks needs action today.</div>';
  const fine=ck.fine||[];
  if(fine.length) h+=`<div class="ck-h">No action needed <span>${fine.length}</span></div>`+fine.map(f=>`<div class="ck-fine"><b onclick="openStock('${E(f.ticker)}')">${E(f.ticker)}</b><span class="ck-tag hold">HOLD</span><span class="ck-fl">${E(f.line||'')}</span><em style="color:${ckC(f.pnl_pct)}">${f.pnl_pct!=null?(f.pnl_pct>=0?'+':'')+Number(f.pnl_pct).toFixed(1)+'%':''}</em></div>`).join('');
  if(!td.length&&!fine.length&&!a.n) h+='<div class="sm-empty">No holdings yet. Connect Moomoo (OpenD) or add holdings on the Dashboard in Pro mode.</div>';
  /* ideas */
  const ids=ck.ideas||[];
  h+=`<div class="ck-h">New ideas today <span>sized for your account · 1% at risk each</span></div>`;
  h+=ids.length?ids.map(p=>`<div class="ck-idea">
      <div class="ck-top"><b class="ck-tk" onclick="openStock('${E(p.ticker)}')">${E(p.ticker)}</b><span class="ck-nm">${E(p.name||'')}</span><span class="ck-conv">${p.conviction}/10${p.setup?' · '+E(String(p.setup).replace(/_/g,' ')):''}</span></div>
      <div class="ck-lv"><div><i>Buy near</i><b>$${px(p.entry)}</b></div><div><i>Stop</i><b style="color:#ef4444">$${px(p.stop)}</b></div><div><i>Target</i><b style="color:#22c55e">$${px(p.t1)}</b></div><div><i>Size</i><b>${p.shares?p.shares+' sh':'—'}</b><small>${p.cost?ckM(p.cost):''}</small></div><div><i>You risk</i><b>${p.risk_money?ckM(p.risk_money):'—'}</b></div></div>
      ${p.why?`<div class="ck-why">${E(p.why)}${p.base_rate?' <span class="ck-br">Tested: '+E(p.base_rate)+'</span>':''}</div>`:''}
      ${p.memory?`<div class="ck-mem"><b>Last time</b> ${E(p.memory)}</div>`:''}
      ${(p.flags||[]).length?`<div class="ck-warn">${p.flags.map(E).join(' · ')}</div>`:''}
      <div class="ck-mm"><div class="ck-mmh">In Moomoo</div><ol>${(p.moomoo||[]).map(s=>`<li>${E(s)}</li>`).join('')}</ol></div>
    </div>`).join('')
    :'<div class="sm-empty">No buy idea passed the bar today. Not buying is a valid decision.</div>';
  h+='</div><div class="ck-side">';
  /* ask */
  h+=`<div class="ck-card"><div class="ck-ch">Ask XANTHUM</div><div class="ck-ask"><input id="ckQ" placeholder="e.g. Should I sell IONQ before earnings?" onkeydown="if(event.key==='Enter'&&this.value.trim()){ckAsk(this.value.trim());this.value='';}"><button onclick="const i=$('#ckQ');if(i.value.trim()){ckAsk(i.value.trim());i.value='';}">Ask</button></div>
    <div class="ck-chips">${['What is my biggest risk now?','Which of my stocks is weakest?','What should I buy next to diversify?'].map(q=>`<span onclick="ckAsk('${q}')">${q}</span>`).join('')}</div></div>`;
  /* week */
  const wk=ck.week||[];
  h+=`<div class="ck-card"><div class="ck-ch">Coming up for your stocks</div>${wk.length?wk.map(w=>`<div class="ck-wk"><span class="ck-d">${w.n===0?'Today':w.n===1?'Tomorrow':E(String(w.date||'').slice(5))}</span><div><b>${E(w.title)}</b><small>${E(w.impact||'')}</small></div></div>`).join(''):'<div class="sm-empty">Nothing scheduled in the next 10 days.</div>'}</div>`;
  /* xray */
  const x=ck.xray||{};
  h+=`<div class="ck-card"><div class="ck-ch">Your risk X-ray</div>${x.pending?'<div class="sm-empty">Calculating… (first time takes ~1 min)</div>':(x.lines||[]).map(l=>`<div class="ck-xl">${E(l)}</div>`).join('')}${x.fix?`<div class="ck-fix">${E(x.fix)}</div>`:''}</div>`;
  /* changes */
  const ch=ck.changes||[];
  h+=`<div class="ck-card"><div class="ck-ch">What changed (24h)</div>${ch.length?ch.map(c=>`<div class="ck-xl${c.urgent?' urg':''}" ${c.id?`onclick="window.inboxToggle&&inboxToggle(true,'${E(c.id)}')" style="cursor:pointer"`:''}>${E(c.text)}</div>`).join(''):'<div class="sm-empty">No changes on your stocks.</div>'}</div>`;
  /* record */
  const r=ck.record;
  if(r) h+=`<div class="ck-card"><div class="ck-ch">Is XANTHUM any good?</div><div class="ck-xl">${r.n} closed paper trades: <b style="color:${ckC(r.pnl)}">${ckS(r.pnl)}</b> (${r.ret_pct>=0?'+':''}${r.ret_pct}%) vs ${E(r.label)} ${ckS(r.bench)} (${r.bench_pct>=0?'+':''}${r.bench_pct}%) over the same dates. Beat the index in ${r.beat_pct}% of trades.</div><div class="ck-sub">Current paper book only (lanes already switched off are not in it) — see Developer Lab for the full record.</div></div>`;
  h+='</div></div>';
  if((d.slow||[]).length) h+='<div class="sm-empty" style="margin-top:14px">Still loading: '+E(d.slow.join(', '))+' — showing the last known values.</div>';
  h+=`<div class="ck-foot">Updated ${new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})}${ck.hr_at?' · holdings checked '+E(String(ck.hr_at).slice(11,16)):''} · XANTHUM never places orders — you decide in Moomoo. Not financial advice.</div></div>`;
  box.innerHTML=h;
  clearTimeout(smT); smT=setTimeout(()=>{ const pg=$('#page-simple'); if(pg&&!pg.classList.contains('hidden')) loadSimple(); },60000);
};

/* ---------- TERMINAL ---------- */
let trmInit=false, charts=[], feedT=null, calT=null, held=[];
const LS=(k,v)=>{ try{ if(v===undefined) return JSON.parse(localStorage.getItem(k)); localStorage.setItem(k,JSON.stringify(v)); }catch(_){ return null; } };
function loadLWs(cb){ if(typeof loadLW==='function') loadLW(cb); else cb(); }
window.loadTerminal=async function(){
  if(!trmInit){ trmInit=true; calSetup(); }
  trmCal(); trmFeed();
  clearInterval(feedT); feedT=setInterval(()=>{ const p=$('#page-terminal'); if(p&&!p.classList.contains('hidden')) trmFeed(); },20000);
  clearInterval(calT); calT=setInterval(()=>{ const p=$('#page-terminal'); if(p&&!p.classList.contains('hidden')) trmCal(); },300000);
};
const CAL_G=[['voices','Voices',['voice']],['insider','Insider filings',['insider','activist','footprint']],['earn','Earnings',['earnings']],['gov','Government',['gov','policy']],['macro','Macro · Fed',null],['pred','Predictions · Scenarios',['prediction','scenario']]];
let calSel=new Set(), calMine=false, calEv=[];
function grpOf(k){ for(const [id,,ks] of CAL_G){ if(ks&&ks.includes(k)) return id; } return 'macro'; }
function calSetup(){
  const st=LS('xCalF')||{}; calSel=new Set(st.sel||[]); calMine=(st.mine===undefined?true:!!st.mine);
  const sv=()=>LS('xCalF',{sel:[...calSel],mine:calMine});
  const feedOff=(LS('xTrm')||{}).off||[]; if(feedOff.includes('trmFeed')){ $('#trmFeed').style.display='none'; document.querySelector('.trmTog[data-p="trmFeed"]').classList.remove('on'); }
  document.querySelectorAll('.trmTog').forEach(t=>t.onclick=()=>{ t.classList.toggle('on'); document.getElementById(t.dataset.p).style.display=t.classList.contains('on')?'':'none'; const o=LS('xTrm')||{}; o.off=t.classList.contains('on')?[]:['trmFeed']; LS('xTrm',o); });
  $('#trmMine').checked=!!(LS('xTrm')||{}).mine;
  $('#trmMine').onchange=()=>{ const o=LS('xTrm')||{}; o.mine=$('#trmMine').checked; LS('xTrm',o); trmFeed(); };
  $('#calChips').onclick=e=>{ const c=e.target.closest('span[data-g]'); if(!c) return; const g=c.dataset.g;
    if(g==='all'){ calSel.clear(); calMine=false; } else if(g==='mine') calMine=!calMine; else { calSel.has(g)?calSel.delete(g):calSel.add(g); }
    sv(); trmCalRender(); };
  fetch('/api/simple').then(r=>r.json()).then(d=>{ held=(d.stocks||[]).map(s=>s.ticker); }).catch(()=>{});
}
let chInit=false;
window.loadChartsPage=function(){
  if(!chInit){ chInit=true; chartsSetup(); }
  else setTimeout(()=>charts.forEach(c=>c.fit&&c.fit()),60);
};
function chHoldRender(){
  const cur=new Set((LS('xTrmT')||defaults()).slice(0,+$('#trmN').value).map(x=>x.toUpperCase()));
  $('#chHold').innerHTML=held.length?('<span>Your holdings:</span>'+held.map(t=>`<span class="c ${cur.has(t.toUpperCase())?'on':''}" data-t="${E(t)}">${E(t)}</span>`).join('')+'<span>· click to load</span>'):'<span>No holdings found yet — add them on the Dashboard (＋ Add holding) or connect Moomoo.</span>';
}
function trmOpen(sym){
  sym=(sym||'').trim().toUpperCase(); if(!sym) return;
  let t=(LS('xTrmT')||defaults()).map(x=>x.toUpperCase()); t=[sym].concat(t.filter(x=>x!==sym)).slice(0,4);
  LS('xTrmT',t); trmCharts(); chHoldRender();
}
function chartsSetup(){
  const st=LS('xTrm')||{}; if(st.n) $('#trmN').value=st.n; if(st.per) $('#trmPer').value=st.per;
  const save=()=>{ const o=LS('xTrm')||{}; o.n=$('#trmN').value; o.per=$('#trmPer').value; LS('xTrm',o); };
  $('#trmN').onchange=()=>{ save(); trmCharts(); chHoldRender(); }; $('#trmPer').onchange=()=>{ save(); trmCharts(); };
  $('#trmReset').onclick=()=>{ try{localStorage.removeItem('xTrmT');}catch(_){} trmCharts(); chHoldRender(); };
  $('#chHold').onclick=e=>{ const c=e.target.closest('span.c'); if(c) trmOpen(c.dataset.t); };
  const q=$('#chQ'), sg=$('#chSug'); let tm=null, res=[], act=-1;
  const draw=()=>{ if(!res.length){ sg.classList.add('hidden'); return; } sg.innerHTML=res.map((x,i)=>`<div data-i="${i}" class="${i===act?'act':''}"><b>${E(x.symbol)}</b>${E(x.name||'')}${x.exchange?' · '+E(x.exchange):''}</div>`).join(''); sg.classList.remove('hidden'); };
  q.oninput=()=>{ clearTimeout(tm); const v=q.value.trim(); if(v.length<1){ res=[]; draw(); return; }
    tm=setTimeout(async()=>{ try{ res=((await (await fetch('/api/symbol-search?q='+encodeURIComponent(v))).json()).results||[]).slice(0,8); }catch(_){ res=[]; } act=-1; draw(); },180); };
  q.onkeydown=e=>{ if(e.key==='ArrowDown'){ act=Math.min(res.length-1,act+1); draw(); e.preventDefault(); } else if(e.key==='ArrowUp'){ act=Math.max(-1,act-1); draw(); e.preventDefault(); }
    else if(e.key==='Enter'){ const v=q.value.trim(); const pick=act>=0?res[act].symbol:(res[0]&&res[0].symbol&&res[0].symbol.toUpperCase()!==v.toUpperCase()&&!/^[A-Za-z0-9.^\-=]{1,10}$/.test(v)?res[0].symbol:v); trmOpen(pick); q.value=''; res=[]; draw(); }
    else if(e.key==='Escape'){ res=[]; draw(); } };
  sg.onmousedown=e=>{ const d=e.target.closest('div[data-i]'); if(!d) return; trmOpen(res[+d.dataset.i].symbol); q.value=''; res=[]; draw(); e.preventDefault(); };
  q.onblur=()=>setTimeout(()=>sg.classList.add('hidden'),150);
  fetch('/api/simple').then(r=>r.json()).then(d=>{ held=(d.stocks||[]).map(s=>s.ticker); }).catch(()=>{}).finally(()=>{ trmCharts(); chHoldRender(); });
}
function defaults(){ const saved=LS('xTrmT'); if(saved&&saved.length) return saved; const base=held.concat(['SPY','QQQ','NVDA','MSFT']); return [...new Set(base)].slice(0,4); }
function trmCharts(){
  const n=+$('#trmN').value, g=$('#trmChartGrid'); g.className='n'+n;
  const tk=defaults(); while(tk.length<4) tk.push(['SPY','QQQ','NVDA','MSFT'][tk.length]);
  g.innerHTML=''; charts.forEach(c=>{ try{c.destroy();}catch(_){} }); charts=[];
  for(let i=0;i<n;i++){
    const c=document.createElement('div'); c.className='trmC';
    c.innerHTML=`<div class="trmCH"><input class="trmT" list="trmDL" value="${E(tk[i])}" data-i="${i}"><span class="trmBias"></span><span class="trmPx"></span></div>
      <div class="trmLeg">Price · 20/50/200-day averages · volume</div><div class="trmCV"></div><div class="trmLeg">RSI (14)</div><div class="trmRS"></div><ul class="trmEx"></ul>`;
    g.appendChild(c);
    const inp=c.querySelector('.trmT');
    const obj={el:c,destroy(){ try{obj.ch&&obj.ch.remove();obj.rs&&obj.rs.remove();}catch(_){} }};
    charts.push(obj);
    inp.onchange=()=>{ const t=LS('xTrmT')||defaults(); t[i]=inp.value.trim().toUpperCase(); LS('xTrmT',t); drawChart(obj,t[i]); };
    drawChart(obj,tk[i].toUpperCase());
  }
}
async function drawChart(o,sym){
  const c=o.el, cv=c.querySelector('.trmCV'), rs=c.querySelector('.trmRS'), ex=c.querySelector('.trmEx');
  cv.innerHTML='<div class="trmLeg">loading…</div>'; ex.innerHTML=''; o.destroy();
  let d; try{ d=await (await fetch('/api/chart/'+encodeURIComponent(sym)+'?period='+$('#trmPer').value)).json(); }catch(e){ cv.innerHTML='<div class="trmLeg">failed to load</div>'; return; }
  o.data=d; o.sym=sym; setTimeout(taFill,50);
  if(d.error||!(d.bars||[]).length){ cv.innerHTML='<div class="trmLeg">'+E(d.error||'no data')+'</div>'; return; }
  loadLWs(()=>{
    cv.innerHTML=''; rs.innerHTML='';
    const opt=h=>({layout:{background:{color:'transparent'},textColor:'#8b9096',fontSize:11},grid:{vertLines:{color:'rgba(255,255,255,.04)'},horzLines:{color:'rgba(255,255,255,.04)'}},
      width:cv.clientWidth||400,height:h,rightPriceScale:{borderColor:'#1f2125'},timeScale:{borderColor:'#1f2125',timeVisible:false},crosshair:{mode:0}});
    const ch=LightweightCharts.createChart(cv,opt(300));
    const cs=ch.addCandlestickSeries({upColor:'#22c55e',downColor:'#ef4444',borderVisible:false,wickUpColor:'#22c55e',wickDownColor:'#ef4444'});
    cs.setData(d.bars.map(b=>({time:b.t,open:b.o,high:b.h,low:b.l,close:b.c})));
    const vol=ch.addHistogramSeries({priceFormat:{type:'volume'},priceScaleId:'',color:'rgba(140,150,160,.35)'});
    vol.priceScale().applyOptions({scaleMargins:{top:.82,bottom:0}});
    vol.setData(d.bars.map(b=>({time:b.t,value:b.v||0,color:b.c>=b.o?'rgba(34,197,94,.3)':'rgba(239,68,68,.3)'})));
    const ind=d.indicators||{};
    [['sma20','#5cc8ff'],['sma50','#f2b90d'],['sma200','#b18cff']].forEach(([k,col])=>{ const a=ind[k]||[];
      const ln=ch.addLineSeries({color:col,lineWidth:1,priceLineVisible:false,lastValueVisible:false});
      ln.setData(d.bars.map((b,i)=>a[i]!=null?{time:b.t,value:a[i]}:null).filter(Boolean)); });
    const bi=d.bias||{};
    const pl=(price,color,title,dash)=>{ if(price) cs.createPriceLine({price,color,lineWidth:1,lineStyle:dash?2:0,axisLabelVisible:true,title}); };
    pl(bi.entry,'#ffffff','ENTRY'); pl(bi.stop,'#ef4444','STOP'); (bi.targets||[]).forEach((t,i)=>pl(t,'#22c55e','T'+(i+1)));
    ((bi.levels&&bi.levels.support)||[]).slice(0,2).forEach(s=>pl(s.price,'rgba(34,197,94,.5)','SUP',true));
    ((bi.levels&&bi.levels.resistance)||[]).slice(0,2).forEach(r=>pl(r.price,'rgba(239,68,68,.5)','RES',true));
    ch.timeScale().fitContent();
    const rc=LightweightCharts.createChart(rs,opt(90));
    const rl=rc.addLineSeries({color:'#c9ccd1',lineWidth:1,priceLineVisible:false});
    const ra=ind.rsi||[]; rl.setData(d.bars.map((b,i)=>ra[i]!=null?{time:b.t,value:ra[i]}:null).filter(Boolean));
    rl.createPriceLine({price:70,color:'rgba(239,68,68,.5)',lineWidth:1,lineStyle:2,axisLabelVisible:false}); rl.createPriceLine({price:30,color:'rgba(34,197,94,.5)',lineWidth:1,lineStyle:2,axisLabelVisible:false});
    rc.timeScale().fitContent();
    let lock=false; const sync=(a,b)=>a.timeScale().subscribeVisibleLogicalRangeChange(r=>{ if(lock||!r) return; lock=true; try{b.timeScale().setVisibleLogicalRange(r);}catch(_){} lock=false; });
    sync(ch,rc); sync(rc,ch);
    o.ch=ch; o.rs=rc; o.fit=()=>{ try{ch.applyOptions({width:cv.clientWidth});rc.applyOptions({width:rs.clientWidth});}catch(_){} };
    try{ new ResizeObserver(()=>o.fit()).observe(cv); }catch(_){}
    const last=d.bars[d.bars.length-1], prev=d.bars[d.bars.length-2]||last, chg=(last.c/prev.c-1)*100;
    c.querySelector('.trmPx').innerHTML=`$${px(last.c)} <span style="color:${chg>=0?'#22c55e':'#ef4444'}">${chg>=0?'+':''}${chg.toFixed(2)}%</span>`;
    const bb=c.querySelector('.trmBias'); bb.textContent=bi.bias||''; bb.className='trmBias '+(bi.bias||'NEUTRAL');
    ex.innerHTML=(bi.reasons||[]).slice(0,6).map(r=>`<li>${E(r)}</li>`).join('')||'<li>No read available.</li>';
  });
}
async function trmCal(){
  try{ const d=await (await fetch('/api/events')).json(); calEv=d.events||[]; if(d.held&&d.held.length) held=held.length?held:d.held; }catch(e){ $('#trmCalBody').innerHTML='<div class="trmEv"><span></span><span>Calendar unavailable</span></div>'; return; }
  trmCalRender();
}
function trmCalRender(){
  const iso=x=>x.toISOString().slice(0,10); const today=iso(new Date()), tom=iso(new Date(Date.now()+864e5)), yes=iso(new Date(Date.now()-864e5));
  const lab=ds=>ds===today?'Today':ds===tom?'Tomorrow':ds===yes?'Yesterday':new Date(ds+'T12:00').toLocaleDateString(undefined,{weekday:'short',day:'numeric',month:'short'});
  const KL={insider:'insider buy',activist:'13D stake',footprint:'early footprint',earnings:'earnings',auction:'auction',fomc:'Fed',minutes:'Fed minutes',voice:'voice',prediction:'prediction',scenario:'scenario',policy:'government',gov:'gov contract'};
  const cnt={}; calEv.forEach(e=>{ const g=grpOf(e.kind); cnt[g]=(cnt[g]||0)+1; });
  $('#calChips').innerHTML=`<span data-g="all" class="${!calSel.size&&!calMine?'on':''}">All<i>${calEv.length}</i></span><span data-g="mine" class="${calMine?'on':''}">My stocks<i>${calEv.filter(e=>e.held).length}</i></span>`+CAL_G.map(([id,l])=>`<span data-g="${id}" class="${calSel.has(id)?'on':''}">${l}<i>${cnt[id]||0}</i></span>`).join('');
  const ev=calEv.filter(e=>(!calSel.size||calSel.has(grpOf(e.kind)))&&(!calMine||e.held));
  const row=e=>`<div class="trmEv ${e.held?'mine':''}" onclick="window.evOpen&&evOpen('${E(e.id)}')"><time>${E(e.time||'')}</time><div><span class="k ${E(e.kind)}">${E(KL[e.kind]||e.kind)}</span>${e.held?' <span class="k" style="color:#f2b90d">your stock</span>':''}<span class="pdf">›</span><div>${E(e.name)}</div>${e.what?`<small>${E(e.what)}</small>`:''}</div></div>`;
  const up=ev.filter(e=>!e.past), pa=ev.filter(e=>e.past).sort((x,y)=>(y.date+(y.time||'')).localeCompare(x.date+(x.time||'')));
  let cur='',h='';
  up.forEach(e=>{ if(e.date!==cur){ cur=e.date; h+=`<div class="trmDay">${E(e.date?lab(e.date):'')}</div>`; } h+=row(e); });
  if(pa.length){ h+='<div class="trmDay past"><b>Recent</b> · filings, voices, government, predictions</div>'; cur='';
    pa.forEach(e=>{ if(e.date!==cur){ cur=e.date; h+=`<div class="trmDay">${E(lab(e.date))}</div>`; } h+=row(e); }); }
  $('#trmCalBody').innerHTML=h||'<div class="trmEv"><span></span><span>Nothing matches this filter</span></div>';
}

/* ---------- TECHNICAL ANALYSIS (plain words) ---------- */
const TAQ=[['trend','Is it going up or down?'],['rsi','Is it overbought or oversold?'],['levels','Where is support and resistance?'],['buy','Should I buy now?'],['stop','Where should my stop be?'],['vol','What does volume say?'],['risk','How much does it swing?'],['flip','What would change this view?'],['lines','What do the coloured lines mean?'],['x2050','What if the orange line crosses the blue one?'],['x50200','What if the 50-day crosses the 200-day?'],['mom','How is the momentum?'],['setup','What setup is this?'],['brk','What if it breaks out / breaks down?']];
function taFill(){
  const sel=$('#taTk'); if(!sel) return; const cur=sel.value;
  const names=charts.filter(c=>c.data&&c.data.bars).map(c=>c.sym);
  sel.innerHTML=names.map(n=>`<option>${E(n)}</option>`).join('');
  if(cur&&names.includes(cur)) sel.value=cur;
  if(!$('#taChips').innerHTML) $('#taChips').innerHTML=TAQ.map(q=>`<span data-k="${q[0]}">${E(q[1])}</span>`).join('');
}
function taFacts(o){
  const d=o.data, B=d.bars, n=B.length, ind=d.indicators||{}, bi=d.bias||{};
  const L=a=>a&&a.length?a[a.length-1]:null; const last=B[n-1].c;
  const s20=L(ind.sma20), s50=L(ind.sma50), s200=L(ind.sma200), rsi=L(ind.rsi);
  const v=B.slice(-21,-1).map(b=>b.v||0); const va=v.length?v.reduce((a,b)=>a+b,0)/v.length:0; const lv=B[n-1].v||0;
  const rng=B.slice(-14).map(b=>(b.h-b.l)/b.c*100); const atr=rng.reduce((a,b)=>a+b,0)/rng.length;
  const hi=Math.max(...B.slice(-252).map(b=>b.h)), lo=Math.min(...B.slice(-252).map(b=>b.l));
  const slope=(a,k)=>{ if(!a||a.length<k+1) return null; const x=a[a.length-1], y=a[a.length-1-k]; return (x&&y)?(x/y-1)*100:null; };
  const A=(a,i)=>a&&a.length>i&&i>=0?a[a.length-1-i]:null;
  const crossAge=(fa,sa)=>{ if(!fa||!sa) return null; const m=Math.min(fa.length,sa.length,120); let prev=null;
    for(let i=0;i<m;i++){ const f=fa[fa.length-1-i], s=sa[sa.length-1-i]; if(f==null||s==null) break; const d=f>s?1:-1; if(prev!=null&&d!==prev) return {age:i,dir:prev>0?'up':'down'}; prev=d; } return null; };
  const ema=(vals,k)=>{ const m=2/(k+1); let e=vals[0]; return vals.map(v=>e=v*m+e*(1-m)); };
  const cl=B.map(b=>b.c); const e12=ema(cl,12), e26=ema(cl,26); const macd=e12.map((v,i)=>v-e26[i]); const sig=ema(macd,9);
  const mh=macd[n-1]-sig[n-1], mh5=n>6?macd[n-6]-sig[n-6]:null;
  const gap2050=(s20!=null&&s50!=null)?(s20/s50-1)*100:null, gap50200=(s50!=null&&s200!=null)?(s50/s200-1)*100:null;
  const rsi5=A(ind.rsi,5), hi20=Math.max(...B.slice(-21,-1).map(b=>b.h)), lo20=Math.min(...B.slice(-21,-1).map(b=>b.l));
  return {x2050:crossAge(ind.sma20,ind.sma50), x50200:crossAge(ind.sma50,ind.sma200), mh, mh5, gap2050, gap50200, rsi5, hi20, lo20, vx:(va?lv/va:null),
    sym:o.sym,last,s20,s50,s200,rsi,va,lv,atr,hi,lo,sl50:slope(ind.sma50,20),sl200:slope(ind.sma200,20),bi,
    sup:((bi.levels&&bi.levels.support)||[]).map(x=>x.price), res:((bi.levels&&bi.levels.resistance)||[]).map(x=>x.price), chg5:n>6?(last/B[n-6].c-1)*100:null};
}
const g_=t=>`<span class="g">${t}</span>`, r_=t=>`<span class="r">${t}</span>`, y_=t=>`<span class="y">${t}</span>`;
function taAnswer(k,f){
  const P=x=>x==null?'—':'$'+px(x), pc=(a,b)=>((a/b-1)*100).toFixed(1)+'%';
  const g=t=>`<span class="g">${t}</span>`, r=t=>`<span class="r">${t}</span>`, y=t=>`<span class="y">${t}</span>`;
  const bi=f.bi||{}; const bias=bi.bias||'NEUTRAL';
  if(k==='trend'){
    const above200=f.s200!=null&&f.last>f.s200, above50=f.s50!=null&&f.last>f.s50;
    let head=above200&&above50?g('Uptrend'):(!above200&&!above50&&f.s200!=null)?r('Downtrend'):y('Mixed / in a pullback');
    let t=`${head}. ${f.sym} is at ${P(f.last)}; the 50-day average is ${P(f.s50)} (${f.s50!=null?(above50?'price is above it':'price is below it'):''}) and the 200-day is ${P(f.s200)} (${f.s200!=null?(above200?'above':'below'):''}).`;
    if(f.sl50!=null) t+=` The 50-day line has ${f.sl50>0?'risen':'fallen'} ${Math.abs(f.sl50).toFixed(1)}% over the last month.`;
    return [t,'Simple rule: above both lines = buyers are in control. Below both = sellers are. In between = a pullback or a turn — wait for clarity.'];
  }
  if(k==='rsi'){
    if(f.rsi==null) return ['Not enough data for RSI.'];
    const st=f.rsi>=70?r('Overbought'):f.rsi<=30?g('Oversold'):y('Normal range');
    return [`${st}. RSI is ${f.rsi.toFixed(0)} (scale 0-100).`,
      f.rsi>=70?'It has risen a lot, fast. Strong stocks can stay overbought, but new buyers here risk a pullback — better to wait for a dip than chase.':
      f.rsi<=30?'It has fallen a lot, fast. A bounce is common, but never buy only because it is "cheap" — check it is not falling for a real reason (news, earnings).':
      'Neither stretched up nor down — RSI gives no warning right now.','RSI = how strong the last 14 days of buying were vs selling. Above 70 = hot, below 30 = beaten down.'];
  }
  if(k==='levels'){
    const s=f.sup.length?f.sup.slice(0,2).map(P).join(' and '):'none found nearby', rr=f.res.length?f.res.slice(0,2).map(P).join(' and '):'none found nearby';
    return [`Support (where it tends to stop falling): ${g(s)}. Resistance (where it tends to stop rising): ${r(rr)}.`,
      `Price now ${P(f.last)}. 52-week range ${P(f.lo)} – ${P(f.hi)}; it is ${pc(f.last,f.hi)} vs the high.`,'Support/resistance are past turning points. A close beyond one of them (on high volume) often starts a bigger move.'];
  }
  if(k==='buy'){
    const t=bias==='LONG'?g('Leaning BUY'):bias==='SHORT'?r('Leaning SELL / avoid'):y('No clear edge — WAIT');
    const out=[`${t} (XANTHUM chart read: ${E(bias)}).`];
    if(bi.entry) out.push(`If you buy: around ${P(bi.entry)}, stop ${P(bi.stop)}${bi.targets&&bi.targets.length?`, first target ${P(bi.targets[0])}`:''}.`);
    if(bi.entry&&bi.stop&&bi.targets&&bi.targets.length){ const risk=Math.abs(bi.entry-bi.stop), rew=Math.abs(bi.targets[0]-bi.entry); out.push(`You risk ${P(risk)} per share to make ${P(rew)} — reward-to-risk ${(rew/risk).toFixed(1)} to 1 (1.5+ is the minimum we like).`); }
    if(bi.reasons&&bi.reasons.length) out.push('Why: '+E(bi.reasons.slice(0,3).join(' · ')));
    out.push('This is the chart only. Check the Morning Scan card for news, insiders and the AI debate before acting.');
    return out;
  }
  if(k==='stop'){
    const st=bi.stop||(f.sup[0]&&f.sup[0]*0.98);
    return [`A sensible stop is ${P(st)}${st?` (${pc(st,f.last)} from now)`:''}.`,
      `It sits just under support, so if price falls there the reason you bought is gone. The stock normally swings about ${f.atr.toFixed(1)}% a day — a stop tighter than ~2x that gets hit by normal noise.`,
      'Decide the stop BEFORE buying, and size the position so that being stopped costs you an amount you accept (e.g. 1% of your account).'];
  }
  if(k==='vol'){
    const x=f.va?f.lv/f.va:null;
    return [x==null?'No volume data.':`Today's volume is ${x.toFixed(1)}x its 20-day average — ${x>=1.5?g('heavy: many people are active, so the move is more believable'):x<=0.7?y('light: few people involved, moves are less reliable'):'about normal'}.`,
      'Price up on heavy volume = real buying. Price up on thin volume = could fade. Price down on heavy volume = real selling.'];
  }
  if(k==='risk'){
    return [`It typically moves about ${f.atr.toFixed(1)}% in a day. Over the last 5 days: ${f.chg5==null?'—':(f.chg5>=0?'+':'')+f.chg5.toFixed(1)+'%'}.`,
      `So on a $1,000 position expect roughly $${(f.atr*10).toFixed(0)} up or down on a normal day, more on news.`,
      f.atr>=4?r('This is a very volatile stock — use a smaller position.'):f.atr>=2.5?y('Moderately volatile.'):g('Relatively calm.')];
  }
  if(k==='flip'){
    const dn=f.s50!=null?P(f.s50):P(f.sup[0]);
    return [`Turns bearish if: price closes below the 50-day (${P(f.s50)}) or below support ${P(f.sup[0])}, especially on heavy volume.`,
      `Turns more bullish if: price closes above resistance ${P(f.res[0])} on above-average volume, with RSI not yet over 70.`,
      'A view is only useful if you know what would prove it wrong — write that level down before you trade.'];
  }
  if(k==='lines'){
    return ['Blue line = 20-day average (the short-term trend). Yellow = 50-day (the medium trend, where many funds buy dips). Purple = 200-day (the long-term trend; below it a stock is considered broken).',
      'Green candle = price closed higher that day; red = lower. The thin wicks are the day\'s high and low.','White ENTRY, red STOP and green T1/T2 lines are XANTHUM\'s trade plan. Dashed green/red = support/resistance. Bottom pane = RSI. Faint bars at the bottom = volume.'];
  }
  if(k==='x2050'){
    const c=f.x2050, g=f.gap2050; if(g==null) return ['Not enough history for the 20/50-day lines.'];
    const now=g>0?'The blue 20-day line is ABOVE the orange 50-day (short-term strength).':'The blue 20-day line is BELOW the orange 50-day (short-term weakness).';
    const rec=c?`The last cross was ${c.age} day${c.age===1?'':'s'} ago (${c.dir==='up'?g_('blue crossed UP through orange'):r_('blue crossed DOWN through orange')}).`:'No cross in the last ~4 months.';
    return [now+' '+rec+` Gap now: ${g.toFixed(1)}%.`,
      'If blue crosses UP through orange: short-term buyers are taking over — often the start of a push higher, best when volume is above average and price is also above the 200-day. A "buy the dip" signal, not a guarantee.',
      'If blue crosses DOWN through orange: the short-term trend has turned weak — often a pullback to the 50-day or deeper. Many traders tighten stops or wait.',
      'Weakness of this signal: it is LATE (the move has already started) and gives false alarms in sideways markets — confirm with volume and RSI.'];
  }
  if(k==='x50200'){
    const c=f.x50200, g=f.gap50200; if(g==null) return ['Not enough history for the 200-day line (need ~10 months of data — try the 2Y range).'];
    const now=g>0?g_('The 50-day is ABOVE the 200-day: long-term uptrend structure (a "golden cross" state).'):r_('The 50-day is BELOW the 200-day: long-term downtrend structure (a "death cross" state).');
    const rec=c?`Last cross: ${c.age} days ago (${c.dir==='up'?'golden cross':'death cross'}).`:'No cross in the last ~4 months.';
    return [now+' '+rec,
      'Golden cross (50 up through 200): big institutions read it as a trend change to bullish. Historically it is slow and late — the stock often already rose 10-20% — but uptrends that follow tend to last months.',
      'Death cross (50 down through 200): trend change to bearish; stocks often keep drifting lower or chop for weeks. But it often arrives near a short-term bottom, so it is a warning, not a sell-everything order.',
      'Best use: only take buys when the stock is above its 200-day; treat a cross as confirmation, not a trigger.'];
  }
  if(k==='mom'){
    const up=f.rsi!=null&&f.rsi5!=null&&f.rsi>f.rsi5, mh=f.mh;
    const m1=mh>0?g_('MACD momentum is POSITIVE'):r_('MACD momentum is NEGATIVE'); const improving=f.mh5!=null?(mh>f.mh5?'and strengthening':'but fading'):'';
    return [`${m1} ${improving}. RSI is ${f.rsi==null?'—':f.rsi.toFixed(0)} and ${up?'rising':'falling'} vs 5 days ago (${f.rsi5==null?'—':f.rsi5.toFixed(0)}). Last 5 days: ${f.chg5==null?'—':(f.chg5>=0?'+':'')+f.chg5.toFixed(1)+'%'}.`,
      'Rising price + rising RSI + MACD above its signal = momentum agrees with the trend (healthy). Price makes a new high but RSI does not = "divergence", an early warning the push is tiring.',
      mh>0&&up?'Right now momentum supports the trend.':mh<0&&!up?'Right now momentum is against you — wait for it to turn.':'Momentum is mixed: price and indicators do not fully agree, so size small or wait.'];
  }
  if(k==='setup'){
    const L=f.last, out=[]; const above200=f.s200!=null&&L>f.s200, above50=f.s50!=null&&L>f.s50;
    const nearHi=f.hi?(L/f.hi-1)*100:null, d50=f.s50?(L/f.s50-1)*100:null;
    let name,exp;
    if(f.rsi!=null&&f.rsi<30&&above200){ name=g_('Oversold dip in an uptrend'); exp='A strong stock that fell hard in a few days. XANTHUM tested this: buying such dips (especially when the whole market also dipped) has won more often than not over 10 days — but only if the long-term trend (200-day) is intact.'; }
    else if(L>f.hi20&&(f.vx||0)>=1.5){ name=g_('Breakout on volume'); exp='Price closed above its 20-day high on heavy volume. Breakouts follow through only sometimes — XANTHUM\'s own test found no reliable edge, so use a tight stop under the breakout level and do not chase far above it.'; }
    else if(above200&&above50&&d50!=null&&d50<4&&d50>-1){ name=g_('Pullback to the 50-day in an uptrend'); exp='The stock is resting on its 50-day average inside an uptrend — a classic place buyers step in. Valid while it holds the 50-day; if it closes below it, the idea is wrong.'; }
    else if(above200&&above50&&nearHi!=null&&nearHi>-3){ name=y_('Trending near its high'); exp='Strong, but already extended. Better entries usually come on a pullback; if you buy here, use a stop below the 20-day line.'; }
    else if(!above200&&!above50){ name=r_('Downtrend / broken chart'); exp='Below both long-term lines. Avoid buying until it reclaims the 50-day, or only trade it as a short-term bounce with a very tight stop.'; }
    else { name=y_('No clear setup'); exp='Price is between its lines with no strong signal. A skipped trade is a valid decision.'; }
    return [`Setup: ${name}.`,exp,'XANTHUM only trusts setups it has tested on years of data (leader dip, shock, power, V-reversal). See "Where do I sit in the playbook" on the Market Pulse page for what is favoured right now.'];
  }
  if(k==='brk'){
    return [`Break UP: a daily close above ${P(f.res[0]||f.hi20)} (the nearest resistance), ideally on volume 1.5x+ average. Then the old ceiling becomes the new floor; a retest of it is the lower-risk entry.`,
      `Break DOWN: a daily close below ${P(f.sup[0]||f.lo20)} (nearest support) or below the 50-day ${P(f.s50)}. That usually brings a drop to the next support ($${f.s200?px(f.s200):'—'} 200-day is a big one) — exit or cut size, do not average down.`,
      'False breaks are common: wait for the CLOSE (not just an intraday poke) and look at volume.'];
  }
  return ['I can answer: trend, overbought/oversold, support/resistance, buy or not, stop, volume, volatility, what would change the view. Tap one of the buttons.'];
}
let taHist=[];
function taAsk(k,qText){
  const sym=$('#taTk').value; const o=charts.find(c=>c.sym===sym&&c.data&&c.data.bars); const out=$('#taOut');
  if(!o){ out.innerHTML='<div class="taA">Load a chart first.</div>'; return; }
  const lines=taAnswer(k,taFacts(o));
  taHist.unshift(`<div class="taA"><b class="q">${E(qText||'')} · ${E(sym)}</b>${lines.map((l,i)=>i===lines.length-1&&lines.length>1?`<i>${l}</i>`:`<div>${l}</div>`).join('')}</div>`);
  taHist=taHist.slice(0,4); out.innerHTML=taHist.join('');
}
function taGuess(q){
  q=q.toLowerCase();
  const m=[['50.*200|golden|death cross|ma200|200.*cross','x50200'],['cross|orange|blue|yellow|purple|ma20|ma50|crosses','x2050'],['momentum|macd|strength|accelerat|fading|diverg','mom'],['setup|pattern|strategy|what is this|dip|pullback','setup'],['break ?out|break ?down|breaks|resistance break|breaks below','brk'],['trend|up or down|direction|uptrend|downtrend','trend'],['rsi|overbought|oversold|hot|expensive','rsi'],['support|resist|level|floor|ceiling','levels'],['buy|sell|enter|should i|good time|worth','buy'],['stop|exit|cut loss','stop'],['volume|liquid','vol'],['volatil|swing|risk|move a day|safe','risk'],['change|wrong|break|invalid|flip','flip'],['line|colour|color|average|sma|candle|mean','lines']];
  for(const [re,k] of m){ if(new RegExp(re).test(q)) return k; } return 'x';
}
document.addEventListener('click',e=>{ const c=e.target.closest&&e.target.closest('#taChips span'); if(c){ taAsk(c.dataset.k,c.textContent); } if(e.target.id==='taGo'){ const q=$('#taQ').value.trim(); if(q){ const k=taGuess(q); taAsk(k,q); } } });
document.addEventListener('keydown',e=>{ if(e.target.id==='taQ'&&e.key==='Enter'){ const q=e.target.value.trim(); if(q) taAsk(taGuess(q),q); } });
let trmDesk='All';
window.trmPush=async()=>{ let st='unsupported'; try{ st=await pushState(); }catch(_){} if(st==='on'){ await pushOff(); } else if(st==='off'){ await pushOn(); } else alert(st==='denied'?'Notifications are blocked — allow them in the browser site settings (lock icon).':'This browser cannot turn on notifications here.'); trmPushLabel(); };
async function trmPushLabel(){ let st='unsupported'; try{ st=await pushState(); }catch(_){} const b=$('#trmPushBtn'); if(b) b.textContent=st==='on'?'Notifications: on':'Turn on notifications'; }
async function trmFeed(){
  let d; try{ d=await (await fetch('/api/notifications?limit=120')).json(); }catch(e){ return; }
  trmPushLabel();
  const col=(typeof deskCol==='function')?deskCol:()=>'#9aa0a6';
  const mine=$('#trmMine').checked; let items=d.items||[];
  if(mine) items=items.filter(x=>(x.tickers||[]).some(t=>held.includes(t)));
  const desks=['All',...[...new Set(items.map(x=>x.desk).filter(Boolean))].sort((p,q)=>(q==='Urgent')-(p==='Urgent'))]; if(!desks.includes(trmDesk)) trmDesk='All';
  $('#trmDesks').innerHTML=desks.map(k=>`<span class="${k===trmDesk?'on':''}" data-d="${E(k)}" style="${k!=='All'?'color:'+col(k)+';':''}">${E(k)}</span>`).join('');
  $('#trmDesks').querySelectorAll('span').forEach(s=>s.onclick=()=>{ trmDesk=s.dataset.d; trmFeed(); });
  if(trmDesk!=='All') items=items.filter(x=>x.desk===trmDesk);
  const fi=x=>new Date(x).toISOString().slice(0,10), t0=fi(Date.now()), y0=fi(Date.now()-864e5); let cd='',fh='';
  items.forEach(x=>{ const dd=(x.at||'').slice(0,10); if(dd!==cd){ cd=dd; fh+=`<div class="trmDay">${dd===t0?'Today':dd===y0?'Yesterday':E(dd)}</div>`; }
    fh+=`<div class="trmFd${x.read?'':' unr'}" onclick="window.inboxToggle&&inboxToggle(true,'${E(x.id)}')"><time>${E((x.at||'').slice(11,16))}</time><span class="d" style="color:${col(x.desk)}">${E(x.desk)}</span>${(x.tickers||[]).slice(0,2).map(t=>`<span class="tk">${E(t)}</span>`).join('')}<b>${E(x.title)}</b>${x.body?`<small>${E(String(x.body).slice(0,140))}</small>`:''}</div>`; });
  $('#trmFeedBody').innerHTML=fh||'<div class="trmFd">Nothing yet.</div>';
}
})();
</script>
<style id="sigCss">
#page-signals{max-width:860px}
.sgH{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:#8b9096;margin:22px 0 8px}
.sg{border:1px solid #23252a;border-radius:6px;background:#0d0e10;padding:14px 16px;margin:0 0 10px}
.sg .r{display:grid;grid-template-columns:104px 1fr;gap:10px;padding:5px 0;align-items:baseline}
.sg .r+.r{border-top:1px solid #1b1d21}
.sg .k{font-size:10.5px;letter-spacing:.07em;text-transform:uppercase;color:#8b9096}
.sg .v{color:#e6e7e9;font-size:14px;line-height:1.45}
.sg .v.rec{font-weight:600;font-size:15px}
.sg .v.rec.buy{color:#22c55e}.sg .v.rec.sell{color:#ef4444}.sg .v.rec.wait{color:#eab308}
.sg ul{margin:0;padding-left:16px}.sg li{margin:2px 0;color:#c9ccd1}
.sg .ft{margin-top:8px;font-size:12px;color:#8b9096}.sg .ft a{color:#c9ccd1;cursor:pointer;text-decoration:underline;margin-right:12px}
.sgN{padding:9px 0;border-top:1px solid #1b1d21;display:flex;gap:12px;font-size:13.5px;color:#e6e7e9}.sgN time{color:#8b9096;min-width:92px;font-size:12px}
.sgNote{font-size:12px;color:#8b9096;margin-top:18px;line-height:1.5}
#sgModal{position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:400;display:flex;align-items:center;justify-content:center;padding:16px}
#sgModal .sg{max-width:620px;width:100%;margin:0;max-height:86vh;overflow:auto}
#sgModal .x{float:right;cursor:pointer;color:#8b9096;font-size:13px;border:1px solid #2a2c30;border-radius:4px;padding:3px 9px}
@media(max-width:700px){ .sg .r{grid-template-columns:1fr;gap:2px} }
</style>
<script id="sigJs">
(function(){
  const es=x=>String(x==null?'':x).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
  const cls=a=>/^(BUY|ADD|SMALL STARTER)/i.test(a)?'buy':/^(SELL|TRIM|AVOID|TAKE)/i.test(a)?'sell':'wait';
  const card=(det,rec,reasons,foot)=>`<div class="sg"><div class="r"><div class="k">XANTHUM detected</div><div class="v">${es(det)}</div></div>
    <div class="r"><div class="k">Recommends</div><div class="v rec ${cls(rec)}">${es(rec)}</div></div>
    ${reasons&&reasons.length?`<div class="r"><div class="k">Reasons</div><div class="v"><ul>${reasons.slice(0,3).map(x=>`<li>${es(x)}</li>`).join('')}</ul></div></div>`:''}${foot?`<div class="ft">${foot}</div>`:''}</div>`;
  const sent=t=>String(t||'').split(/(?<=[.!?])\s+/).map(x=>x.trim()).filter(Boolean);
  const usd=v=>v==null||v===''||isNaN(+v)?'—':(window.__CUR||'$')+(+v).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});
  const tile=(l,v,c)=>`<div class="pcell"><div class="plab">${l}</div><div class="pval ${c||''}">${usd(v)}</div></div>`;
  const arr='<svg class="parr" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';
  const why=rs=>(rs&&rs.length)?`<details class="pall"><summary><span>How XANTHUM decided</span>${arr}</summary><ol class="sgWhy">${rs.slice(0,3).map(x=>`<li>${es(x)}</li>`).join('')}</ol></details>`:'';
  const top=(tk,verd,vc,right)=>`<div class="ptop"><div class="pid"><a class="ptk" href="javascript:void 0" onclick="openResearch('${es(tk)}')">${es(tk)}</a></div><div class="pverd ${vc}">${es(verd)}</div><div class="pconv">${right||''}</div></div>`;
  const fmtAt=window.fmtAt=function(iso){ if(!iso) return ''; const d=new Date(String(iso).length<=16?iso+':00':iso); if(isNaN(d)) return '';
    return d.toLocaleDateString('en-GB',{weekday:'short',day:'numeric',month:'short'})+', '+d.toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit'}); };
  const conf=(c,note)=>c?`<span class="sgConf"><b>${es(c)}</b><span>%</span><i>confidence</i></span>`:'';
  const cnote=n=>'';
  const whyC=(rs,n)=>(rs&&rs.length)?`<details class="pall"><summary><span>How XANTHUM decided</span>${arr}</summary><ol class="sgWhy">${rs.slice(0,3).map(x=>`<li>${es(x)}</li>`).join('')}</ol>${cnote(n)}</details>`:'';
  const whyV=(v,n)=>{ const row=(lab,xs)=>(xs||[]).map((y,i)=>`<li class="vw ${es(y.tone)}"><span class="vl">${i?'':lab}</span><span>${es(y.text)}</span></li>`).join('');
    return `<details class="pall"><summary><span>How XANTHUM decided</span>${arr}</summary><ul class="sgV">${row('Past',v.past)}${row('Now',v.current)}${row('Ahead',v.future)}</ul>${cnote(n)}</details>`; };
  const holdCard=h=>{ const vc=/SELL|TRIM/.test(h.action)?'r':h.action==='ADD'?'g':'m';
    return `<div class="sigcard ${vc}">${top(h.ticker,h.action,vc,conf(h.confidence,h.conf_note))}
      ${h.at?`<div class="ptags"><span class="ptag dim">Checked ${es(fmtAt(h.at))}</span></div>`:''}
      <div class="pgrid">${tile('Price',h.price)}${tile('Support',h.support,'g')}${tile('Resistance',h.resistance,'r')}${tile('Exit line',h.stop,'r')}</div>
      ${h.do?`<div class="sgDo">${es(h.do)}</div>`:''}${h.catalyst?`<div class="sgCat"><b>Catalyst</b> ${es(h.catalyst)}</div>`:''}${whyC(h.reasons,h.conf_note)}</div>`; };
  const sugCard=x=>{ const up=x.dir==='UP', vc=up?'g':'r';
    return `<div class="sigcard ${vc}">${top(x.ticker,(up?'▲ UP · ':'▼ DOWN · ')+x.action,vc,up?conf(x.confidence,x.conf_note):'')}
      <div class="ptags"><span class="ptag">${es(x.setup||'')}</span>${x.news?'<span class="ptag dim">news idea</span>':up?'<span class="ptag dim">tested setup</span>':''}${x.at?`<span class="ptag dim">Signalled ${es(fmtAt(x.at))}</span>`:''}</div>
      <div class="pgrid">${tile(up?'Entry':'Price',x.entry)}${tile('Support',x.support,'g')}${tile('Resistance',x.resistance,'r')}${up?tile('Stop',x.stop,'r')+tile('Target',x.target,'g'):''}</div>
      <div class="sgDo">${es(x.detected||'')}</div>${x.views?whyV(x.views,x.conf_note):whyC(x.reasons,x.conf_note)}${guardBlock(x.guard)}</div>`; };
  const guardBlock=g=>{ return '';
    const L=[g.cost_line,g.baseline,g.wrong_if,g.open_note,g.size_note].filter(Boolean);
    return `<details class="pall"><summary><span>Evidence: ${es(String(g.evidence_level).toUpperCase())} · cost and risk check</span>${arr}</summary><ol class="sgWhy">${L.map(t=>`<li>${es(t)}</li>`).join('')}</ol><div class="sgCn">${es(g.evidence_note||'')}</div></details>`; };
  window.loadSignals=async function(){
    const box=document.getElementById('sigBox'); if(!box) return;
    let d={};
    try{ d=await fetch('/api/signals').then(r=>r.json()); }
    catch(e){ box.innerHTML='<div class="empty">Could not load. <a href="javascript:loadSignals()">Try again</a></div>'; return; }
    const br=d.brain||{};
    let h=br.label?`<div class="sgBrainLine"><b>${es(br.label)}</b> ${es((br.plan||'').split('. ').slice(0,2).join('. '))}</div>`:'';
    const sc=d.scanned||{};
    if(sc.stale) h+=`<div class="sgStale">Today's buy list is not ready yet — XANTHUM is still checking yesterday's US close${sc.expected?` (${es(sc.expected)})`:''}${sc.bar?`; the last finished check was the ${es(sc.bar)} close`:''}. It runs by itself a minute after XANTHUM starts; this page updates when it is done.</div>`;
    else if(sc.at) h+=`<div class="sgScan">Tested setups scanned ${es(fmtAt(sc.at))} · ${es(sc.bar||'')} US close</div>`;
    h+='<div class="sgH">What to buy</div>';
    h+=(d.suggested||[]).map(sugCard).join('')||'<div class="sgEmpty">Nothing clears the bar today. No signal is a signal.</div>';
    box.innerHTML=h;
  };
  window.loadPmHold=async function(){
    const box=document.getElementById('pmHold'); if(!box) return;
    let d={}; try{ d=await fetch('/api/signals').then(r=>r.json()); }catch(e){ box.innerHTML='<div class="empty">Could not load.</div>'; return; }
    box.innerHTML=(d.holdings||[]).map(holdCard).join('')||'<div class="sgEmpty">No holdings yet. Add one on the Portfolio page.</div>';
  };
  window.evOpen=async function(id){
    let m=document.getElementById('sgModal'); if(m) m.remove();
    m=document.createElement('div'); m.id='sgModal'; m.innerHTML='<div class="sg"><span class="spin"></span> loading…</div>';
    m.onclick=e=>{ if(e.target===m||e.target.classList.contains('x')) m.remove(); };
    document.body.appendChild(m);
    let d; try{ d=await (await fetch('/api/event-brief?id='+encodeURIComponent(id))).json(); }catch(e){ d={error:'Could not load'}; }
    if(d.error){ m.innerHTML=`<div class="sg"><span class="x">Close</span><div class="v">${es(d.error)}</div></div>`; return; }
    m.innerHTML=card(d.detected+(d.when?' · '+d.when:''), d.recommends, d.reasons, (d.ticker?`<a onclick="document.getElementById('sgModal').remove();openResearch('${es(d.ticker)}')">Open ${es(d.ticker)}</a>`:'')).replace('<div class="sg">','<div class="sg"><span class="x">Close</span>');
  };
  document.addEventListener('keydown',e=>{ if(e.key==='Escape'){ const m=document.getElementById('sgModal'); if(m) m.remove(); } });
  setTimeout(()=>{ const t=document.querySelector('.navtab.on'); if(t&&t.dataset.page==='signals') loadSignals(); },400);
  setInterval(()=>{ const p=document.getElementById('page-signals'); if(p&&!p.classList.contains('hidden')) loadSignals(); },120000);
})();
</script>
<style id="histReasons">
.hrs{margin:6px 0 4px;padding-left:20px;font-size:13px;line-height:1.5;color:#e6e7e9}
.hrs li{padding:3px 0}
.hrx{font-size:12.5px;color:#8b9096;padding:4px 0}
.hrx b{color:#e6e7e9;font-weight:600;margin-right:6px}
</style>
<style id="polish1114">
/* 2026-11-14 UI polish pass (owner: "more professional, easy to use, find what's inconvenient + bugs"). Small fixes only — delete this block to undo the CSS part. */
.ptags{flex-wrap:wrap;row-gap:4px}.ptag{white-space:nowrap}
.sgConf{display:inline-flex;align-items:baseline;gap:2px}.sgConf i{font-style:normal;font-size:10px;letter-spacing:.06em;text-transform:uppercase;color:#8b9096;margin-left:5px}
.pill.warn,#conn .pill{white-space:nowrap}
.ptF{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
@media(min-width:600px) and (max-width:1100px){#ptSummary .hero{grid-template-columns:1fr 1fr}}
#dwBtn{margin-top:6px}
button,.btn,.navtab,[onclick],summary,select{cursor:pointer}
:focus-visible{outline:2px solid #6aa9ff;outline-offset:2px}
@media(prefers-reduced-motion:reduce){*{animation-duration:.01ms!important;transition-duration:.01ms!important}}
</style>
<style id="engineOnly">
/* 2026-11-10 owner: one engine. Grok, Developer Lab, Voices/Prediction/Scenarios, Market Pulse and Charts are out of the menu
   (code kept; delete this block to bring them back). Market Brain now sits on top of the Signals page. */
.navtab[data-page="fund"],.navtab[data-page="devlab"],.navtab[data-page="voices"],.navtab[data-page="scenario"],.navtab[data-page="pulse"],.navtab[data-page="charts"],.navtab[data-page="scan"],.navtab[data-page="terminal"]{display:none!important}
/* one page: Morning Scan lives inside Research as "Market research" */
#page-signals .sigcard,#page-pm .sigcard{margin-bottom:10px}
#page-pm{max-width:860px}
#page-signals #scanCards .pstage:nth-of-type(n+4){display:none}
#page-signals #scanCards:empty,#page-signals #scanCards:empty+*{display:none}
#page-scan .hzbar,#page-scan #longBox,#page-scan #scanForming,#page-scan>div:has(>#engineEvents),#page-scan>.panel:has(#ssBtn){display:none!important}
#page-pm .pall summary{cursor:pointer;min-height:40px;display:flex;align-items:center;justify-content:space-between}
#page-signals .ptk{color:inherit;text-decoration:none;cursor:pointer}
#page-signals .ptk:hover{text-decoration:underline}
#page-signals .pverd{font-size:13px;letter-spacing:.06em}
.sgDo{margin-top:12px;font-size:14px;line-height:1.5;color:#e6e7e9}
.sgCat{margin-top:8px;font-size:13px;line-height:1.5;color:#c9ccd1}.sgCat b{font-size:10.5px;letter-spacing:.07em;text-transform:uppercase;color:#8b9096;margin-right:8px;font-weight:500}
.sgV{list-style:none;margin:10px 0 2px;padding:0;font-size:13.5px;line-height:1.5;color:#c9ccd1}.sgV li{display:flex;gap:12px;margin:5px 0;padding-left:8px;border-left:2px solid #2b2e33}.sgV li.for{border-color:#3ecf8e}.sgV li.against{border-color:#ff6b6b}.sgV .vl{flex:0 0 52px;color:#8b9096;font-size:11px;letter-spacing:.06em;text-transform:uppercase;padding-top:2px}
.sgWhy{margin:10px 0 2px;padding-left:20px;color:#c9ccd1;font-size:13.5px;line-height:1.55}.sgWhy li{margin:4px 0}
.sgBrainLine{font-size:13.5px;line-height:1.5;color:#c9ccd1;padding:2px 0 4px}.sgBrainLine b{color:#e6e7e9;letter-spacing:.05em;margin-right:8px}
.sgEmpty{border:1px dashed #2a2c30;border-radius:6px;padding:18px;color:#8b9096;font-size:13.5px}
#page-signals .pall summary{cursor:pointer;min-height:40px;display:flex;align-items:center;justify-content:space-between}
@media(max-width:700px){ #page-signals .pgrid{grid-template-columns:repeat(3,minmax(0,1fr))} .ibDF .pri{display:none} }
.sg{position:relative}
.sgC{position:absolute;top:12px;right:14px;font-size:13px;font-weight:700;color:#3fb950;font-variant-numeric:tabular-nums}
.sgBrain .v{font-size:13.5px}
</style>
<script id="engineOnlyJs">
(function(){ const gone=['fund','devlab','voices','scenario','pulse','charts','scan','terminal'];
  try{ /* 2026-11-12: Market research removed (same job as Research any ticker); Signals is the one list */
    const pg=document.getElementById('pmgr'), slot=document.getElementById('pmSlot');
    if(pg&&slot){ const pn=pg.closest('.panel'), ph=pn&&pn.previousElementSibling; if(ph&&ph.tagName==='H2') ph.remove(); if(pn) slot.appendChild(pn); }
    const cf=document.getElementById('cfBtn'); if(cf){ const pn=cf.closest('.panel'), ph=pn&&pn.previousElementSibling; if(ph&&ph.tagName==='H2') ph.remove(); if(pn) pn.remove(); const r=document.getElementById('cfResult'); if(r) r.style.display='none'; }
    const d=document.querySelector('.navtab[data-page="dash"]'); if(d){ d.removeAttribute('data-i18n'); d.textContent='Portfolio'; } }catch(e){}
  try{ if(gone.includes(localStorage.getItem('xPage'))) localStorage.setItem('xPage','signals'); }catch(e){}
  setTimeout(()=>{ const on=document.querySelector('.navtab.on'); if(on&&gone.includes(on.dataset.page)){ const t=document.querySelector('.navtab[data-page="signals"]'); if(t) t.click(); } },600);
})();
</script>
<style id="briefCss">
/* 2026-11-12 Research = one short news-first brief (research_brief.py). Old buttons hidden, old result boxes unused. */
#page-research #ddBtn,#page-research #pcBtn,#page-research #bcBtn,#page-research #rStopBtn,#page-research #rProg,#page-research #ddProg,#page-research #pbResult,#page-research #ddResult{display:none!important}
#page-research{max-width:860px}
.rbH{font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;color:#8b9096;margin:18px 0 6px;padding-top:12px;border-top:1px solid #1b1d21}
.rbS{margin:0;padding-left:20px;color:#e6e7e9;font-size:14px;line-height:1.5}.rbS li{margin:8px 0}
.rbS .ef{display:block;color:#c9ccd1;font-size:13.5px}
.rbS .tg{display:inline-block;font-size:10.5px;letter-spacing:.06em;text-transform:uppercase;margin-right:8px}
.rbS .tg.y{color:#ef4444}.rbS .tg.g{color:#22c55e}.rbS .tg.n{color:#8b9096}
.rbS a{color:#8b9096;font-size:12px;text-decoration:underline;margin-left:6px}
.rbP{display:grid;grid-template-columns:1fr auto auto auto auto;gap:4px 14px;font-size:13px;color:#c9ccd1;align-items:baseline}
.rbP .hd{font-size:10.5px;letter-spacing:.06em;text-transform:uppercase;color:#8b9096}
.rbP .ev{color:#e6e7e9}.rbP .ev small{display:block;color:#8b9096;font-size:12px}
.rbP .num{text-align:right;font-variant-numeric:tabular-nums}
.rbN{font-size:12px;color:#8b9096;margin-top:8px;line-height:1.45}
.lvS{font-weight:400;color:#8b9096;font-size:11px;text-transform:none;letter-spacing:0;margin-left:6px}
.lvCs{display:flex;flex-wrap:wrap;gap:6px 12px;margin-top:8px;font-size:11.5px}.lvC.g{color:#3fb950}.lvC.r{color:#e5534b}
.lvT{font-size:11px;color:#8b9096;text-transform:uppercase;letter-spacing:.06em;margin-top:12px}
.lvR{display:flex;justify-content:space-between;gap:10px;padding:6px 0;border-top:1px solid #1b1d21;font-size:12.5px;flex-wrap:wrap}
.lvZ{font-variant-numeric:tabular-nums;font-weight:600}.lvZ.g{color:#3fb950}.lvZ.r{color:#e5534b}.lvV{color:#8b9096;font-size:11.5px}
.rbBtm{font-size:13.5px;color:#c9ccd1;margin-top:6px;line-height:1.5}
.sgCn{font-size:12px;color:#8b9096;margin:6px 0 4px;line-height:1.45}
.sgStale{border:1px solid #5a4a16;background:#17140a;color:#e6d9a8;border-radius:6px;padding:10px 12px;font-size:13px;line-height:1.5;margin:8px 0}
.sgScan{font-size:12px;color:#8b9096;margin:4px 0 0}
@media(max-width:700px){ .rbP{grid-template-columns:1fr auto auto} .rbP .x3{display:none} #page-research .pgrid{grid-template-columns:repeat(3,minmax(0,1fr))} }
.rbK{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0;border:1px solid #1b1d21;border-radius:6px;margin:4px 0 6px}
.rbK>div{padding:8px 10px;border-right:1px solid #1b1d21}.rbK>div:last-child{border-right:0}
.rbK span{display:block;font-size:10.5px;letter-spacing:.05em;text-transform:uppercase;color:#8b9096}.rbK b{font-size:15px;color:#e6e7e9;font-variant-numeric:tabular-nums;font-weight:600}
.rbV{font-size:12px;letter-spacing:.08em;text-transform:uppercase;font-weight:600;margin:2px 0 6px}.rbV.g{color:#22c55e}.rbV.r{color:#ef4444}.rbV.y{color:#e6c35a}
.rbD summary{cursor:pointer;color:#8b9096;font-size:12px;margin-top:6px}.rbE{grid-template-columns:1fr auto auto;margin-top:6px}
.rbProg{border:1px solid #1b1d21;border-radius:8px;padding:18px 20px;background:#0d0e10}
.rbPT{font-size:15px;color:#e6e7e9;margin-bottom:12px}
.rbBar{height:4px;background:#1b1d21;border-radius:2px;overflow:hidden}.rbBar i{display:block;height:100%;background:#e6e7e9;transition:width .9s linear}
.rbPM{font-size:12px;color:#8b9096;margin:8px 0 12px;font-variant-numeric:tabular-nums}
.rbProg ol{list-style:none;margin:0;padding:0}.rbProg li{display:flex;align-items:center;gap:10px;font-size:13.5px;color:#5b6067;padding:5px 0}
.rbProg li .dot{width:8px;height:8px;border-radius:50%;border:1px solid #3a3e44;flex:none}
.rbProg li.done{color:#8b9096}.rbProg li.done .dot{background:#22c55e;border-color:#22c55e}
.rbProg li.now{color:#e6e7e9}.rbProg li.now .dot{border-color:#e6e7e9;animation:rbPulse 1s ease-in-out infinite}
@keyframes rbPulse{50%{background:#e6e7e9}}
@media(prefers-reduced-motion:reduce){.rbProg li.now .dot{animation:none;background:#e6e7e9}.rbBar i{transition:none}}
@media(max-width:700px){.rbK{grid-template-columns:repeat(2,minmax(0,1fr))}.rbK>div:nth-child(2){border-right:0}.rbK>div:nth-child(-n+2){border-bottom:1px solid #1b1d21}}
</style>
<script id="briefJs">
(function(){
  const es=x=>String(x==null?'':x).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
  const usd=v=>v==null||v===''||isNaN(+v)?'—':(window.__CUR||'$')+(+v).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});
  const tile=(l,v,c)=>`<div class="pcell"><div class="plab">${l}</div><div class="pval ${c||''}">${usd(v)}</div></div>`;
  const pc=v=>v==null?'—':`<span class="${v>=0?'g':'r'}">${v>=0?'+':''}${(+v).toFixed(1)}%</span>`;
  const mon=d=>{ const x=new Date(d+'T00:00:00'); return isNaN(x)?es(d):x.toLocaleDateString('en-GB',{month:'short',year:'numeric'}); };
  function earnHTML(e){
    if(!e) return '';
    const rows=(e.rows||[]).map(r=>`<div class="ev">${es(r.date)}</div><div class="num">${pc(r.move)}</div><div class="num">${pc(r.after5)}</div>`).join('');
    return `<div class="rbH">Earnings ${es(e.date)}${e.when?' · '+es(e.when):''} · ${e.days===0?'today':'in '+e.days+' day'+(e.days===1?'':'s')}</div>
      <div class="rbK"><div><span>Usual move</span><b>±${es(e.avg_move)}%</b></div><div><span>Likely range</span><b>${e.range?usd(e.range[0])+' – '+usd(e.range[1]):'—'}</b></div><div><span>Up after</span><b>${es(e.up)} of ${es(e.n)}</b></div><div><span>Biggest</span><b>${pc(e.best)} / ${pc(e.worst)}</b></div></div>
      <div class="rbN" style="color:#c9ccd1">${es(e.read)}</div>
      ${rows?`<details class="rbD"><summary>Past report days</summary><div class="rbP rbE"><div class="hd">Report day</div><div class="hd num">That day</div><div class="hd num">5 days after</div>${rows}</div></details>`:''}`;
  }
  function priceHTML(p){
    if(!p) return '';
    const vcls=/^CHEAP/.test(p.verdict||'')?'g':/NOT A DISCOUNT/.test(p.verdict||'')?'r':'y';
    return `<div class="rbH">Is this a good price?</div>
      <div class="rbV ${vcls}">${es(p.verdict||'')}</div>
      ${p.episodes!=null?`<div class="rbK"><div><span>Below 1-year high</span><b>${pc(p.below_high)}</b></div><div><span>3 months later (past drops)</span><b>${pc(p.m3)}</b></div><div><span>Normal 3 months</span><b>${pc(p.normal3)}</b></div><div><span>Up after 3 months</span><b>${p.up3!=null?p.up3+'%':'—'}</b></div></div>`:''}
      <div class="rbN" style="color:#c9ccd1">${es(p.read||'')}</div>
      ${p.street?`<div class="rbN">${es(p.street)}</div>`:''}`;
  }
  function levelsHTML(L){
    if(!L) return '';
    const vn={'1h':'1-hour','4h':'4-hour','D':'daily','W':'weekly','M':'monthly'};
    const z=(a,c)=>(a||[]).map(x=>`<div class="lvR"><span class="lvZ ${c}">${usd(x.zone[0])} – ${usd(x.zone[1])}</span><span class="lvV">${x.confirmed?'confirmed on ':'only on '}${(x.views||[]).map(v=>vn[v]||v).join(', ')} · ${x.touches} touches</span></div>`).join('');
    const tc=L.trend_checks?Object.entries(L.trend_checks).map(([k,v])=>`<span class="lvC ${v?'g':'r'}">${v?'✓':'✗'} ${es(k)}</span>`).join(''):'';
    return `<div class="rbH">Buy and sell levels <span class="lvS">checked on ${(L.views||[]).map(v=>vn[v]||v).join(' · ')} charts</span></div>
      <div class="rbK"><div><span>Trend</span><b>${es(L.trend||'—')}</b></div><div><span>Momentum (RSI ${L.rsi!=null?L.rsi:'—'})</span><b>${es(L.momentum||'—')}</b></div><div><span>Reward vs risk</span><b>${L.rr!=null?L.rr+'×':'—'}</b></div></div>
      ${tc?`<div class="lvCs">${tc}</div>`:''}
      ${L.entry?`<div class="rbN" style="color:#c9ccd1">Entry ${usd(L.entry)} — ${es(L.entry_note||'')}. Stop ${usd(L.stop)}. Target ${usd(L.target)}${L.hurdle?` (first hurdle ${usd(L.hurdle)})`:''}${L.target2?`, then ${usd(L.target2)}`:''}${L.projected_targets?' — projected (no resistance overhead)':''}.</div>`:`<div class="rbN" style="color:#c9ccd1">${es(L.entry_note||'')}</div>`}
      ${L.wait?`<div class="rbN" style="color:#e0b14a">${es(L.wait)}</div>`:''}
      ${z(L.resistances,'r')?`<div class="lvT">Resistance zones above</div>${z(L.resistances,'r')}`:''}
      ${z(L.supports,'g')?`<div class="lvT">Support zones below</div>${z(L.supports,'g')}`:''}
      ${L.phase_note?`<div class="rbN">${es(L.phase_note)}</div>`:''}
      `;
  }
  function render(d){
    const vc=d.verdict==='BUY'?'g':d.verdict==='NO BUY'?'r':'m';
    const st=(d.stories||[]).map(s=>{ const t=s.material==='YES'?(s.tone==='GOOD'?['g','Reaches the business']:['y','Reaches the business']):s.material==='NO'?['n','Noise for the business']:['n','Effect unclear'];
      return `<li>${s.title?`<b>${es(s.title)}.</b> `:''}${es(s.what)}${s.effect?`<span class="ef"><span class="tg ${t[0]}">${t[1]}</span>${es(s.effect)}</span>`:''}${s.src?`<a ${s.url?`href="${es(s.url)}" target="_blank" rel="noopener"`:''}>${es(s.src)}${s.date?' · '+es(s.date):''}</a>`:''}</li>`; }).join('');
    const pr=(d.precedents||[]).map(p=>`<div class="ev">${es(p.company||p.ticker)} (${es(p.ticker)}), ${mon(p.date)}<small>${es(p.event)}</small></div><div class="num">${pc(p.day)}</div><div class="num x3">${pc(p.low20)}</div><div class="num">${pc(p.m3)}</div><div class="num x3">${pc(p.m6)}</div>`).join('');
    return `<div class="sigcard ${vc}">
      <div class="ptop"><div class="pid"><span class="ptk">${es(d.ticker)}</span> <span class="pnm">${es(d.name&&d.name!==d.ticker?d.name:'')}</span></div><div class="pverd ${vc}">${es(d.verdict)}</div><div class="pconv"><b>${es(d.confidence)}</b><span>%</span></div></div>
      <div class="ptags"><span class="ptag dim">Researched ${es(window.fmtAt?window.fmtAt(d.at):d.at)}</span></div>
      <div class="pgrid">${tile('Price',d.price)}${tile('Support',d.support,'g')}${tile('Resistance',d.resistance,'r')}${tile('Stop',d.stop,'r')}${tile('Target',d.target,'g')}</div>
      <div class="sgDo">${es(d.plan||'')}</div>
      ${levelsHTML(d.levels)}
      ${st?`<div class="rbH">What is happening — biggest story first</div><ol class="rbS">${st}</ol>${d.ai?'':'<div class="rbN">The AI reader did not answer in time, so these are the newest headlines without interpretation. Press Refresh to try again.</div>'}`:'<div class="rbH">What is happening</div><div class="rbN">No company news found in the last 6 days.</div>'}
      ${(d.pending||[]).length?`<div class="rbH">What is pending</div><ul class="rbS">${d.pending.map(x=>`<li>${es(x)}</li>`).join('')}</ul>`:''}
      ${earnHTML(d.earnings)}${priceHTML(d.price_check)}
      ${pr?`<div class="rbH">How similar cases went</div><div class="rbP"><div class="hd">Case</div><div class="hd num">Worst day</div><div class="hd num x3">Low in a month</div><div class="hd num">3 months later</div><div class="hd num x3">6 months later</div>${pr}</div>`:''}
      <div class="rbH">Main reasons</div><ol class="rbS">${(d.reasons||[]).map(x=>`<li>${es(x)}</li>`).join('')}</ol>
      <div class="rbN"><a href="javascript:void 0" onclick="runBrief('${es(d.ticker)}',1)" style="color:#c9ccd1">Refresh</a></div></div>`;
  }
  const STEPS=['Reading the price chart','Collecting the latest news','Checking past earnings reactions','Checking if the price is cheap vs its own history','AI reading the headlines','Checking similar past cases','Writing the answer'];
  function progHTML(tk,p){
    const steps=p.steps||STEPS, cur=p.step||0, el=p.elapsed||0, left=p.left!=null?p.left:Math.max(0,48-el);
    const pct=Math.min(96,Math.round(100*el/Math.max(1,el+left)));
    return `<div class="rbProg" id="rbProg"><div class="rbPT">Researching <b>${es(tk)}</b></div>
      <div class="rbBar"><i style="width:${pct}%"></i></div>
      <div class="rbPM">${el}s · about ${left}s left</div>
      <ol>${steps.map((s,i)=>`<li class="${i<cur?'done':i===cur?'now':''}"><span class="dot"></span>${es(s)}</li>`).join('')}</ol>
      <div class="rbN">Cached answers come back instantly; a fresh read takes about 20–60 seconds.</div></div>`;
  }
  window.runBrief=async function(tk,fresh){
    tk=String(tk||'').trim().toUpperCase(); if(!tk) return;
    const box=document.getElementById('rResult'), b=document.getElementById('rBtn'), inp=document.getElementById('rTicker');
    const nm=(inp&&inp.dataset.pickedName)||'';
    if(b){ b.disabled=true; b.textContent='Reading…'; }
    box.innerHTML=progHTML(tk,{step:0,steps:STEPS,elapsed:0,left:48});
    const t0=Date.now(); let last={step:0,steps:STEPS,left:48};
    const tick=setInterval(async()=>{ try{ const p=await (await fetch('/api/brief-progress?t='+encodeURIComponent(tk))).json(); if(p&&p.running) last=p; }catch(e){}
      last.elapsed=Math.round((Date.now()-t0)/1000); if(document.getElementById('rbProg')) box.innerHTML=progHTML(tk,last); },1000);
    let d; try{ d=await (await fetch('/api/brief?t='+encodeURIComponent(tk)+(nm?'&name='+encodeURIComponent(nm):'')+(fresh?'&fresh=1':''))).json(); }catch(e){ d={error:'Could not load. Try again.'}; }
    clearInterval(tick);
    if(b){ b.disabled=false; b.textContent='Research'; }
    box.innerHTML=d.error?`<div class="empty a">${es(d.error)}</div>`:render(d);
  };
  const b=document.getElementById('rBtn');
  if(b){ b.textContent='Research'; b.onclick=()=>runBrief(document.getElementById('rTicker').value); }
  const m=document.getElementById('rMeta'); if(m) m.textContent='Short answer, news first. About 20 seconds.';
  window.openResearch=function(tk){ const t=document.querySelector('.navtab[data-page="research"]'); if(t) t.click();
    const inp=document.getElementById('rTicker'); if(inp){ inp.value=tk; delete inp.dataset.pickedName; } window.scrollTo({top:0}); runBrief(tk); };
})();
</script>
<style id="phoneFooter">
@media(max-width:700px){
  /* 2026-11-03: tab bar covered the end of long pages (Research). Room under every page + bar hides while scrolling down */
  body{padding-bottom:calc(96px + env(safe-area-inset-bottom))!important}
  .wrap,main,.content{padding-bottom:calc(96px + env(safe-area-inset-bottom))!important}
  #mbar{transition:transform .22s ease}
  body.mbHide #mbar{transform:translateY(105%)}
  body.mbHide #chatFab{opacity:0;pointer-events:none}
}
</style>
<script id="phoneFooterJs">
(function(){
  let last=window.scrollY||0, tick=false;
  addEventListener('scroll',()=>{
    if(tick)return; tick=true;
    requestAnimationFrame(()=>{
      tick=false;
      if(!matchMedia('(max-width:700px)').matches){document.body.classList.remove('mbHide');return;}
      const y=window.scrollY||0, d=y-last;
      if(y<80||d<-6) document.body.classList.remove('mbHide');          // near top / scrolling up → show
      else if(d>10) document.body.classList.add('mbHide');              // scrolling down → hide
      last=y;
    });
  },{passive:true});
  // bar always returns when a tab is tapped
  document.addEventListener('click',e=>{ if(e.target.closest&&e.target.closest('#mbar')) document.body.classList.remove('mbHide'); },true);
})();
</script>
<script id="phoneFlowJs">
(function(){
  const phone=()=>matchMedia('(max-width:700px)').matches;
  // chat button in the top bar (phone); opens the same assistant as the floating bubble
  const tb=document.querySelector('.topbar');
  if(tb&&!document.getElementById('tbChat')){
    const b=document.createElement('button'); b.id='tbChat'; b.setAttribute('aria-label','Ask XANTHUM');
    b.innerHTML='<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8 8 0 0 1-11.5 7.2L4 20l1-4.3A8 8 0 1 1 21 12z"/></svg>';
    b.onclick=()=>{ const f=document.getElementById('chatFab'); if(f) f.click(); };
    tb.appendChild(b);
  }
  const qs=document.getElementById('qsBox'); if(qs&&phone()) qs.placeholder='Search stocks';
  // Home order on the phone: totals -> Market Brain -> positions
  function placeBrain(){ const mb=document.getElementById('mBrain'), pos=document.querySelector('section.dw[data-w="positions"]');
    if(!mb||!pos) return; if(phone()){ if(mb.nextElementSibling!==pos) pos.parentNode.insertBefore(mb,pos); }
    else { const pd=document.getElementById('page-dash'); if(pd&&mb.parentNode!==pd) pd.insertBefore(mb,pd.firstChild); } }
  placeBrain(); addEventListener('resize',placeBrain);
  // tap a position card to open/close its plan (buttons and links keep working)
  document.addEventListener('click',e=>{ if(!phone()) return; const c=e.target.closest&&e.target.closest('.pcard');
    if(!c||e.target.closest('button,a,input,select')) return; c.classList.toggle('open'); });
  // tab bar: every tab change starts at the top; tapping the tab you're on scrolls back up
  if(window.mGo&&!window.mGo._pf){ const og=window.mGo; let last=null;
    window.mGo=function(p){ const same=(p===last); const r=og.apply(this,arguments); last=p;
      if(phone()) window.scrollTo({top:0,behavior:same?'smooth':'auto'}); return r; }; window.mGo._pf=1;
  }
  // Research: one-tap chips for the stocks you hold
  function quick(){ const host=document.querySelector('#page-research .panel'); if(!host) return;
    let q=document.getElementById('rQuick'); if(!q){ q=document.createElement('div'); q.id='rQuick'; host.appendChild(q); }
    const tks=[...new Set([...document.querySelectorAll('.pcard .ptk')].map(e=>e.textContent.trim()))].slice(0,10);
    q.innerHTML=tks.length?'<i>Your stocks</i>'+tks.map(t=>`<span data-t="${t}">${t}</span>`).join(''):'';
  }
  document.addEventListener('click',e=>{ const s=e.target.closest&&e.target.closest('#rQuick span'); if(!s) return;
    const i=document.getElementById('rTicker'); if(i){ i.value=s.dataset.t; const b=document.getElementById('rBtn'); if(b) b.click(); } });
  quick(); setInterval(quick,15000);
  // 2026-10-31 pull-to-refresh (phone): drag down from the top of any page → that page reloads its data
  const REF={dash:()=>{loadPortfolio();loadHoldVerdicts&&loadHoldVerdicts();},paper:()=>loadPaperTrades(),pulse:()=>{loadPulse();loadMarketBrain();},
             history:()=>loadHistory(),scan:()=>{typeof loadEngineEvents==='function'&&loadEngineEvents();}};
  let y0=null,pulling=false; const ind=document.createElement('div'); ind.id='ptr';
  ind.innerHTML='<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M21 12a9 9 0 1 1-3-6.7"/><path d="M21 3v6h-6"/></svg>';
  document.body.appendChild(ind);
  const cur=()=>{const p=[...document.querySelectorAll('[id^=page-]')].find(e=>!e.classList.contains('hidden')&&e.offsetParent!==null);return p?p.id.slice(5):null;};
  addEventListener('touchstart',e=>{ if(!phone()||window.scrollY>0||document.getElementById('inbox')?.classList.contains('open')) {y0=null;return;} y0=e.touches[0].clientY; },{passive:true});
  addEventListener('touchmove',e=>{ if(y0==null) return; const dy=e.touches[0].clientY-y0; if(dy>0&&window.scrollY<=0){ pulling=dy>70;
    ind.style.transform=`translate(-50%,${Math.min(dy,110)*0.6}px) rotate(${dy*3}deg)`; ind.style.opacity=Math.min(1,dy/70); ind.classList.toggle('ready',pulling);} },{passive:true});
  addEventListener('touchend',()=>{ if(y0==null) return; const go=pulling; y0=null; pulling=false; ind.classList.remove('ready');
    if(go){ ind.classList.add('spin'); const f=REF[cur()]; try{ f?f():location.reload(); }catch(e){}
      setTimeout(()=>{ind.classList.remove('spin');ind.style.opacity=0;ind.style.transform='translate(-50%,0)';},900); }
    else { ind.style.opacity=0; ind.style.transform='translate(-50%,0)'; } },{passive:true});
})();
</script>
<style id="uxPolish">
/* 2026-10-31 UX polish (ui-ux-pro-max): numbers keep a fixed width so live prices don't jitter as they tick */
body{font-variant-numeric:tabular-nums}
#ptr{position:fixed;left:50%;top:calc(env(safe-area-inset-top,0px) + 54px);z-index:400;width:36px;height:36px;border-radius:50%;
  background:#16181c;border:1px solid #2a2d33;color:#cfd3d9;display:flex;align-items:center;justify-content:center;opacity:0;
  transform:translate(-50%,0);pointer-events:none;transition:opacity .15s}
#ptr.ready{color:#fff;border-color:#5b6270}
#ptr.spin svg{animation:ptrspin .7s linear infinite}
@keyframes ptrspin{to{transform:rotate(360deg)}}
@media(min-width:701px){#ptr{display:none}}
@media(prefers-reduced-motion:reduce){#ptr.spin svg{animation:none}}
</style>
</body></html>
"""


def page() -> str:
    """Injects the 中文 dictionary (i18n_zh.json) into the page at serve
    time, so the dictionary can be edited without touching this file.
    Re-read on every page load — cheap, and a restart isn't needed after
    editing translations."""
    import json
    from pathlib import Path
    try:
        data = json.loads((Path(__file__).parent / "i18n_zh.json").read_text(encoding="utf-8"))
        data.pop("_about", None)
        blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    except Exception as e:
        print(f"[webui] i18n_zh.json not loaded ({e}) — 中文 toggle will only translate via /api/translate")
        blob = "null"
    try:
        import market_cfg
        mkt = market_cfg.MARKET or ""
    except Exception:
        mkt = ""
    return PAGE.replace("/*__I18N__*/null", blob, 1).replace("__MKT__", mkt, 1)
