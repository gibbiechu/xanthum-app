#!/usr/bin/env python3
"""
XANTHUM — AI investment terminal dashboard.

Renders a morning scan as a single self-contained HTML file (dashboard.html)
and opens it in your browser. Nothing is uploaded anywhere.

Design notes:
  * Animations are for the *rendering* — charts draw in, counters count up,
    debate text streams. Price data plotted is real (from atlas_bridge's
    `series`, i.e. actual daily closes). Nothing simulates fake live ticks;
    the "LIVE" indicator reflects your genuine connection status, and the
    data-age note stays visible.
  * The trade feed is a SIGNAL LOG — recommendations this system generated,
    not orders it placed. XANTHUM never executes trades; you place them
    manually in MooMoo. That's by design, see CLAUDE.md.
"""
from __future__ import annotations

import html
import json
import webbrowser
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
DASHBOARD_FILE = ROOT / "dashboard.html"


def _esc(s) -> str:
    return html.escape(str(s)) if s is not None else ""


def rating_badge(signal: str, conviction: float | None) -> tuple[str, str]:
    """Signal + conviction → punchy label. Presentation only; the underlying
    recommendation is computed in run.py/signal_engine.py."""
    conviction = conviction or 0
    if signal == "LONG":
        return ("STRONG BUY", "sbuy") if conviction >= 8 else ("BUY", "buy")
    if signal == "SHORT":
        return ("STRONG SELL", "ssell") if conviction >= 8 else ("SELL", "sell")
    return ("HOLD", "hold")


