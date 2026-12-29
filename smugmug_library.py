"""My library + Compare with SmugMug. Used by smugmug_gui.py. Never writes to SmugMug, never deletes."""
import os, shutil
from pathlib import Path
import smugmug_sync_v3 as core

SKIP = ("_Removed from SmugMug", "_Duplicates")
PLAN = {}
CANCEL = [False]

def norm(p): return os.path.normcase(os.path.normpath(str(p)))
def rel(p): return Path(p).relative_to(core.DOWNLOAD_FOLDER).as_posix()

def inside(name):
    p = (core.DOWNLOAD_FOLDER / name).resolve()
    if not p.is_relative_to(core.DOWNLOAD_FOLDER.resolve()):
        raise RuntimeError("outside the download folder")
    return core.DOWNLOAD_FOLDER / name

def files():
    for root, dirs, names in os.walk(core.DOWNLOAD_FOLDER):
        dirs[:] = [d for d in dirs if d not in SKIP and not d.startswith(".")]
        for n in names:
            if Path(n).suffix.lower() in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".tif", ".tiff",
                                          ".mp4", ".mov", ".m4v", ".avi"):
                yield Path(root) / n

def library(db):
    known = {norm(p): p for p, in db.execute("SELECT local_path FROM items WHERE local_path IS NOT NULL")}
    out, seen = [], set()
    for f in files():
        st = f.stat(); seen.add(norm(f))
        out.append({"p": rel(f), "size": st.st_size, "date": st.st_mtime, "known": norm(f) in known})
    return {"files": out, "missing": [p for k, p in known.items() if k not in seen]}

def duplicates():
    """Identical files within the same folder. Copies in different galleries are left alone."""
    CANCEL[0] = False
    sizes, groups = {}, {}
    for f in files():
        sizes.setdefault((f.parent, f.stat().st_size), []).append(f)
    todo = [(f, k[1]) for k, v in sizes.items() if len(v) > 1 for f in v]
    core.PROGRESS.update(name="Comparing files", done=0, total=sum(s for _, s in todo))
    for f, size in todo:
        if CANCEL[0]:
            break
        groups.setdefault((f.parent, core.file_md5(f)), []).append(f)
        core.PROGRESS["done"] += size
    # Shortest name first, so "a.jpg" is kept rather than "a (2).jpg".
    return [[rel(f) for f in sorted(g, key=lambda f: (len(f.name), f.name))] for g in groups.values() if len(g) > 1]

def set_aside(path, folder):
    dest = core.DOWNLOAD_FOLDER / folder / Path(rel(path)).parent
    dest.mkdir(parents=True, exist_ok=True)
    target = core.unique_target(dest, path.name)
    shutil.move(path, target)
    return target

def dedupe(db, groups):
    moved = 0
    for keep, *extras in groups:
        keep = inside(keep)
        for name in extras:
            f = inside(name)
            if f.parent != keep.parent or f == keep or core.file_md5(f) != core.file_md5(keep):
                continue
            set_aside(f, "_Duplicates"); moved += 1
            with db:
                for rowid, p in db.execute("SELECT rowid, local_path FROM items").fetchall():
                    if p and norm(p) == norm(f):
                        db.execute("UPDATE items SET local_path=? WHERE rowid=?", (str(keep), rowid))
    return {"moved": moved}

