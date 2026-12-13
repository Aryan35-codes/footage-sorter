"""Catalogue.html: one self-contained page to browse the event by time, person, scene, camera."""
from __future__ import annotations

import html
import json
from datetime import datetime

from .events import Event
from .exports import person_name, scene_name, sorted_items, visible_people

def _days(items):
    """Day 1/2/3 = shoot days (5 am to 5 am, so a party past midnight stays on its day)."""
    from .timeresolve import shoot_day
    order = []
    out = {}
    for fid, it in items:
        if it.get("confidence") == "low":
            out[fid] = 0  # no reliable date: shown in its own "needs review" section
            continue
        d = shoot_day(datetime.fromisoformat(it["shoot_time"]))
        if d not in order:
            order.append(d)
        out[fid] = order.index(d) + 1
    return out


def write(ev: Event) -> None:
    items = sorted_items(ev)
    days = _days(items)
    vis = visible_people(ev)
    data = {
        "title": ev.title,
        "name": ev.name,
        "people": [{"id": p, "name": person_name(ev, p), "face": f"Catalogue_files/faces/{p}.jpg"} for p in vis],
        "scenes": [{"id": s, "name": scene_name(ev, s), "start": v.get("start"), "end": v.get("end")}
                   for s, v in sorted(ev.data["scenes"].items())],
        "cameras": sorted({it["camera"] for _, it in items}),
        "items": [{
            "id": fid, "file": it["file"], "t": it["shoot_time"], "e": it.get("end_time") or it["shoot_time"],
            "dur": it.get("duration") or 0, "cam": it["camera"], "model": it.get("camera_model", ""),
            "scene": it["scene"], "people": [p for p in it.get("people", []) if p in vis], "kind": it["kind"],
            "review": it.get("review_reason", ""), "src": it.get("time_source", ""), "day": days[fid],
            "thumb": f"Catalogue_files/thumbs/{fid}.jpg" if it.get("has_thumb") else "",
            "orig": it.get("original_name", ""),
        } for fid, it in items],
        "unsupported": ev.data.get("unsupported", []),
        "generated": datetime.now().strftime("%d %b %Y %H:%M"),
    }
    page = TEMPLATE.replace("__TITLE__", html.escape(ev.title)).replace(
        "__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    (ev.folder / "Catalogue.html").write_text(page, encoding="utf-8")


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__ · Catalogue</title>
<style>
:root{--bg:#f6f5f2;--card:#fff;--ink:#1d1d1f;--mute:#6b6b70;--line:#e4e2dd;--acc:#2d5bd7;--warn:#b4541a;}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;background:var(--bg);color:var(--ink)}
header{padding:20px 28px 8px}h1{margin:0;font-size:22px}.sub{color:var(--mute)}
.bar{position:sticky;top:0;z-index:5;background:rgba(246,245,242,.95);backdrop-filter:blur(6px);border-bottom:1px solid var(--line);padding:10px 28px;display:flex;flex-wrap:wrap;gap:10px;align-items:center}
select,input[type=search]{font:inherit;padding:6px 8px;border:1px solid var(--line);border-radius:8px;background:#fff}
label.chk{display:flex;gap:6px;align-items:center;color:var(--mute)}
.count{margin-left:auto;color:var(--mute)}
main{padding:12px 28px 60px}
.people{display:flex;gap:12px;overflow-x:auto;padding:8px 0 14px}
.person{flex:0 0 auto;text-align:center;cursor:pointer;width:78px}
.person img,.person .ph{width:64px;height:64px;border-radius:50%;object-fit:cover;border:3px solid transparent;background:#ddd;display:block;margin:0 auto}
.person.on img{border-color:var(--acc)}.person span{font-size:12px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
h2{font-size:16px;margin:26px 0 8px}
.lanes{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 12px;margin-bottom:12px}
.lane{display:flex;align-items:center;height:22px;margin:3px 0}.lane b{width:64px;font-size:12px;color:var(--mute);font-weight:600}
.track{position:relative;flex:1;height:16px;background:#f1efea;border-radius:4px}
.seg{position:absolute;top:0;height:16px;border-radius:3px;background:var(--acc);opacity:.75;min-width:3px;cursor:pointer}
.seg.photo{background:#7a8899;height:16px;width:2px!important;min-width:2px}.seg:hover{opacity:1}
.axis{display:flex;justify-content:space-between;font-size:11px;color:var(--mute);margin-left:64px}
.scenes{position:relative;height:16px;margin-left:64px}.sband{position:absolute;top:2px;height:12px;border-radius:3px;font-size:10px;color:#fff;background:#999;padding:0 4px;overflow:hidden;white-space:nowrap;cursor:pointer}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;display:flex;flex-direction:column}
.card a.th{display:block;aspect-ratio:16/9;background:#2a2a2e center/cover no-repeat;position:relative}
.card .dur{position:absolute;right:6px;bottom:6px;background:rgba(0,0,0,.7);color:#fff;font-size:11px;padding:1px 5px;border-radius:4px}
.card .body{padding:8px 10px 10px;display:flex;flex-direction:column;gap:4px}
.time{font-weight:600}.tags{display:flex;flex-wrap:wrap;gap:4px}
.tag{font-size:11px;padding:1px 6px;border-radius:10px;background:#eef1fb;color:#2d4aa0;cursor:pointer}
.tag.cam{background:#efefef;color:#333}.tag.sc{color:#fff}.tag.rv{background:#fbeee6;color:var(--warn)}
.fn{font-size:11px;color:var(--mute);word-break:break-all}
.notice{background:#fff7ed;border:1px solid #f3d3b3;color:#7a3b0c;border-radius:12px;padding:12px 16px;margin:12px 0}
.empty{color:var(--mute);padding:40px 0;text-align:center}
</style></head><body>
<header><h1 id="h"></h1><div class="sub" id="sub"></div></header>
<div class="bar">
 <select id="fPerson"><option value="">All people</option></select>
 <select id="fScene"><option value="">All scenes</option></select>
 <select id="fDay"><option value="">All days</option></select>
 <select id="fCam"><option value="">All cameras</option></select>
 <select id="fKind"><option value="">Videos &amp; photos</option><option value="video">Videos</option><option value="photo">Photos</option><option value="audio">Audio</option></select>
 <label class="chk"><input type="checkbox" id="fReview"> Needs review only</label>
 <input type="search" id="fText" placeholder="Search file name">
 <span class="count" id="count"></span>
</div>
<main>
 <div id="notice"></div>
 <div class="people" id="people"></div>
 <div id="out"></div>
</main>
<script>
const D = __DATA__;
const $ = id => document.getElementById(id);
const pname = Object.fromEntries(D.people.map(p => [p.id, p.name]));
const sname = Object.fromEntries(D.scenes.map(s => [s.id, s.name]));
const hue = s => { let h = 0; for (const c of s) h = (h * 31 + c.charCodeAt(0)) % 360; return h; };
const scol = s => `hsl(${(parseInt(s.slice(1)) * 47) % 360} 55% 45%)`;
const fmtT = t => t.slice(11, 19);
const fmtD = t => new Date(t.slice(0, 19)).toLocaleDateString(undefined, {weekday:'short', day:'numeric', month:'short', year:'numeric'});
const fmtDur = s => s >= 3600 ? `${Math.floor(s/3600)}:${String(Math.floor(s%3600/60)).padStart(2,'0')}:${String(Math.floor(s%60)).padStart(2,'0')}` : `${Math.floor(s/60)}:${String(Math.floor(s%60)).padStart(2,'0')}`;
const href = f => f.split('/').map(encodeURIComponent).join('/');
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

$('h').textContent = D.name;
const days = [...new Set(D.items.map(i => i.day))].filter(d => d > 0);
const dated = D.items.filter(i => i.day > 0);
const first = dated[0] || D.items[0], last = dated[dated.length - 1] || D.items[D.items.length - 1];
$('sub').textContent = D.items.length ? `${fmtD(first.t)} – ${fmtD(last.t)} · ${D.items.length} files · ${D.cameras.length} camera(s) · ${D.scenes.length} scenes · ${D.people.length} people · updated ${D.generated}` : 'No files yet';
for (const p of D.people) $('fPerson').add(new Option(p.name, p.id));
for (const s of D.scenes) $('fScene').add(new Option(s.id + (s.name ? ' · ' + s.name : '') + ' (' + fmtT(s.start||'') + ')', s.id));
for (const d of days) $('fDay').add(new Option('Day ' + d + ' · ' + fmtD(D.items.find(i => i.day === d).t), d));
for (const c of D.cameras) $('fCam').add(new Option(c, c));
if (D.unsupported.length) $('notice').innerHTML = `<div class="notice"><b>⚠️ ${D.unsupported.length} file(s) could not be analysed.</b> These formats are not supported. Please convert them to <b>MP4 or MOV</b> and run the sort again. <i>(Original files have not been changed.)</i><br><small>${D.unsupported.map(esc).join(' · ')}</small></div>`;

function renderPeople(sel) {
  $('people').innerHTML = D.people.map(p => `<div class="person ${sel===p.id?'on':''}" data-p="${p.id}"><img src="${href(p.face)}" onerror="this.outerHTML='<div class=ph></div>'"><span title="${esc(p.name)}">${esc(p.name)}</span></div>`).join('');
  document.querySelectorAll('.person').forEach(el => el.onclick = () => { $('fPerson').value = $('fPerson').value === el.dataset.p ? '' : el.dataset.p; render(); });
}

function lanes(list, day) {
  const its = list.filter(i => i.day === day); if (!its.length) return '';
  const t0 = Math.min(...its.map(i => Date.parse(i.t.slice(0,19)))), t1 = Math.max(...its.map(i => Date.parse(i.e.slice(0,19))));
  const span = Math.max(t1 - t0, 60000), x = t => ((Date.parse(t.slice(0,19)) - t0) / span * 100);
  const cams = [...new Set(its.map(i => i.cam))].sort();
  const sc = [...new Set(its.map(i => i.scene))];
  let h = '<div class="lanes"><div class="scenes">' + sc.map(s => { const m = its.filter(i => i.scene === s); const a = Math.min(...m.map(i => x(i.t))), b = Math.max(...m.map(i => x(i.e))); return `<div class="sband" data-s="${s}" style="left:${a}%;width:${Math.max(b-a,1.5)}%;background:${scol(s)}" title="${s} ${esc(sname[s]||'')}">${s} ${esc(sname[s]||'')}</div>`; }).join('') + '</div>';
  for (const c of cams) {
    h += `<div class="lane"><b>${esc(c)}</b><div class="track">` + its.filter(i => i.cam === c).map(i => `<a class="seg ${i.kind!=='video'?'photo':''}" href="${href(i.file)}" style="left:${x(i.t)}%;width:${Math.max(x(i.e)-x(i.t),0.3)}%" title="${fmtT(i.t)} ${esc(i.file.split('/')[1])}"></a>`).join('') + '</div></div>';
  }
  const hms = ms => new Date(ms).toTimeString().slice(0, 8);
  h += `<div class="axis"><span>${hms(t0)}</span><span>${hms(t0 + span / 2)}</span><span>${hms(t1)}</span></div></div>`;
  return h;
}

function card(i) {
  const name = i.file.split('/')[1];
  return `<div class="card"><a class="th" href="${href(i.file)}" style="${i.thumb ? `background-image:url('${href(i.thumb)}')` : ''}">${i.kind === 'video' ? `<span class="dur">${fmtDur(i.dur)}</span>` : ''}</a>
  <div class="body"><div class="time">${fmtT(i.t)} <span class="sub">· ${i.day ? 'Day ' + i.day : fmtD(i.t) + ' (file date)'}</span></div>
  <div class="tags"><span class="tag cam">${esc(i.cam)}</span><span class="tag sc" style="background:${scol(i.scene)}" data-s="${i.scene}">${i.scene}${sname[i.scene] ? ' ' + esc(sname[i.scene]) : ''}</span>${i.people.map(p => `<span class="tag" data-p="${p}">${esc(pname[p]||p)}</span>`).join('')}${i.review ? `<span class="tag rv" title="${esc(i.review)}">needs review</span>` : ''}</div>
  <div class="fn" title="Original: ${esc(i.orig)} · time from ${esc(i.src)}">${esc(name)}</div></div></div>`;
}

function render() {
  const f = {p: $('fPerson').value, s: $('fScene').value, d: $('fDay').value, c: $('fCam').value, k: $('fKind').value, r: $('fReview').checked, q: $('fText').value.toLowerCase()};
  const list = D.items.filter(i => (!f.p || i.people.includes(f.p)) && (!f.s || i.scene === f.s) && (!f.d || i.day == f.d) && (!f.c || i.cam === f.c)
    && (!f.k || (f.k === 'photo' ? (i.kind === 'photo' || i.kind === 'raw') : i.kind === f.k)) && (!f.r || i.review) && (!f.q || (i.file + ' ' + i.orig).toLowerCase().includes(f.q)));
  $('count').textContent = `${list.length} of ${D.items.length} files`;
  renderPeople(f.p);
  let h = '';
  for (const d of days) {
    const its = list.filter(i => i.day === d); if (!its.length) continue;
    h += `<h2>Day ${d} · ${fmtD(its[0].t)}</h2>` + lanes(list, d) + '<div class="grid">' + its.map(card).join('') + '</div>';
  }
  const und = list.filter(i => i.day === 0);
  if (und.length && !f.d) h += `<h2>⚠️ No reliable shoot date · ${und.length} file(s) in _Needs_Review</h2><p class="sub">The camera did not store a shoot date, so the file date was used (often the copy date). Please check these and move them by hand if needed.</p><div class="grid">` + und.map(card).join('') + '</div>';
  $('out').innerHTML = h || '<div class="empty">No files match these filters.</div>';
  document.querySelectorAll('[data-p].tag').forEach(el => el.onclick = () => { $('fPerson').value = el.dataset.p; render(); });
  document.querySelectorAll('[data-s]').forEach(el => el.onclick = e => { if (el.tagName === 'A') return; $('fScene').value = el.dataset.s; render(); });
}
['fPerson','fScene','fDay','fCam','fKind','fReview'].forEach(id => $(id).onchange = render);
$('fText').oninput = render;
render();
</script></body></html>
"""