CSS = """
@import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;700;800&family=Orbitron:wght@700;900&display=swap');
:root{
  --bg:#04050a; --panel:#0a0c16; --panel2:#0e1120; --line:#1a1f33;
  --txt:#e9edfb; --mut:#6f78a0;
  --grn:#2fe6a8; --red:#ff3d67; --amb:#ffc247; --cyn:#39e5ff; --mag:#ff2fd0; --vio:#9b6bff;
}
*{box-sizing:border-box}
::-webkit-scrollbar{width:7px;height:7px}
::-webkit-scrollbar-track{background:#0a0c16}
::-webkit-scrollbar-thumb{background:#232a45;border-radius:4px}
body{
  margin:0;padding:0;background:var(--bg);color:var(--txt);
  font-family:'JetBrains Mono',ui-monospace,Menlo,monospace;font-size:12.5px;
  background-image:
    radial-gradient(ellipse 80% 50% at 12% -5%,rgba(255,47,208,.10),transparent),
    radial-gradient(ellipse 70% 50% at 88% 0%,rgba(57,229,255,.09),transparent),
    linear-gradient(rgba(255,255,255,.014) 1px,transparent 1px),
    linear-gradient(90deg,rgba(255,255,255,.014) 1px,transparent 1px);
  background-size:auto,auto,44px 44px,44px 44px;
}
.wrap{padding:0 22px 70px;max-width:1680px;margin:0 auto}

/* ---------- ticker tape ---------- */
.tape{position:sticky;top:0;z-index:50;background:#05060d;border-bottom:1px solid var(--line);
  overflow:hidden;white-space:nowrap;height:34px;display:flex;align-items:center}
.tape-track{display:inline-flex;gap:30px;padding-left:100%;animation:slide 42s linear infinite}
@keyframes slide{to{transform:translateX(-100%)}}
.tape-item{font-size:11px;letter-spacing:.04em;display:inline-flex;gap:7px;align-items:center}
.tape-item b{font-weight:800}
.up{color:var(--grn)} .dn{color:var(--red)} .fl{color:var(--mut)}

/* ---------- header ---------- */
header{display:flex;align-items:flex-end;justify-content:space-between;padding:20px 0 14px;flex-wrap:wrap;gap:14px}
.brand{font-family:'Orbitron',sans-serif;font-size:30px;font-weight:900;letter-spacing:.13em;line-height:1;
  background:linear-gradient(92deg,var(--cyn),var(--mag) 55%,var(--vio));-webkit-background-clip:text;
  background-clip:text;color:transparent;filter:drop-shadow(0 0 16px rgba(255,47,208,.35))}
.tagline{font-size:10px;color:var(--mut);letter-spacing:.22em;margin-top:6px;text-transform:uppercase}
.hdr-right{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.clock{font-family:'Orbitron',sans-serif;font-size:21px;font-weight:700;color:var(--cyn);
  text-shadow:0 0 14px rgba(57,229,255,.5);letter-spacing:.06em}
.pill{border:1px solid var(--line);background:var(--panel);border-radius:999px;padding:5px 12px;font-size:10px;
  color:var(--mut);letter-spacing:.05em;text-transform:uppercase;display:inline-flex;align-items:center;gap:6px}
.pill.ok{color:var(--grn);border-color:rgba(47,230,168,.45);box-shadow:0 0 12px rgba(47,230,168,.16)}
.pill.warn{color:var(--amb);border-color:rgba(255,194,71,.4)}
.pill.hot{color:var(--mag);border-color:rgba(255,47,208,.45);box-shadow:0 0 12px rgba(255,47,208,.2)}
.led{width:6px;height:6px;border-radius:50%;background:currentColor;animation:pulse 1.5s ease-in-out infinite}
@keyframes pulse{0%,100%{opacity:1;box-shadow:0 0 0 0 currentColor}50%{opacity:.45;box-shadow:0 0 0 4px transparent}}

/* ---------- panels ---------- */
.panel{background:linear-gradient(180deg,var(--panel),#070912);border:1px solid var(--line);
  border-radius:13px;padding:16px 18px;position:relative;overflow:hidden}
.panel::after{content:'';position:absolute;inset:0;border-radius:13px;pointer-events:none;
  background:linear-gradient(160deg,rgba(255,255,255,.045),transparent 42%)}
.panel>*{position:relative;z-index:1}
.edge::before{content:'';position:absolute;top:0;left:0;right:0;height:2px;z-index:2}
.edge.cyn::before{background:linear-gradient(90deg,transparent,var(--cyn),transparent);box-shadow:0 0 14px var(--cyn)}
.edge.mag::before{background:linear-gradient(90deg,transparent,var(--mag),transparent);box-shadow:0 0 14px var(--mag)}
.edge.grn::before{background:linear-gradient(90deg,transparent,var(--grn),transparent);box-shadow:0 0 14px var(--grn)}
.lbl{font-size:9.5px;color:var(--mut);letter-spacing:.17em;text-transform:uppercase;margin-bottom:9px}
h2{font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:var(--cyn);margin:30px 0 12px;
  display:flex;align-items:center;gap:10px}
h2::after{content:'';flex:1;height:1px;background:linear-gradient(90deg,var(--line),transparent)}
h2 .sub{color:var(--mut);letter-spacing:.05em;text-transform:none;font-size:10px}

/* ---------- hero ---------- */
.hero{display:grid;grid-template-columns:1fr 1.45fr 1fr;gap:14px}
.big{font-family:'Orbitron',sans-serif;font-size:33px;font-weight:900;line-height:1.05;letter-spacing:.01em}
.big.g{color:var(--grn);text-shadow:0 0 20px rgba(47,230,168,.45)}
.big.r{color:var(--red);text-shadow:0 0 20px rgba(255,61,103,.45)}
.sub{font-size:10.5px;color:var(--mut);margin-top:7px;line-height:1.6}
.kv{display:flex;gap:18px;margin-top:11px;font-size:10.5px;color:var(--mut);flex-wrap:wrap}
.kv b{color:var(--txt);font-weight:700}
.badge{display:inline-block;font-size:10px;font-weight:800;padding:4px 10px;border-radius:5px;letter-spacing:.06em}
.badge.sbuy{background:rgba(47,230,168,.16);color:var(--grn);box-shadow:0 0 14px rgba(47,230,168,.3)}
.badge.buy{background:rgba(47,230,168,.09);color:var(--grn)}
.badge.hold{background:rgba(111,120,160,.14);color:var(--mut)}
.badge.sell{background:rgba(255,61,103,.09);color:var(--red)}
.badge.ssell{background:rgba(255,61,103,.16);color:var(--red);box-shadow:0 0 14px rgba(255,61,103,.3)}

/* ---------- main grid ---------- */
.grid2{display:grid;grid-template-columns:1.35fr 1fr;gap:14px}
.chart-head{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:6px;flex-wrap:wrap;gap:8px}
.chart-tk{font-family:'Orbitron',sans-serif;font-size:19px;font-weight:900;letter-spacing:.05em}
.chart-px{font-size:19px;font-weight:800}
.tabs{display:flex;gap:5px;margin:9px 0 4px;flex-wrap:wrap}
.tab{font-size:9.5px;padding:4px 10px;border:1px solid var(--line);border-radius:5px;color:var(--mut);
  cursor:pointer;background:var(--panel2);letter-spacing:.06em;transition:.15s;user-select:none}
.tab:hover{border-color:var(--cyn);color:var(--cyn)}
.tab.on{background:rgba(57,229,255,.13);border-color:var(--cyn);color:var(--cyn);box-shadow:0 0 12px rgba(57,229,255,.2)}
.levels{display:flex;gap:14px;margin-top:10px;font-size:10px;color:var(--mut);flex-wrap:wrap}
.levels span b{font-weight:700}

/* rsi gauges */
.gauges{display:grid;grid-template-columns:repeat(4,1fr);gap:9px;margin-top:12px}
.gauge{background:var(--panel2);border:1px solid var(--line);border-radius:8px;padding:9px 6px;text-align:center}
.gauge .gv{font-family:'Orbitron',sans-serif;font-size:16px;font-weight:700}
.gauge .gl{font-size:8.5px;color:var(--mut);letter-spacing:.1em;margin-top:2px}
.gbar{height:3px;border-radius:2px;background:#161c30;margin-top:6px;overflow:hidden}
.gbar i{display:block;height:100%;width:0;transition:width 1.2s cubic-bezier(.2,.8,.2,1)}

/* ---------- agent debate ---------- */
.agents{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:11px}
.agent{font-size:9px;padding:4px 9px;border-radius:5px;border:1px solid var(--line);color:var(--mut);
  background:var(--panel2);display:inline-flex;align-items:center;gap:5px;letter-spacing:.05em}
.agent.done{color:var(--cyn);border-color:rgba(57,229,255,.4)}
.agent .led{width:5px;height:5px}
.vs{display:flex;align-items:center;gap:9px;margin:12px 0 9px}
.vsbar{flex:1;height:7px;border-radius:4px;background:linear-gradient(90deg,var(--grn),#1a1f33 48%,#1a1f33 52%,var(--red));
  position:relative;overflow:hidden}
.vsknob{position:absolute;top:-4px;width:3px;height:15px;background:var(--txt);border-radius:2px;
  box-shadow:0 0 10px var(--txt);left:50%;transition:left 1.6s cubic-bezier(.2,.8,.2,1)}
.vslab{font-size:9px;letter-spacing:.1em;font-weight:800}
.debate{background:#05070f;border:1px solid var(--line);border-radius:9px;padding:11px 13px;
  font-size:11px;line-height:1.65;height:186px;overflow-y:auto}
.dline{margin-bottom:9px;padding-left:11px;border-left:2px solid var(--line)}
.dline.bull{border-color:var(--grn)} .dline.bear{border-color:var(--red)} .dline.judge{border-color:var(--vio)}
.dwho{font-size:9px;letter-spacing:.11em;font-weight:800;margin-bottom:3px}
.dline.bull .dwho{color:var(--grn)} .dline.bear .dwho{color:var(--red)} .dline.judge .dwho{color:var(--vio)}
.dtxt{color:#b9c2dd}
.cursor{display:inline-block;width:7px;height:12px;background:var(--cyn);animation:blink .8s steps(1) infinite;
  vertical-align:middle;margin-left:2px}
@keyframes blink{50%{opacity:0}}

/* ---------- cards ---------- */
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(345px,1fr));gap:13px}
.card{background:linear-gradient(180deg,var(--panel),#070912);border:1px solid var(--line);border-radius:11px;
  padding:15px 17px;position:relative;transition:.2s;opacity:0;transform:translateY(9px);animation:rise .5s forwards}
@keyframes rise{to{opacity:1;transform:none}}
.card:hover{border-color:rgba(57,229,255,.4);box-shadow:0 0 26px rgba(57,229,255,.09);transform:translateY(-2px)}
.card.no1{border-color:rgba(255,47,208,.4);box-shadow:0 0 26px rgba(255,47,208,.11)}
.card.no1::before{content:'#1 PICK';position:absolute;top:-8px;left:14px;background:var(--mag);color:#000;
  font-size:8.5px;font-weight:800;padding:2px 8px;border-radius:4px;letter-spacing:.09em}
.chead{display:flex;justify-content:space-between;align-items:center;margin-bottom:9px}
.ctk{font-family:'Orbitron',sans-serif;font-size:17px;font-weight:900;letter-spacing:.04em}
.conv{font-size:10px;color:var(--mut);margin-bottom:9px}
.conv b{color:var(--txt)}
.cbar{height:3px;background:#161c30;border-radius:2px;margin:7px 0 11px;overflow:hidden}
.cbar i{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--cyn),var(--mag));
  transition:width 1.3s cubic-bezier(.2,.8,.2,1)}
.rows{font-size:11px;line-height:1.85}
.rows .k{color:var(--mut);display:inline-block;width:70px}
.why{margin:10px 0 0;padding-left:15px;font-size:11px;line-height:1.6;color:#c3cbe4}
.why li{margin-bottom:3px}
.tab-ta{margin-top:11px;padding-top:10px;border-top:1px dashed var(--line);font-size:11px}
.agree{color:var(--grn);font-weight:700} .disagree{color:var(--amb);font-weight:700}
details{margin-top:7px}
summary{cursor:pointer;color:var(--cyn);font-size:10px;letter-spacing:.05em}
.dtext{font-size:10.5px;color:var(--mut);margin-top:6px;white-space:pre-wrap;line-height:1.55;
  max-height:150px;overflow-y:auto}
.news{margin-top:10px;padding-top:10px;border-top:1px dashed var(--line);font-size:10.5px;color:var(--mut)}
.news ul{margin:4px 0;padding-left:15px} .news li{margin-bottom:2px}
.flag{color:var(--amb);font-weight:700;margin-top:4px}

/* ---------- tables / feed ---------- */
table{width:100%;border-collapse:collapse;font-size:11.5px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line)}
th{color:var(--mut);font-size:9.5px;letter-spacing:.1em;text-transform:uppercase;font-weight:700}
tbody tr{transition:.15s} tbody tr:hover{background:rgba(57,229,255,.04)}
.g{color:var(--grn)} .r{color:var(--red)}
.tag{display:inline-block;font-size:9px;padding:2px 6px;border-radius:4px;margin-right:4px;
  background:rgba(255,194,71,.13);color:var(--amb)}
.feed{max-height:250px;overflow-y:auto}
.frow{display:flex;gap:11px;align-items:center;padding:8px 2px;border-bottom:1px solid var(--line);
  font-size:11px;opacity:0;animation:rise .4s forwards}
.frow:last-child{border-bottom:none}
.ftime{color:var(--mut);font-size:9.5px;width:44px;flex-shrink:0}
.ftk{font-weight:800;width:52px;flex-shrink:0}
.fbadge{width:88px;flex-shrink:0}
.fwhy{color:var(--mut);font-size:10.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.empty{color:var(--mut);font-size:11px;padding:16px 2px}
.note{margin-top:26px;padding:12px 15px;border:1px solid var(--line);border-radius:9px;color:var(--mut);
  font-size:10.5px;line-height:1.7;background:var(--panel)}
.note b{color:var(--amb)}
@media(max-width:1150px){.hero,.grid2{grid-template-columns:1fr}.gauges{grid-template-columns:repeat(2,1fr)}}
"""