def compare(session, db, root):
    """Plan only. Any gallery that cannot be read aborts, so nothing is wrongly called removed."""
    CANCEL[0] = False
    PLAN.clear()
    core.refresh_galleries(session, db, root)
    galleries = db.execute("SELECT album_uri, url_path FROM galleries WHERE gone=0").fetchall()
    here, by_key, by_md5 = set(), {}, {}
    for n, (album, url) in enumerate(galleries):
        if CANCEL[0]:
            raise RuntimeError("compare stopped; nothing changed")
        core.PROGRESS.update(name="Reading galleries", done=n, total=len(galleries), unit="galleries")
        for i in core.paged_items(session, album + "!images", "AlbumImage"):
            key = i.get("ImageKey") or core.image_key(i["Uris"]["Image"]["Uri"])
            here.add((album, key))
            by_key.setdefault(key, (album, key, url))
            if i.get("ArchivedMD5"):
                by_md5.setdefault(i["ArchivedMD5"], (album, key, url))
    rows = db.execute("SELECT album_uri, image_key, local_path FROM items WHERE local_path IS NOT NULL").fetchall()
    recorded = {(a, k) for a, k, _ in rows}
    for album, key, path in rows:
        f = Path(path)
        if (album, key) in here or not f.is_file():
            continue
        new = by_key.get(key) or by_md5.get(core.file_md5(f))
        if new and new[:2] not in recorded:
            recorded.add(new[:2])
            action, text = "move", f"Moved: {rel(f)}  →  {new[2]}"
        else:
            new, action, text = None, "remove", f"Removed or already copied elsewhere: {rel(f)}"
        PLAN[str(len(PLAN))] = (action, album, key, f, new, text)
    return [{"id": k, "text": v[5]} for k, v in PLAN.items()]

def apply(db, ids):
    for n in ids:
        action, album, key, f, new, _ = PLAN.pop(n)
        if action == "move":
            folder = core.local_dir(new[2]); folder.mkdir(parents=True, exist_ok=True)
            target = core.unique_target(folder, f.name)
            shutil.move(f, target)
        else:
            set_aside(f, "_Removed from SmugMug")
        with db:
            db.execute("DELETE FROM items WHERE album_uri=? AND image_key=?", (album, key))
            if action == "move":
                core.record(db, new[0], new[1], target)
    return {"done": len(ids)}

def copy(names, dest):
    dest = Path(dest).expanduser()
    if not dest.is_absolute():
        raise RuntimeError("enter a full folder path, such as D:\\Copies")
    dest.mkdir(parents=True, exist_ok=True)
    for n in names:
        shutil.copy2(inside(n), core.unique_target(dest, Path(n).name))
    return {"done": len(names)}

