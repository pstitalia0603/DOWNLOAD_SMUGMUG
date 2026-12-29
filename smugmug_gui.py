"""Point-and-click front end for smugmug_sync_v3.py (keep both files in the same folder).
Run:  python smugmug_gui.py      Stop: press Ctrl+C in the terminal."""
import json, mimetypes, re, secrets, sqlite3, threading, time, traceback, webbrowser
from urllib.parse import parse_qs, urlparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import smugmug_library as lib
import smugmug_sync_v3 as core

TOKEN = secrets.token_urlsafe(16)
LOCK = threading.Lock()   # one SmugMug/database job at a time
ITEMS = {}                # (album, key) -> item from the last search
STATE = {}

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SmugMug Backup</title>
<style>
:root{color-scheme:light dark;--bg:#f3f5f6;--panel:#fff;--ink:#182126;--muted:#5d6b73;--line:#d5dde1;--accent:#0b6e69;--on:#fff}
@media(prefers-color-scheme:dark){:root{--bg:#151a1d;--panel:#1e252a;--ink:#e8eef0;--muted:#9aa9b1;--line:#344047;--accent:#56c7bd;--on:#08201e}}
*{box-sizing:border-box}
body{margin:0;font:15px/1.4 "Segoe UI",system-ui,sans-serif;background:var(--bg);color:var(--ink);height:100vh;display:grid;grid-template:auto 1fr auto/minmax(260px,320px) 1fr}
header,footer{grid-column:1/-1;background:var(--panel);padding:10px 18px;display:flex;gap:12px;align-items:center;flex-wrap:wrap;border-bottom:1px solid var(--line)}
footer{border:0;border-top:1px solid var(--line)}
h1{font-size:20px;margin:0;margin-right:auto}h2{font-size:16px;margin:0}
aside,main{overflow:auto;padding:16px;min-height:0}
aside{background:var(--panel);border-right:1px solid var(--line)}
button,input[type=search]{font:inherit;color:inherit;background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:7px 12px}
button{cursor:pointer}button.primary{background:var(--accent);border-color:var(--accent);color:var(--on);font-weight:600}
button:disabled{opacity:.45;cursor:default}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
input{accent-color:var(--accent)}input[type=search],aside .primary{width:100%;margin:6px 0}
.row{display:flex;gap:8px;padding:4px 0;cursor:pointer}
.folder{font-weight:600}
.head{display:flex;gap:12px;align-items:center;margin:4px 0 10px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(var(--card,160px),1fr));gap:10px;margin-bottom:24px}
.card{position:relative;background:var(--panel);border:2px solid transparent;cursor:pointer;overflow-wrap:anywhere}
.card:has(:checked){border-color:var(--accent)}
.card input{position:absolute;top:8px;left:8px;width:20px;height:20px}
.pic{aspect-ratio:4/3;display:grid;place-items:center;background:var(--line);color:var(--muted)}
.pic img{width:100%;height:100%;object-fit:cover;grid-area:1/1}.pic span{grid-area:1/1}
.card div:last-child{padding:6px 8px;font-size:13px}
.empty{color:var(--muted);max-width:46ch}
progress{width:180px;accent-color:var(--accent)}#file{display:flex;gap:8px;align-items:center;font-size:13px;color:var(--muted);width:100%}#file[hidden]{display:none}#file progress{flex:1}#status{margin-right:auto}
summary{cursor:pointer;padding:5px 0;list-style-position:outside}
#galleries summary{margin-left:14px}#galleries summary label{display:inline-flex;gap:8px;font-weight:600}
#galleries details>:not(summary){margin-left:18px}
#galleries .row{margin-left:14px;border-radius:5px;padding:5px 6px}
#galleries .row:hover,#galleries summary:hover{background:var(--bg)}
small{color:var(--muted);font-weight:400}
.tools{display:flex;gap:6px;margin:6px 0}.tools button{padding:3px 10px;font-size:13px}
#results>details{margin-bottom:18px;border-bottom:1px solid var(--line)}
#results summary{font-size:16px;font-weight:600}#results summary button{font-size:13px;font-weight:400;padding:3px 10px;margin-left:10px}
#results .grid{margin:8px 0 18px}
.card{border-radius:8px;overflow:hidden}
footer .gap{width:1px;align-self:stretch;background:var(--line)}
button.quiet{border-color:transparent;color:var(--muted)}
button:not(:disabled):hover{border-color:var(--accent)}
@media(max-width:700px){body{display:block;height:auto}aside{max-height:45vh}}
</style>
<header><h1>SmugMug Backup</h1>
<a href="/library">My library</a><button id="refresh">Refresh gallery list</button><button id="export">Export counts (CSV)</button></header>
<aside><h2>Galleries to check</h2>
<input type="search" id="filter" placeholder="Filter by name" aria-label="Filter galleries">
<button class="primary" id="scan">Find new items</button>
<label class="row"><input type="checkbox" id="missing">Include downloaded files that are now gone</label>
<div class="tools"><button id="open">Expand all</button><button id="close">Collapse all</button></div>
<div id="galleries">Loading…</div></aside>
<main id="results"><p class="empty">Tick one or more galleries, then choose Find new items. Nothing downloads until you ask.</p></main>
<footer><div id="file" hidden><span id="fname"></span><progress id="fbar"></progress><span id="fsize"></span></div>
<span id="status" role="status"></span><label title="Saved with (unverified) in the name"><input type="checkbox" id="unverified"> <small>Keep files that fail the checksum</small></label><progress id="bar" hidden></progress><button id="stop" hidden>Stop after current</button>
<label><small>Thumbnail size</small> <input type="range" id="size" min="90" max="320" value="160"></label>
<button data-pick="all">Select all</button><button data-pick="0">Photos only</button><button data-pick="1">Videos only</button><button data-pick="none">Clear</button>
<span class="gap"></span><button class="quiet" id="ignore">Never show selected</button><button class="primary" id="download">Download selected</button></footer>
<script>
const $=id=>document.getElementById(id), all=s=>[...document.querySelectorAll(s)];
function el(tag,props,parent){const e=Object.assign(document.createElement(tag),props);parent.append(e);return e}
async function api(path,body={}){
  const r=await fetch('/'+path,{method:'POST',headers:{'X-Token':'__TOKEN__'},body:JSON.stringify(body)});
  const d=await r.json(); if(d.error) throw d; return d}
const say=t=>$('status').textContent=t;
let busy=false, stop=false;
$('stop').onclick=()=>{stop=true;$('stop').disabled=true;$('stop').textContent='Stopping…'};
$('size').oninput=()=>document.body.style.setProperty('--card',$('size').value+'px');
function stoppable(){stop=false;Object.assign($('stop'),{hidden:false,disabled:false,textContent:'Stop after current'})}
async function watch(){try{const p=await api('progress'); if(!busy||!p.name)return;
  $('file').hidden=false; $('fname').textContent=p.name; const mb=x=>(x/1e6).toFixed(1)+' MB';
  if(p.total){$('fbar').max=p.total;$('fbar').value=p.done}else $('fbar').removeAttribute('value');
  $('fsize').textContent=mb(p.done)+(p.total?' of '+mb(p.total):'')}catch(e){}}
function count(){const n=all('.item:checked').length;
  $('download').textContent=n?'Download '+n+' selected':'Download selected';
  $('download').disabled=$('ignore').disabled=busy||!n}
async function job(fn){if(busy)return; busy=true; all('button:not(#stop)').forEach(b=>b.disabled=true);
  try{await fn()}catch(e){say('Problem: '+(e.error||e.message))}
  busy=false; all('button').forEach(b=>b.disabled=false); $('bar').hidden=$('stop').hidden=$('file').hidden=true; count()}
function progress(n,total){Object.assign($('bar'),{hidden:false,value:n,max:total})}
function show(list){const root=$('galleries'); root.textContent=''; const folders={};
  for(const g of list){const parts=g.path.split('/').filter(Boolean); let parent=root, path='';
    for(const name of parts.slice(0,-1)){path+='/'+name;
      if(!folders[path]){const d=el('details',{},parent), l=el('label',{},el('summary',{},d));
        const box=el('input',{type:'checkbox',className:'fbox'},l); l.append(name); el('small',{},l);
        box.onchange=()=>{d.querySelectorAll('input').forEach(x=>x.checked=box.checked);marks()};
        folders[path]=d}
      parent=folders[path]}
    const l=el('label',{className:'row'},parent); l.dataset.path=g.path;
    const box=el('input',{type:'checkbox',className:'gallery',checked:g.selected,value:g.album},l);
    box.dataset.path=g.path; l.append(parts.at(-1))}
  all('#galleries details').forEach(d=>d.open=!!d.querySelector('.gallery:checked')); marks()}
function marks(){
  all('#galleries details').forEach(d=>{const g=[...d.querySelectorAll('.gallery')], n=g.filter(x=>x.checked).length;
    Object.assign(d.querySelector('.fbox'),{checked:n===g.length,indeterminate:n>0&&n<g.length});
    d.querySelector('small').textContent=n?n+' of '+g.length:g.length});
  const n=all('.gallery:checked').length;
  $('scan').textContent=n?'Find new items in '+n+(n===1?' gallery':' galleries'):'Find new items'}
$('galleries').addEventListener('change',marks);
$('open').onclick=()=>all('#galleries details').forEach(d=>d.open=true);
$('close').onclick=()=>all('#galleries details').forEach(d=>d.open=false);
$('filter').oninput=()=>{const q=$('filter').value.toLowerCase();
  all('#galleries .row').forEach(l=>l.hidden=!l.dataset.path.toLowerCase().includes(q));
  all('#galleries details').forEach(d=>{d.hidden=!d.querySelector('.row:not([hidden])');
    d.open=q?!d.hidden:!!d.querySelector('.gallery:checked')})};
$('refresh').onclick=()=>job(async()=>{say('Refreshing…');const r=await api('refresh');show(r.galleries);
  say('Gallery list updated. '+(r.renamed.length?'Renamed: '+r.renamed.join('; '):'No renamed URLs.'));
  if(r.moves.length&&confirm('Move '+r.moves.length+' file(s) to match SmugMug?\\n\\n'+r.moves.slice(0,15).join('\\n'))){await api('move');say('Files moved.')}});
$('scan').onclick=()=>job(async()=>{
  const chosen=all('.gallery:checked'); if(!chosen.length){say('Tick at least one gallery first.');return}
  await api('select',{albums:chosen.map(b=>b.value)});
  $('results').textContent=''; let total=0, failed=[];
  stoppable();
  for(const [n,b] of chosen.entries()){if(stop)break; const path=b.dataset.path; say('Checking '+path); progress(n,chosen.length);
    try{const items=await api('scan',{album:b.value,missing:$('missing').checked});
      if(!items.length)continue; total+=items.length;
      const section=el('details',{open:true},$('results')), head=el('summary',{},section);
      head.append(path+' '); el('small',{textContent:items.length+' new'},head);
      const toggle=el('button',{textContent:'Select gallery'},head);
      const grid=el('div',{className:'grid'},section);
      toggle.onclick=e=>{e.preventDefault();section.open=true;grid.querySelectorAll('.item').forEach(c=>c.checked=true);count()};
      for(const i of items){const c=el('label',{className:'card'},grid), pic=el('div',{className:'pic'},c);
        el('span',{textContent:i.video?'Video':'Photo'},pic);
        if(i.thumb){const img=el('img',{src:i.thumb,alt:'',loading:'lazy'},pic);img.onerror=()=>img.remove()}
        const box=el('input',{type:'checkbox',className:'item'},c);
        Object.assign(box.dataset,{album:b.value,key:i.key,v:i.video?'1':'0'});
        el('div',{textContent:i.name+(i.video?', video':'')+(i.size?', '+i.size+' MB':'')},c)}
    }catch(e){failed.push(path)}}
  if(!total)el('p',{className:'empty',textContent:'No new items found in the galleries checked.'},$('results'));
  say((stop?'Stopped early. ':'')+total+' new item(s).'+(failed.length?' Could not check: '+failed.join(', '):''))});
all('[data-pick]').forEach(b=>b.onclick=()=>{const p=b.dataset.pick;
  all('.item').forEach(c=>c.checked=p==='all'||c.dataset.v===p);count()});
$('results').onchange=count;
let last=null;
$('results').addEventListener('click',e=>{if(!e.target.classList.contains('item'))return;
  const boxes=all('.item'), now=boxes.indexOf(e.target), from=boxes.indexOf(last);
  if(e.shiftKey&&from>=0)boxes.slice(Math.min(from,now),Math.max(from,now)+1).forEach(c=>c.checked=e.target.checked);
  last=e.target; count()});
const run=(action,verb)=>job(async()=>{
  const list=all('.item:checked'); let ok=0, bad=[];
  stoppable(); const timer=action==='download'?setInterval(watch,700):0;
  for(const [n,c] of list.entries()){if(stop)break; say(verb+' '+(n+1)+' of '+list.length); progress(n,list.length);
    try{await api(action,{album:c.dataset.album,key:c.dataset.key,unverified:$('unverified').checked});const section=c.closest('details');c.closest('.card').remove();ok++;
      const left=section.querySelectorAll('.card').length; if(left)section.querySelector('small').textContent=left+' new';else section.remove()}
    catch(e){bad.push(e.error||e.message); if(e.fatal)break}}
  clearInterval(timer);
  say((stop?'Stopped. ':'')+ok+(action==='download'?' downloaded':' hidden')+(bad.length?', '+bad.length+' failed. Last error: '+bad.at(-1):'.'))});
$('download').onclick=()=>run('download','Downloading');
$('ignore').onclick=()=>run('ignore','Hiding');
$('export').onclick=()=>job(async()=>{say('Counting files…');
  const d=await api('export');
  const a=el('a',{href:URL.createObjectURL(new Blob(['\\ufeff'+d.csv],{type:'text/csv'})),download:'smugmug_inventory.csv'},document.body);
  a.click(); a.remove(); say('CSV saved to your browser downloads.')});
count(); job(async()=>show(await api('galleries')));
</script>"""


def gallery_list(db):
    rows = db.execute("SELECT album_uri, url_path, selected FROM galleries WHERE gone=0 "
                      "AND url_path IS NOT NULL ORDER BY url_path COLLATE NOCASE")
    return [{"album": a, "path": p, "selected": bool(s)} for a, p, s in rows]


def handle(db, action, data):
    session = STATE["session"]
    if action == "library":
        return lib.library(db)
    if action == "dupes":
        return lib.duplicates()
    if action == "dedupe":
        return lib.dedupe(db, data["groups"])
    if action == "compare":
        return lib.compare(session, db, STATE["root"])
    if action == "apply":
        return lib.apply(db, data["ids"])
    if action == "copy":
        return lib.copy(data["files"], data["dest"])
    if action == "move":
        core.do_moves(db, core.pending_moves(db))
        return {}
    if action == "refresh":
        before = {g["album"]: g["path"] for g in gallery_list(db)}
        core.refresh_galleries(session, db, STATE["root"])
        now = gallery_list(db)
        return {"galleries": now,
                "renamed": [f'{before[g["album"]]} -> {g["path"]}' for g in now
                            if before.get(g["album"], g["path"]) != g["path"]],
                "moves": [f"{source} -> {folder}" for _, _, source, folder in core.pending_moves(db)]}
    if action == "export":
        return {"csv": core.inventory_csv(session, db)}
    if action == "galleries":
        return gallery_list(db)
    if action == "select":
        with db:
            db.execute("UPDATE galleries SET selected=0")
            db.executemany("UPDATE galleries SET selected=1 WHERE album_uri=?",
                           [(a,) for a in data["albums"]])
        return {}
    album = data["album"]
    if action == "scan":
        found = core.new_items(session, db, album, data["missing"])
        for item in found:
            ITEMS[album, item["key"]] = item
        return [{"key": i["key"], "name": i.get("FileName", i["key"]), "video": bool(i.get("IsVideo")),
                 "size": round((i.get("ArchivedSize") or 0) / 1e6, 1),
                 "thumb": i.get("ThumbnailUrl")} for i in found]
    item = ITEMS[album, data["key"]]
    if action == "ignore":
        with db:
            db.execute("INSERT INTO items(album_uri, image_key, ignored) VALUES (?,?,1) "
                       "ON CONFLICT(album_uri, image_key) DO UPDATE SET ignored=1", (album, item["key"]))
    elif action == "download":
        path = db.execute("SELECT url_path FROM galleries WHERE album_uri=?", (album,)).fetchone()[0]
        for attempt in (1, 2, 3):
            try:
                core.download_item(session, db, album, path, item, data.get("unverified", False))
                break
            except (OSError, RuntimeError) as exc:
                print(f"  ! attempt {attempt} of 3 failed: {exc}", flush=True)
                if attempt == 3:
                    raise
                time.sleep(5 * attempt)
    return {}


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, kind="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        # Only answer requests addressed to this computer.
        if self.headers.get("Host", "").split(":")[0] != "127.0.0.1":
            return self.reply(403, "{}")
        url = urlparse(self.path)
        if url.path == "/file":
            return self.send_file(parse_qs(url.query))
        page = lib.PAGE if url.path == "/library" else PAGE
        self.reply(200, page.replace("__TOKEN__", TOKEN), "text/html")

    def send_file(self, query):
        try:
            if query["t"][0] != TOKEN:
                raise PermissionError
            path = lib.inside(query["p"][0])
            size = path.stat().st_size
            start, end = 0, size - 1
            wanted = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            if wanted:   # lets videos seek
                start, end = int(wanted[1]), min(int(wanted[2] or end), end)
            self.send_response(206 if wanted else 200)
            kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self.send_header("Content-Type", "video/mp4" if kind == "video/quicktime" else kind)
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            if wanted:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with open(path, "rb") as handle:
                handle.seek(start)
                left = end - start + 1
                while left > 0 and (chunk := handle.read(min(left, 1 << 20))):
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except ConnectionError:
            pass
        except (OSError, KeyError, RuntimeError):
            self.send_error(404)

    def do_POST(self):
        if self.headers.get("X-Token") != TOKEN:
            return self.reply(403, json.dumps({"error": "Reload the page."}))
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/progress":   # answered while a download holds the lock
            return self.reply(200, json.dumps(dict(core.PROGRESS)))
        if self.path == "/cancel":
            lib.CANCEL[0] = True
            return self.reply(200, "{}")
        with LOCK:
            core.PROGRESS.clear()
            db = None
            try:
                db = core.connect_db()
                self.reply(200, json.dumps(handle(db, self.path[1:], data)))
            except Exception as exc:
                print(f"! {self.path[1:]} failed for {data}", flush=True)
                traceback.print_exc()
                fatal = isinstance(exc, sqlite3.OperationalError) or getattr(exc, "errno", 0) in (5, 28, 30)
                self.reply(500, json.dumps({"error": str(exc), "fatal": fatal}))
            finally:
                if db:
                    db.close()

    def log_message(self, *args):
        pass


def main():
    core.start_log()
    STATE["session"] = core.oauth_login()
    STATE["root"] = core.find_root_node(STATE["session"])[1]
    db = core.connect_db()
    if not gallery_list(db):   # first run only; later, use the "Refresh gallery list" button
        print("Reading your folders from SmugMug. This can take several minutes; please wait.")
        core.refresh_galleries(STATE["session"], db, STATE["root"])
    db.close()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Open {url}  (Ctrl+C here to quit)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