JS = r"""
// ---------- clock ----------
function tick(){
  const d=new Date();
  document.getElementById('clock').textContent=
    String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0')+':'+String(d.getSeconds()).padStart(2,'0');
}
tick(); setInterval(tick,1000);

// ---------- count-up ----------
function countUp(el,to,pre,dec){
  const dur=1100, t0=performance.now();
  function f(t){
    const p=Math.min(1,(t-t0)/dur), e=1-Math.pow(1-p,3), v=to*e;
    el.textContent=(pre||'')+v.toLocaleString('en-US',{minimumFractionDigits:dec,maximumFractionDigits:dec});
    if(p<1)requestAnimationFrame(f);
  }
  requestAnimationFrame(f);
}
document.querySelectorAll('[data-count]').forEach(el=>{
  countUp(el,parseFloat(el.dataset.count),el.dataset.pre||'',parseInt(el.dataset.dec||'2'));
});

// ---------- bars ----------
setTimeout(()=>document.querySelectorAll('[data-w]').forEach(b=>b.style.width=b.dataset.w+'%'),180);

// ---------- price chart ----------
const CH=document.getElementById('chart');
let curTk=null;
function drawChart(tk){
  const d=DATA.charts[tk]; if(!d||!CH)return;
  curTk=tk;
  document.querySelectorAll('.tab').forEach(t=>t.classList.toggle('on',t.dataset.tk===tk));
  document.getElementById('ch-tk').textContent=tk;
  const pxEl=document.getElementById('ch-px');
  const s=d.series||[];
  const chg=s.length>1?((s[s.length-1]-s[0])/s[0]*100):0;
  pxEl.textContent='$'+(d.price!=null?d.price.toFixed(2):'—');
  pxEl.className='chart-px '+(chg>=0?'g':'r');
  document.getElementById('ch-chg').innerHTML=
    s.length>1?`<span class="${chg>=0?'g':'r'}">${chg>=0?'+':''}${chg.toFixed(2)}% <span style="color:var(--mut)">/ ${s.length}d</span></span>`:'';

  // levels
  const L=document.getElementById('ch-lv');
  L.innerHTML = d.stop!=null
    ? `<span>ENTRY <b class="g">$${d.price}</b></span><span>STOP <b class="r">$${d.stop}</b></span>
       <span>T1 <b class="g">$${d.t1}</b></span><span>T2 <b class="g">$${d.t2}</b></span><span>R:R <b>${d.rr}</b></span>`
    : `<span style="color:var(--mut)">No active setup on this ticker — no stop/target levels.</span>`;

  // gauges
  const G=document.getElementById('ch-g');
  const tf=['15m','1H','4H','Daily'];
  G.innerHTML=tf.map(k=>{
    const v=(d.rsi||{})[k];
    const col=v==null?'var(--mut)':v>=70?'var(--red)':v<=30?'var(--grn)':'var(--cyn)';
    return `<div class="gauge"><div class="gv" style="color:${col}">${v==null?'—':v.toFixed(0)}</div>
      <div class="gl">RSI ${k}</div><div class="gbar"><i data-w="${v==null?0:Math.min(100,v)}"
      style="background:${col}"></i></div></div>`;
  }).join('');
  setTimeout(()=>G.querySelectorAll('[data-w]').forEach(b=>b.style.width=b.dataset.w+'%'),60);

  if(!s.length){CH.innerHTML='<div class="empty">No price history available for this ticker.</div>';return;}

  // svg line + area, animated draw
  const w=760,h=210,pad=26;
  const lo=Math.min(...s),hi=Math.max(...s),sp=(hi-lo)||1;
  const X=i=>pad+i*(w-2*pad)/Math.max(1,s.length-1);
  const Y=v=>h-pad-(v-lo)/sp*(h-2*pad);
  const up=s[s.length-1]>=s[0], col=up?'var(--grn)':'var(--red)';
  const path=s.map((v,i)=>(i?'L':'M')+X(i).toFixed(1)+','+Y(v).toFixed(1)).join(' ');
  const area=path+` L${X(s.length-1).toFixed(1)},${h-pad} L${pad},${h-pad} Z`;
  const lvl=(v,c,lab)=>v==null?'':`<line x1="${pad}" y1="${Y(v).toFixed(1)}" x2="${w-pad}" y2="${Y(v).toFixed(1)}"
     stroke="${c}" stroke-width="1" stroke-dasharray="4,4" opacity=".65"/>
     <text x="${w-pad+2}" y="${Y(v)+3}" font-size="8" fill="${c}">${lab}</text>`;
  CH.innerHTML=`<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" style="overflow:visible">
    <defs><linearGradient id="ag" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="${up?'#2fe6a8':'#ff3d67'}" stop-opacity=".28"/>
      <stop offset="100%" stop-color="${up?'#2fe6a8':'#ff3d67'}" stop-opacity="0"/></linearGradient></defs>
    ${[0,.25,.5,.75,1].map(f=>`<line x1="${pad}" y1="${(pad+f*(h-2*pad)).toFixed(1)}" x2="${w-pad}"
       y2="${(pad+f*(h-2*pad)).toFixed(1)}" stroke="#141a2c"/>`).join('')}
    ${(d.stop!=null)?lvl(d.stop,'#ff3d67','STOP')+lvl(d.t1,'#2fe6a8','T1')+lvl(d.t2,'#2fe6a8','T2'):''}
    <path d="${area}" fill="url(#ag)"/>
    <path id="pl" d="${path}" fill="none" stroke="${col}" stroke-width="2" stroke-linejoin="round"/>
    <circle cx="${X(s.length-1).toFixed(1)}" cy="${Y(s[s.length-1]).toFixed(1)}" r="4" fill="${col}">
      <animate attributeName="r" values="4;7;4" dur="1.8s" repeatCount="indefinite"/>
      <animate attributeName="opacity" values="1;.45;1" dur="1.8s" repeatCount="indefinite"/></circle>
    <text x="${pad}" y="${h-6}" font-size="8.5" fill="#6f78a0">${s.length} sessions</text>
    <text x="${w-pad}" y="${h-6}" font-size="8.5" fill="#6f78a0" text-anchor="end">latest close</text>
  </svg>`;
  const p=document.getElementById('pl'), len=p.getTotalLength();
  p.style.strokeDasharray=len; p.style.strokeDashoffset=len;
  p.animate([{strokeDashoffset:len},{strokeDashoffset:0}],{duration:1400,easing:'ease-out',fill:'forwards'});
  renderDebate(tk);
}
document.querySelectorAll('.tab').forEach(t=>t.onclick=()=>drawChart(t.dataset.tk));

// ---------- agent debate stream ----------
let dtimer=null;
function renderDebate(tk){
  const box=document.getElementById('debate'); if(!box)return;
  clearInterval(dtimer);
  const d=DATA.debates[tk];
  const meter=document.getElementById('vsknob'), verdict=document.getElementById('verdict');
  if(!d){
    box.innerHTML='<div class="empty">No TradingAgents debate ran for this ticker. Only the top '
      +DATA.taTopN+' scored tickers get the full bull-vs-bear debate each morning.</div>';
    if(meter)meter.style.left='50%';
    if(verdict){verdict.textContent='NO DEBATE';verdict.style.color='var(--mut)';}
    return;
  }
  document.querySelectorAll('.agent').forEach((a,i)=>setTimeout(()=>a.classList.add('done'),i*260));
  if(meter)setTimeout(()=>meter.style.left=d.tilt+'%',400);
  if(verdict){verdict.textContent=d.rating||'—';
    verdict.style.color=d.tilt<45?'var(--grn)':d.tilt>55?'var(--red)':'var(--mut)';}

  const parts=[];
  if(d.bull)parts.push(['bull','🐂 BULL RESEARCHER',d.bull]);
  if(d.bear)parts.push(['bear','🐻 BEAR RESEARCHER',d.bear]);
  if(d.judge)parts.push(['judge','⚖️ RISK MANAGER — VERDICT',d.judge]);
  if(!parts.length){box.innerHTML='<div class="empty">Debate ran but returned no transcript text.</div>';return;}

  box.innerHTML='';
  let pi=0;
  function nextPart(){
    if(pi>=parts.length)return;
    const [cls,who,txt]=parts[pi++];
    const el=document.createElement('div');
    el.className='dline '+cls;
    el.innerHTML=`<div class="dwho">${who}</div><div class="dtxt"></div>`;
    box.appendChild(el);
    const t=el.querySelector('.dtxt'); let i=0;
    const full=txt.length>460?txt.slice(0,460)+'…':txt;
    dtimer=setInterval(()=>{
      i+=3; t.textContent=full.slice(0,i);
      box.scrollTop=box.scrollHeight;
      if(i>=full.length){clearInterval(dtimer);setTimeout(nextPart,240);}
    },12);
  }
  nextPart();
}

// ---------- boot ----------
if(DATA.tickers.length)drawChart(DATA.tickers[0]);
document.querySelectorAll('.card,.frow').forEach((el,i)=>el.style.animationDelay=(i*55)+'ms');
"""