PAGE = """<!doctype html><meta charset="utf-8"><title>My library</title>
<style>:root{color-scheme:light dark}body{font:15px "Segoe UI",system-ui,sans-serif;margin:0 18px 40px}
nav{position:sticky;top:0;background:Canvas;padding:10px 0;display:flex;gap:8px;flex-wrap:wrap;align-items:center;border-bottom:1px solid #8886}
button,input,select{font:inherit;padding:5px 10px}details{margin:4px 0 4px 14px}summary{cursor:pointer;font-weight:600}
.grid{display:flex;flex-wrap:wrap;gap:8px}.card{width:160px;border:1px solid #8886;border-radius:8px;padding:6px;overflow-wrap:anywhere;font-size:13px}
.card img,.card video{width:100%;height:110px;object-fit:cover}</style>
<nav><a href="/">← Downloads</a><input id="q" type="search" placeholder="Search file name">
<select id="sort"><option value="p">Name</option><option value="date">Newest</option><option value="size">Largest</option></select>
<label><input type="checkbox" id="unknown">Only files not in history</label>
<button id="copy">Save copies of ticked…</button><button id="dup">Find duplicates</button><button id="cmp">Compare with SmugMug</button>
<button id="stop">Stop</button><span id="status"></span></nav><div id="panel"></div><div id="tree">Reading your folder…</div>
<script>
const $=id=>document.getElementById(id), T='__TOKEN__', picked=new Set(); let data={files:[],missing:[]};
function el(tag,props,parent){const e=Object.assign(document.createElement(tag),props);parent.append(e);return e}
async function api(path,body={}){const r=await fetch('/'+path,{method:'POST',headers:{'X-Token':T},body:JSON.stringify(body)});
  const d=await r.json();if(d.error)throw d;return d}
const say=t=>$('status').textContent=t; let busy=false;
async function job(fn){if(busy)return;busy=true;
  const timer=setInterval(async()=>{const p=await api('progress');if(busy&&p.total)say(p.name+' '+Math.round(100*p.done/p.total)+'%')},1000);
  try{await fn()}catch(e){say('Problem: '+(e.error||e.message))}clearInterval(timer);busy=false}
function card(f,parent){const c=el('div',{className:'card'},parent), url='/file?t='+T+'&p='+encodeURIComponent(f.p);
  if(/\\.(mp4|mov|m4v)$/i.test(f.p))el('video',{src:url,controls:true,preload:'none'},c);
  else el('img',{src:url,loading:'lazy'},el('a',{href:url,target:'_blank'},c));
  const l=el('label',{},c), b=el('input',{type:'checkbox',checked:picked.has(f.p)},l);
  b.onchange=()=>b.checked?picked.add(f.p):picked.delete(f.p);
  l.append(f.p.split('/').pop()+' ('+(f.size/1e6).toFixed(1)+' MB)'+(f.known?'':' • not in history'))}
function draw(){const q=$('q').value.toLowerCase(), s=$('sort').value, root={dirs:{},files:[]};
  for(const f of data.files){const parts=f.p.split('/'), name=parts.pop();
    if(!name.toLowerCase().includes(q)||($('unknown').checked&&f.known))continue;
    let n=root;for(const d of parts)n=n.dirs[d]??={dirs:{},files:[]};n.files.push(f)}
  $('tree').textContent='';
  (function walk(node,parent){for(const name of Object.keys(node.dirs).sort()){const d=el('details',{},parent), sub=node.dirs[name];
      el('summary',{textContent:name+(sub.files.length?' ('+sub.files.length+')':'')},d);
      let done=false;d.ontoggle=()=>{if(d.open&&!done){done=true;walk(sub,d)}};if(q)d.open=true}
    const g=el('div',{className:'grid'},parent);
    node.files.sort((a,b)=>s==='p'?a.p.localeCompare(b.p):b[s]-a[s]).forEach(f=>card(f,g))})(root,$('tree'))}
async function load(){data=await api('library');draw();
  say(data.files.length+' files; '+data.missing.length+' history record(s) with a missing file.');
  if(data.missing.length){$('panel').textContent='';const d=el('details',{},$('panel'));el('summary',{textContent:'Missing files'},d);
    data.missing.forEach(m=>el('div',{textContent:m},d))}}
function review(rows,label,go){$('panel').textContent='';
  if(!rows.length){say('Nothing to change.');return}
  const boxes=rows.map(r=>{const l=el('label',{},el('div',{},$('panel')));const b=el('input',{type:'checkbox',checked:true},l);l.append(r.text);return [b,r]});
  el('button',{textContent:label,onclick:()=>job(async()=>{const chosen=boxes.filter(x=>x[0].checked).map(x=>x[1]);
    if(!chosen.length||!confirm(label+': '+chosen.length+'?'))return;await go(chosen);$('panel').textContent='';await load()})},$('panel'));
  say(rows.length+' found. Review, then confirm.')}
$('q').oninput=$('sort').onchange=$('unknown').onchange=draw;
$('stop').onclick=()=>api('cancel');
$('copy').onclick=()=>job(async()=>{if(!picked.size){say('Tick some files first.');return}
  const dest=prompt('Copy '+picked.size+' file(s) to which folder?');
  if(dest){const r=await api('copy',{files:[...picked],dest});say(r.done+' copied.')}});
$('dup').onclick=()=>job(async()=>{const g=await api('dupes');
  review(g.map(x=>({text:'Keep '+x[0]+'; set aside '+x.slice(1).join(', '),group:x})),'Move extras to _Duplicates',c=>api('dedupe',{groups:c.map(r=>r.group)}))});
$('cmp').onclick=()=>job(async()=>review(await api('compare'),'Apply these local changes',c=>api('apply',{ids:c.map(r=>r.id)})));
job(load);
</script>"""