def _chart_payload(cards: list[dict]) -> tuple[dict, dict, list[str]]:
    """Extracts per-ticker chart + debate data for the JS layer."""
    charts, debates, tickers = {}, {}, []
    for c in cards:
        tk = c["ticker"]
        tickers.append(tk)
        ch = c.get("chart") or {}
        charts[tk] = {
            "price": ch.get("price") if ch.get("price") is not None else c.get("price"),
            "series": ch.get("series") or [],
            "rsi": ch.get("rsi") or {},
            "sma": ch.get("sma") or {},
            "stop": c.get("stop"),
            "t1": c.get("target_1"),
            "t2": c.get("target_2"),
            "rr": c.get("rr_t1"),
            "source": ch.get("source", "unknown"),
        }
        ta = c.get("ta")
        if ta and not ta.get("error"):
            rating = ta.get("rating") or ""
            tilt = {"Buy": 18, "Overweight": 32, "Hold": 50,
                    "Underweight": 68, "Sell": 82}.get(rating, 50)
            debates[tk] = {
                "rating": rating,
                "tilt": tilt,
                "bull": (ta.get("bull_case") or "").strip(),
                "bear": (ta.get("bear_case") or "").strip(),
                "judge": (ta.get("judge_decision") or ta.get("final_trade_decision") or "").strip(),
            }
    return charts, debates, tickers


def _render_card(card: dict, is_top: bool) -> str:
    tk = _esc(card["ticker"])
    sig = card["signal"]
    label, bcls = rating_badge(sig, card.get("conviction"))
    conv = card.get("conviction") or 0
    ta = card.get("ta")

    if sig in ("LONG", "SHORT"):
        rows = f"""<div class="rows">
          <div><span class="k">ENTRY</span><b>~${_esc(card.get('price'))}</b></div>
          <div><span class="k">STOP</span><span class="r">${_esc(card.get('stop'))}</span></div>
          <div><span class="k">T1 / T2</span><span class="g">${_esc(card.get('target_1'))} / ${_esc(card.get('target_2'))}</span>
            <span style="color:var(--mut)"> · R:R {_esc(card.get('rr_t1'))}</span></div>
        </div>"""
    else:
        rows = '<div class="rows" style="color:var(--mut)">No clean setup — sitting this one out.</div>'

    ta_block = ""
    if ta and not ta.get("error"):
        agree = ta.get("agree")
        cls = "agree" if agree else "disagree"
        counter = (ta.get("bear_case") if sig == "LONG"
                   else ta.get("bull_case") if sig == "SHORT"
                   else ta.get("judge_decision")) or "No debate text captured."
        summary_lbl = ("Bear case — why NOT to buy" if sig == "LONG"
                       else "Bull case — why NOT to sell" if sig == "SHORT"
                       else "Debate summary")
        warn = ('<div style="color:var(--amb);font-size:10px;margin-top:4px">⚠ Chart read and AI debate '
                'disagree — conviction capped at 5.</div>') if agree is False and sig in ("LONG", "SHORT") else ""
        ta_block = f"""<div class="tab-ta">
          <div>AI debate verdict: <span class="{cls}">{_esc(ta.get('rating'))}</span></div>{warn}
          <details><summary>{summary_lbl} ▾</summary><div class="dtext">{_esc(counter)}</div></details>
        </div>"""
    elif ta and ta.get("error"):
        ta_block = f'<div class="tab-ta" style="color:var(--amb)">Debate failed: {_esc(ta["error"])}</div>'

    intel = card.get("intel")
    news = ""
    if intel:
        posts = "".join(f"<li>{_esc(p)}</li>" for p in intel.get("reddit_top_posts", []))
        heads = "".join(f"<li>{_esc(h)}</li>" for h in intel.get("news_headlines", []))
        flags = "".join(f'<div class="flag">{_esc(f)}</div>' for f in intel.get("flags", []))
        news = f"""<div class="news">
          <div>REDDIT: <b style="color:var(--txt)">{_esc(intel.get('reddit_sentiment'))}</b></div>
          <ul>{posts or '<li>No mentions in last 24h</li>'}</ul>
          {('<div>NEWS:</div><ul>' + heads + '</ul>') if heads else ''}{flags}
        </div>"""

    return f"""<div class="card {'no1' if is_top else ''}">
      <div class="chead"><span class="ctk">{tk}</span><span class="badge {bcls}">{label}</span></div>
      <div class="conv">CONVICTION <b>{_esc(conv)}/10</b> · score {_esc(round(card.get('score', 0), 1))}</div>
      <div class="cbar"><i data-w="{conv * 10}"></i></div>
      {rows}
      <ol class="why"><li>{_esc(card.get('reason'))}</li>
        <li style="color:var(--mut)">Source: {_esc((card.get('chart') or {}).get('source', 'unknown'))}</li></ol>
      {ta_block}{news}
    </div>"""


def _render_positions(summaries: list[dict]) -> str:
    if not summaries:
        return '<div class="empty">No open positions in your XANTHUM journal.</div>'
    rows = ""
    for s in summaries:
        t = s["trade"]
        pnl, pct = s.get("pnl_dollar"), s.get("pnl_pct")
        cls = "g" if (pnl or 0) >= 0 else "r"
        txt = (f"{'+' if (pnl or 0) >= 0 else ''}${pnl:,.2f} "
               f"({'+' if (pct or 0) >= 0 else ''}{pct}%)") if pnl is not None else "N/A"
        tags = "".join(f'<span class="tag">{_esc(a)}</span>' for a in s.get("alerts", []))
        now_px = f"${s['price']:,.2f}" if s.get("price") is not None else "N/A"
        rows += (f"<tr><td><b>{_esc(t['ticker'])}</b></td><td>{_esc(t['direction'])}</td>"
                 f"<td>${_esc(t['entry_price'])}</td><td>{now_px}</td>"
                 f"<td class='{cls}'>{txt}</td><td>{tags}</td></tr>")
    return (f"<table><thead><tr><th>Ticker</th><th>Dir</th><th>Entry</th><th>Now</th><th>P&amp;L</th>"
            f"<th>Alerts</th></tr></thead><tbody>{rows}</tbody></table>")


def _render_moomoo(positions: list[dict] | None) -> str:
    if not positions:
        return '<div class="empty">No open positions in this MooMoo account.</div>'
    rows = ""
    for p in positions:
        cls = "g" if p.get("pnl_dollar", 0) >= 0 else "r"
        sg = "+" if p.get("pnl_dollar", 0) >= 0 else ""
        rows += (f"<tr><td><b>{_esc(p['ticker'])}</b></td><td>{_esc(p['direction'])}</td>"
                 f"<td>{_esc(p['qty'])}</td><td>${_esc(p['cost_price'])}</td>"
                 f"<td>${_esc(p['current_price'])}</td>"
                 f"<td class='{cls}'>{sg}${p['pnl_dollar']:,.2f} ({sg}{p['pnl_pct']:.1f}%)</td></tr>")
    return (f"<table><thead><tr><th>Ticker</th><th>Dir</th><th>Qty</th><th>Cost</th><th>Now</th>"
            f"<th>P&amp;L</th></tr></thead><tbody>{rows}</tbody></table>")


def _render_perf(perf: dict) -> str:
    if not perf or not perf.get("total_closed"):
        return '<div class="empty">No closed trades yet — this fills in as you log results in the journal.</div>'
    rows = "".join(
        f"<tr><td>{_esc(m)}</td><td class='{'g' if v['return_pct'] >= 0 else 'r'}'>"
        f"{'+' if v['return_pct'] >= 0 else ''}{v['return_pct']}%</td>"
        f"<td>{v['trades']}</td><td>{v['win_rate']}%</td></tr>"
        for m, v in perf.get("by_month", {}).items()
    )
    return (f"<table><thead><tr><th>Month</th><th>Return</th><th>Trades</th><th>Win rate</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>")


def _render_equity(perf: dict) -> str:
    by_month = (perf or {}).get("by_month", {})
    if not by_month:
        return '<div class="empty">No closed trades yet — the equity curve draws itself as you log results.</div>'
    months = sorted(by_month)
    cum, pts = 0.0, []
    for m in months:
        cum += by_month[m]["return_pct"]
        pts.append(cum)
    w, h, pad = 900, 165, 26
    lo, hi = min(pts + [0]), max(pts + [0])
    sp = (hi - lo) or 1
    xs = [pad + i * (w - 2 * pad) / max(1, len(pts) - 1) for i in range(len(pts))]
    ys = [h - pad - (v - lo) / sp * (h - 2 * pad) for v in pts]
    path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(zip(xs, ys)))
    area = path + f" L{xs[-1]:.1f},{h-pad} L{xs[0]:.1f},{h-pad} Z"
    zy = h - pad - (0 - lo) / sp * (h - 2 * pad)
    pos = pts[-1] >= 0
    col = "#2fe6a8" if pos else "#ff3d67"
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{col}"/>' for x, y in zip(xs, ys))
    labs = "".join(f'<text x="{x:.1f}" y="{h-6}" font-size="8.5" fill="#6f78a0" text-anchor="middle">{m[2:]}</text>'
                   for x, m in zip(xs, months))
    return f"""<svg viewBox="0 0 {w} {h}" width="100%" height="{h}">
      <defs><linearGradient id="eg" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="{col}" stop-opacity=".26"/>
        <stop offset="100%" stop-color="{col}" stop-opacity="0"/></linearGradient></defs>
      <line x1="{pad}" y1="{zy:.1f}" x2="{w-pad}" y2="{zy:.1f}" stroke="#1a1f33" stroke-dasharray="3,3"/>
      <path d="{area}" fill="url(#eg)"/><path d="{path}" fill="none" stroke="{col}" stroke-width="2.2"/>
      {dots}{labs}</svg>
    <div class="sub">Cumulative return from closed journal trades · now
      <b style="color:{col}">{'+' if pos else ''}{pts[-1]:.1f}%</b></div>"""


def _render_radar(cards: list[dict]) -> str:
    if not cards:
        return '<div class="empty">Run a scan to populate the radar.</div>'
    w, h, pad = 900, 215, 32
    scores = [c.get("score", 0) for c in cards]
    lo, hi = min(scores), max(scores or [1])
    sp = (hi - lo) or 1
    dots = []
    for i, c in enumerate(cards):
        x = pad + (c.get("score", 0) - lo) / sp * (w - 2 * pad)
        y = h - pad - (c.get("conviction", 0) / 10) * (h - 2 * pad)
        col = {"LONG": "#2fe6a8", "SHORT": "#ff3d67"}.get(c["signal"], "#6f78a0")
        r = 5 + min(7, (c.get("rr_t1", 0) or 0) * 2.2)
        dots.append(
            f'<g><circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{col}" fill-opacity=".22" stroke="{col}" stroke-width="1.4">'
            f'<animate attributeName="r" values="{r:.1f};{r+2.2:.1f};{r:.1f}" dur="{2.4 + (i % 5) * 0.35:.1f}s" repeatCount="indefinite"/>'
            f'</circle><circle cx="{x:.1f}" cy="{y:.1f}" r="2.4" fill="{col}"/>'
            f'<text x="{x:.1f}" y="{y - r - 5:.1f}" font-size="9" fill="{col}" text-anchor="middle" font-weight="700">'
            f'{_esc(c["ticker"])}</text></g>')
    return f"""<svg viewBox="0 0 {w} {h}" width="100%" height="{h}">
      {''.join(f'<line x1="{pad}" y1="{pad + f*(h-2*pad):.1f}" x2="{w-pad}" y2="{pad + f*(h-2*pad):.1f}" stroke="#141a2c"/>' for f in (0, .25, .5, .75, 1))}
      <line x1="{pad}" y1="{pad}" x2="{pad}" y2="{h-pad}" stroke="#1a1f33"/>
      <text x="{pad+4}" y="{pad-8}" font-size="8.5" fill="#6f78a0">▲ HIGH CONVICTION</text>
      <text x="{w-pad}" y="{h-8}" font-size="8.5" fill="#6f78a0" text-anchor="end">HIGHER COMPOSITE SCORE ▶</text>
      {''.join(dots)}</svg>
    <div class="kv" style="margin-top:6px">
      <span><span style="color:var(--grn)">●</span> LONG/BUY</span>
      <span><span style="color:var(--red)">●</span> SHORT/SELL</span>
      <span><span style="color:var(--mut)">●</span> NO TRADE</span>
      <span style="margin-left:auto">bubble size = R:R at T1</span></div>"""


def _render_feed(top: list[dict]) -> str:
    if not top:
        return '<div class="empty">No signals generated today.</div>'
    now = datetime.now().strftime("%H:%M")
    out = ""
    for c in top:
        label, bcls = rating_badge(c["signal"], c.get("conviction"))
        out += (f'<div class="frow"><span class="ftime">{now}</span>'
                f'<span class="ftk">{_esc(c["ticker"])}</span>'
                f'<span class="fbadge"><span class="badge {bcls}">{label}</span></span>'
                f'<span class="fwhy">{_esc((c.get("reason") or "")[:110])}</span></div>')
    return out


def _render_tape(cards: list[dict]) -> str:
    if not cards:
        return '<span class="tape-item fl">XANTHUM · awaiting first scan</span>'
    items = []
    for c in cards:
        cls = {"LONG": "up", "SHORT": "dn"}.get(c["signal"], "fl")
        arrow = {"LONG": "▲", "SHORT": "▼"}.get(c["signal"], "■")
        px = f"${c['price']}" if c.get("price") else "—"
        items.append(f'<span class="tape-item {cls}"><b>{_esc(c["ticker"])}</b> {px} '
                     f'{arrow} <span style="opacity:.7">C{_esc(c.get("conviction"))}</span></span>')
    return "".join(items * 2)


def build_html(top5, rest, atlas_connected, positions=None, performance=None,
               moomoo_summary=None, moomoo_positions=None, ta_top_n: int = 5) -> str:
    ts = datetime.now().strftime("%A %d %B %Y")
    all_cards = list(top5) + list(rest)
    charts, debates, tickers = _chart_payload(all_cards)
    perf = performance or {}

    data_js = json.dumps({"charts": charts, "debates": debates,
                          "tickers": tickers, "taTopN": ta_top_n})

    mm_on = bool(moomoo_summary or moomoo_positions)
    atlas_pill = ('<div class="pill ok"><span class="led"></span>ATLAS LIVE</div>' if atlas_connected
                  else '<div class="pill warn">ATLAS OFF · yfinance</div>')
    mm_pill = ('<div class="pill ok"><span class="led"></span>MOOMOO SYNCED</div>' if mm_on
               else '<div class="pill warn">MOOMOO OFF</div>')

    # hero: portfolio
    if moomoo_summary:
        ta_ = moomoo_summary.get("total_assets", 0)
        cash = moomoo_summary.get("cash", 0)
        env = moomoo_summary.get("trd_env", "")
        ccy = moomoo_summary.get("currency", "USD")
        port = f"""<div class="lbl">Portfolio · MooMoo {_esc(env)} · {_esc(ccy)}</div>
          <div class="big" data-count="{ta_}" data-dec="2">0.00</div>
          <div class="sub">Cash {cash:,.2f} {_esc(ccy)} · {len(moomoo_positions or [])} open position(s)</div>
          <div class="kv"><span>Buying power <b>{moomoo_summary.get('power', 0):,.0f}</b></span>
            <span>Mkt value <b>{moomoo_summary.get('market_val', 0):,.0f}</b></span>
            <span style="color:var(--mut)">all figures in {_esc(ccy)}</span></div>"""
    else:
        port = """<div class="lbl">Portfolio</div>
          <div class="big" style="font-size:19px;color:var(--mut)">NOT CONNECTED</div>
          <div class="sub">Start MooMoo OpenD and set MOOMOO_* in .env to stream your real
            balance and positions here (read-only).</div>"""

    # hero: top pick
    if top5:
        t = top5[0]
        lab, bc = rating_badge(t["signal"], t.get("conviction"))
        pick = f"""<div class="lbl">Today's #1 Conviction Play</div>
          <div class="big">{_esc(t['ticker'])} <span class="badge {bc}" style="font-size:12px;vertical-align:middle">{lab}</span></div>
          <div class="sub">{_esc((t.get('reason') or '')[:118])}</div>
          <div class="kv"><span>Conviction <b>{_esc(t.get('conviction'))}/10</b></span>
            <span>R:R <b>{_esc(t.get('rr_t1'))}</b></span>
            <span>Entry <b>${_esc(t.get('price'))}</b></span>
            <span>Stop <b style="color:var(--red)">${_esc(t.get('stop'))}</b></span></div>"""
    else:
        pick = '<div class="lbl">Today\'s #1 Play</div><div class="sub">No candidates cleared the filters today.</div>'

    # hero: track record
    if perf.get("total_closed"):
        wr = perf.get("win_rate") or 0
        track = f"""<div class="lbl">Track Record</div>
          <div class="big {'g' if wr >= 50 else 'r'}" data-count="{wr}" data-dec="0">0</div>
          <div class="sub">win rate · {perf['wins']}W / {perf['losses']}L across {perf['total_closed']} closed</div>
          <div class="kv"><span>Avg R:R <b>{_esc(perf.get('avg_rr'))}</b></span>
            <span>Avg hold <b>{_esc(perf.get('avg_hold_days'))}d</b></span></div>"""
    else:
        track = """<div class="lbl">Track Record</div>
          <div class="big" style="font-size:19px;color:var(--mut)">NO DATA YET</div>
          <div class="sub">Log trades in the journal and your real win rate builds here.</div>"""

    tabs = "".join(f'<div class="tab" data-tk="{_esc(t)}">{_esc(t)}</div>' for t in tickers[:14])
    cards_html = "".join(_render_card(c, i == 0) for i, c in enumerate(top5)) or \
        '<div class="empty">No candidates today.</div>'

    agents = "".join(
        f'<span class="agent"><span class="led"></span>{n}</span>'
        for n in ("MARKET", "SOCIAL", "NEWS", "FUNDAMENTALS", "BULL", "BEAR", "TRADER", "RISK MGR"))

    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8">
<title>XANTHUM — AI Investment Terminal</title><style>{CSS}</style></head><body>

<div class="tape"><div class="tape-track">{_render_tape(all_cards)}</div></div>

<div class="wrap">
<header>
  <div>
    <div class="brand">XANTHUM</div>
    <div class="tagline">AI Investment Terminal · {_esc(ts)}</div>
  </div>
  <div class="hdr-right">
    <div class="clock" id="clock">--:--:--</div>
    {atlas_pill}{mm_pill}
    <div class="pill hot">{len(all_cards)} SCANNED</div>
    <div class="pill">{len(top5)} DEBATED</div>
  </div>
</header>

<div class="hero">
  <div class="panel edge cyn">{port}</div>
  <div class="panel edge mag">{pick}</div>
  <div class="panel edge grn">{track}</div>
</div>

<h2>Live Chart <span class="sub">· real closes, delayed ~10–15 min on free data plans</span></h2>
<div class="grid2">
  <div class="panel edge cyn">
    <div class="chart-head">
      <div><span class="chart-tk" id="ch-tk">—</span> <span id="ch-chg" style="font-size:11px"></span></div>
      <div class="chart-px" id="ch-px">—</div>
    </div>
    <div class="tabs">{tabs}</div>
    <div id="chart"></div>
    <div class="levels" id="ch-lv"></div>
    <div class="gauges" id="ch-g"></div>
  </div>

  <div class="panel edge mag">
    <div class="lbl">AI Agent Debate · Bull vs Bear</div>
    <div class="agents">{agents}</div>
    <div class="vs">
      <span class="vslab" style="color:var(--grn)">BULL</span>
      <div class="vsbar"><div class="vsknob" id="vsknob"></div></div>
      <span class="vslab" style="color:var(--red)">BEAR</span>
      <span class="vslab" id="verdict" style="min-width:78px;text-align:right">—</span>
    </div>
    <div class="debate" id="debate"></div>
  </div>
</div>

<h2>Signal Radar <span class="sub">· conviction vs composite score, whole universe</span></h2>
<div class="panel">{_render_radar(all_cards)}</div>

<h2>Top Signals <span class="sub">· after 4-analyst debate + bull/bear round</span></h2>
<div class="cards">{cards_html}</div>

<h2>Signal Log <span class="sub">· recommendations generated — you place these yourself in MooMoo</span></h2>
<div class="panel feed">{_render_feed(top5)}</div>

<h2>Equity Curve <span class="sub">· from your closed journal trades</span></h2>
<div class="panel">{_render_equity(perf)}</div>

<h2>Your Positions</h2>
<div class="grid2">
  <div class="panel"><div class="lbl">MooMoo Account · read-only</div>
    {_render_moomoo(moomoo_positions) if mm_on else '<div class="empty">Not connected — start OpenD and set MOOMOO_* in .env. Read-only: XANTHUM never places orders.</div>'}</div>
  <div class="panel"><div class="lbl">XANTHUM Journal</div>{_render_positions(positions or [])}</div>
</div>

<h2>Performance</h2>
<div class="panel">{_render_perf(perf)}</div>

<div class="note">
  <b>⚠ Analysis only — not financial advice.</b> Equities, options and crypto carry substantial risk of loss.
  XANTHUM never executes trades: the MooMoo connection is strictly read-only, and every signal above is a
  recommendation for you to act on manually. Prices may be delayed ~10–15 minutes on free data plans.
</div>
</div>

<script>const DATA={data_js};</script>
<script>{JS}</script>
</body></html>"""


def write_and_open(top5, rest, atlas_connected, positions=None, performance=None,
                   auto_open: bool = True, moomoo_summary=None, moomoo_positions=None) -> Path:
    if moomoo_summary is None and moomoo_positions is None:
        try:
            import moomoo_bridge
            if moomoo_bridge.moomoo_available():
                moomoo_summary = moomoo_bridge.get_account_summary()
                moomoo_positions = moomoo_bridge.get_positions()
        except Exception:
            pass

    import os
    ta_top_n = int(os.environ.get("TA_TOP_N", "5"))
    DASHBOARD_FILE.write_text(build_html(
        top5, rest, atlas_connected, positions, performance,
        moomoo_summary=moomoo_summary, moomoo_positions=moomoo_positions, ta_top_n=ta_top_n))
    if auto_open:
        webbrowser.open(f"file://{DASHBOARD_FILE.resolve()}")
    return DASHBOARD_FILE


if __name__ == "__main__":
    import math
    import random
    random.seed(7)

    def series(start, n=90, drift=0.0015, vol=0.014):
        out, v = [], start
        for i in range(n):
            v *= (1 + drift + random.gauss(0, vol))
            out.append(round(v, 2))
        return out

    demo = [
        {"ticker": "NVDA", "signal": "LONG", "conviction": 9, "price": 184.22, "stop": 176.85,
         "target_1": 193.43, "target_2": 202.64, "rr_t1": 1.25, "score": 22.4,
         "reason": "Reclaimed SMA10 with SMA10>SMA50>SMA200 stack; Daily RSI 61 with rising volume.",
         "chart": {"source": "yfinance", "price": 184.22, "series": series(150),
                   "rsi": {"15m": 58, "1H": 62, "4H": 60, "Daily": 61},
                   "sma": {"SMA10": 181.2, "SMA50": 173.4, "SMA200": 158.9}},
         "ta": {"rating": "Buy", "agree": True,
                "bull_case": "Data-center revenue continues to compound well above consensus, and the "
                             "Blackwell ramp is supply-constrained rather than demand-constrained — "
                             "backlog visibility extends multiple quarters. Gross margins holding above "
                             "70% while competitors struggle to ship at volume.",
                "bear_case": "Valuation leaves no room for a single miss. Hyperscaler capex is "
                             "concentrated in four customers; any digestion phase hits revenue hard. "
                             "Insider selling has accelerated into strength.",
                "judge_decision": "Trend, momentum and fundamentals align. Position sized normally with "
                                  "a stop under the SMA10 reclaim. Risk is concentration, not direction."},
         "intel": {"reddit_sentiment": "bullish",
                   "reddit_top_posts": ["NVDA breaking out of the range again", "Blackwell orders sold out"],
                   "news_headlines": ["Nvidia expands data-center partnership", "Analysts raise targets"],
                   "flags": []}},
        {"ticker": "TSLA", "signal": "SHORT", "conviction": 7, "price": 238.10, "stop": 247.62,
         "target_1": 226.20, "target_2": 214.29, "rr_t1": 1.25, "score": 14.9,
         "reason": "Lost SMA50 on volume; lower-high structure intact on 4H and Daily.",
         "chart": {"source": "yfinance", "price": 238.10, "series": series(295, drift=-0.0022),
                   "rsi": {"15m": 41, "1H": 38, "4H": 36, "Daily": 39},
                   "sma": {"SMA10": 244.1, "SMA50": 251.8, "SMA200": 262.4}},
         "ta": {"rating": "Underweight", "agree": True,
                "bull_case": "Energy storage is quietly compounding and could re-rate the whole story. "
                             "Sentiment is washed out enough that any delivery beat squeezes hard.",
                "bear_case": "Margin compression from repeated price cuts is structural, not cyclical. "
                             "Competition in China is taking share at the exact price points Tesla needs. "
                             "Deliveries have missed three consecutive quarters.",
                "judge_decision": "Bear case carries more weight on the numbers. Short with a tight stop "
                                  "above the SMA50 — earnings in 5 days is the main risk to sizing."},
         "intel": {"reddit_sentiment": "bearish",
                   "reddit_top_posts": ["TSLA losing the 50DMA", "Delivery estimates cut again"],
                   "news_headlines": ["Tesla trims prices in China", "EV competition intensifies"],
                   "flags": ["⚠️ EARNINGS IN 5 DAYS"]}},
        {"ticker": "AAPL", "signal": "NO TRADE", "conviction": 4, "price": 226.40, "rr_t1": 0, "score": 7.2,
         "reason": "Daily up, 4H down — conflicting timeframes with no clean level nearby.",
         "chart": {"source": "yfinance", "price": 226.40, "series": series(220, drift=0.0004),
                   "rsi": {"15m": 51, "1H": 49, "4H": 47, "Daily": 54}, "sma": {}},
         "intel": {"reddit_sentiment": "mixed", "reddit_top_posts": ["AAPL chopping around"],
                   "news_headlines": ["Apple supply chain update"], "flags": []}},
        {"ticker": "AMD", "signal": "LONG", "conviction": 6, "price": 162.80, "stop": 156.29,
         "target_1": 170.94, "target_2": 179.08, "rr_t1": 1.25, "score": 11.6,
         "reason": "Higher-low structure holding above SMA50 with improving relative strength.",
         "chart": {"source": "yfinance", "price": 162.80, "series": series(140, drift=0.0011),
                   "rsi": {"15m": 55, "1H": 57, "4H": 54, "Daily": 56}, "sma": {}},
         "intel": {"reddit_sentiment": "mixed", "reddit_top_posts": ["AMD catching up to NVDA?"],
                   "news_headlines": ["AMD unveils new accelerator"], "flags": []}},
        {"ticker": "MSFT", "signal": "NO TRADE", "conviction": 3, "score": 5.4, "rr_t1": 0,
         "reason": "Range-bound, no momentum edge.", "price": 442.10,
         "chart": {"source": "yfinance", "price": 442.10, "series": series(430, drift=0.0002), "rsi": {"Daily": 52}}},
        {"ticker": "COIN", "signal": "SHORT", "conviction": 5, "price": 208.30, "stop": 216.63,
         "target_1": 197.89, "target_2": 187.47, "rr_t1": 1.25, "score": 9.1,
         "reason": "Rejected at prior swing high with bearish engulfing on the daily.",
         "chart": {"source": "yfinance", "price": 208.30, "series": series(240, drift=-0.001), "rsi": {"Daily": 44}}},
    ]
    demo_perf = {"total_closed": 9, "win_rate": 67, "wins": 6, "losses": 3, "avg_rr": 1.7,
                 "avg_hold_days": 4.8,
                 "by_month": {"2026-04": {"return_pct": 2.4, "trades": 2, "win_rate": 50},
                              "2026-05": {"return_pct": 5.1, "trades": 3, "win_rate": 67},
                              "2026-06": {"return_pct": -1.8, "trades": 2, "win_rate": 50},
                              "2026-07": {"return_pct": 6.7, "trades": 2, "win_rate": 100}}}
    demo_mm = {"cash": 12480.55, "market_val": 31920.10, "total_assets": 44400.65,
               "power": 24961.10, "trd_env": "REAL"}
    demo_pos = [
        {"ticker": "NVDA", "qty": 40, "cost_price": 171.20, "current_price": 184.22,
         "market_val": 7368.80, "pnl_dollar": 520.80, "pnl_pct": 7.6, "direction": "LONG"},
        {"ticker": "PLTR", "qty": 150, "cost_price": 62.40, "current_price": 59.85,
         "market_val": 8977.50, "pnl_dollar": -382.50, "pnl_pct": -4.1, "direction": "LONG"},
    ]
    write_and_open(demo[:4], demo[4:], atlas_connected=True, performance=demo_perf,
                   moomoo_summary=demo_mm, moomoo_positions=demo_pos, auto_open=False)
    print(f"Preview written to {DASHBOARD_FILE}")
