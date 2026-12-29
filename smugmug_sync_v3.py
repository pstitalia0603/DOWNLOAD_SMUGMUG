"""
SmugMug Incremental Sync v3

- You choose the galleries, then the individual new photos/videos. Nothing is automatic.
- SQLite remembers what was downloaded, so it is not offered again.
- Local folders mirror the SmugMug URL: /Travel/Italy/Rome-2024 -> DOWNLOAD_FOLDER/Travel/Italy/Rome-2024/
- One-way: never deletes anything, locally or on SmugMug.

Install:  pip install requests requests-oauthlib python-dotenv
.env:     SMUGMUG_API_KEY, SMUGMUG_API_SECRET, DOWNLOAD_FOLDER, SMUGMUG_TOKEN_FILE (optional)
Run:      python smugmug_sync_v3.py
"""

import json
import csv
import hashlib
import io
import os
import re
import shutil
import sys
import sqlite3
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

from dotenv import load_dotenv
from requests_oauthlib import OAuth1Session

load_dotenv()

API_KEY = os.getenv("SMUGMUG_API_KEY")
API_SECRET = os.getenv("SMUGMUG_API_SECRET")
DOWNLOAD_FOLDER = Path(os.getenv("DOWNLOAD_FOLDER", "smugmug_photos")).expanduser().resolve()
DB_PATH = DOWNLOAD_FOLDER / ".smugmug_sync.sqlite3"
TOKEN_FILE = Path(os.getenv("SMUGMUG_TOKEN_FILE", "smugmug_oauth.json")).expanduser()
API_ROOT = "https://api.smugmug.com"
REQUEST_TOKEN_URL = API_ROOT + "/services/oauth/1.0a/getRequestToken"
AUTHORIZE_URL = API_ROOT + "/services/oauth/1.0a/authorize"
ACCESS_TOKEN_URL = API_ROOT + "/services/oauth/1.0a/getAccessToken"
HEADERS = {"Accept": "application/json"}

if not API_KEY or not API_SECRET:
    raise RuntimeError(
        "Missing SmugMug credentials. Set SMUGMUG_API_KEY and "
        "SMUGMUG_API_SECRET in your .env file."
    )


# ----------------------------- OAuth / API ---------------------------------

def save_tokens(token, secret):
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(
        json.dumps({"oauth_token": token, "oauth_token_secret": secret, "access": "Full"}, indent=2),
        encoding="utf-8",
    )
    try:
        TOKEN_FILE.chmod(0o600)
    except OSError:
        pass


def oauth_login():
    if TOKEN_FILE.exists():
        try:
            saved = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
            if saved.get("access") != "Full":
                raise KeyError("access")
            return OAuth1Session(
                API_KEY,
                client_secret=API_SECRET,
                resource_owner_key=saved["oauth_token"],
                resource_owner_secret=saved["oauth_token_secret"],
            )
        except (ValueError, KeyError, OSError):
            print("One-time re-authorization needed to get full read access.")

    request_session = OAuth1Session(
        API_KEY, client_secret=API_SECRET, callback_uri="oob"
    )
    request_tokens = request_session.fetch_request_token(REQUEST_TOKEN_URL)
    print("\nAuthorize this application at:\n")
    print(request_session.authorization_url(
        AUTHORIZE_URL, Access="Full", Permissions="Read"))
    verifier = input("\nEnter the SmugMug PIN: ").strip()

    access_session = OAuth1Session(
        API_KEY,
        client_secret=API_SECRET,
        resource_owner_key=request_tokens["oauth_token"],
        resource_owner_secret=request_tokens["oauth_token_secret"],
        verifier=verifier,
    )
    tokens = access_session.fetch_access_token(ACCESS_TOKEN_URL)
    save_tokens(tokens["oauth_token"], tokens["oauth_token_secret"])
    return OAuth1Session(
        API_KEY,
        client_secret=API_SECRET,
        resource_owner_key=tokens["oauth_token"],
        resource_owner_secret=tokens["oauth_token_secret"],
    )


def api_get(session, uri_or_url, params=None, stream=False):
    url = uri_or_url if uri_or_url.startswith("http") else urljoin(API_ROOT, uri_or_url)
    while True:
        response = session.get(
            url, headers=None if stream else HEADERS, params=params, stream=stream, timeout=(20, 120)
        )
        if response.status_code == 429:
            wait = int(response.headers.get("Retry-After", "60"))
            print(f"Rate limited; waiting {wait} seconds...")
            time.sleep(max(wait, 1))
            continue
        response.raise_for_status()
        return response


def paged_items(session, uri, collection_key, count=100):
    """Yield all items from a SmugMug paginated endpoint."""
    url = uri
    params = {"count": count}
    while url:
        response = api_get(session, url, params=params)
        params = None
        response_data = response.json().get("Response", {})
        yield from response_data.get(collection_key, [])
        pages = response_data.get("Pages") or {}
        next_page = pages.get("NextPage") or response_data.get("NextPage")
        url = next_page


# ------------------------------- SQLite ------------------------------------

def image_key(image_uri):
    """/api/v2/image/AbC123-0 -> AbC123 (the -N suffix is a revision number)."""
    return image_uri.rstrip("/").rsplit("/", 1)[-1].rsplit("-", 1)[0]


def local_db_path():
    """Keep the database on this computer's own disk, not in the download folder."""
    if os.getenv("SMUGMUG_DB"):
        return Path(os.getenv("SMUGMUG_DB")).expanduser()
    tag = hashlib.md5(str(DOWNLOAD_FOLDER).encode()).hexdigest()[:8]
    return Path.home() / ".smugmug_sync" / f"history-{tag}.sqlite3"


def connect_db():
    DOWNLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
    path = local_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.is_file() and not path.exists():
        temp = path.with_suffix(".copying")
        temp.unlink(missing_ok=True)
        staged = path.with_suffix(".old")
        shutil.copyfile(DB_PATH, staged)
        journal = Path(str(DB_PATH) + "-journal")
        if journal.exists():
            shutil.copyfile(journal, str(staged) + "-journal")
        source, copy = sqlite3.connect(staged), sqlite3.connect(temp)
        try:
            source.backup(copy)
        except sqlite3.Error as exc:
            raise SystemExit(f"Could not read your old history at {DB_PATH}: {exc}\n"
                             "Check that the drive is connected, then run again.")
        finally:
            source.close()
            copy.close()
        temp.replace(path)
        staged.unlink(missing_ok=True)
        print(f"Copied download history to {path}")
    db = sqlite3.connect(path, timeout=30)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS galleries (
            album_uri TEXT PRIMARY KEY, node_uri TEXT, gallery_name TEXT NOT NULL,
            folder_path TEXT NOT NULL, selected INTEGER NOT NULL DEFAULT 0,
            last_seen TEXT DEFAULT CURRENT_TIMESTAMP, last_sync TEXT);
        CREATE TABLE IF NOT EXISTS items (
            album_uri TEXT NOT NULL, image_key TEXT NOT NULL, local_path TEXT,
            downloaded_at TEXT, ignored INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (album_uri, image_key));
        CREATE TABLE IF NOT EXISTS folders (
            url_path TEXT PRIMARY KEY, name TEXT, node_uri TEXT, web_uri TEXT);
    """)
    columns = {r[1] for r in db.execute("PRAGMA table_info(galleries)")}
    if "url_path" not in columns:
        db.execute("ALTER TABLE galleries ADD COLUMN url_path TEXT")
    if "gone" not in columns:
        db.execute("ALTER TABLE galleries ADD COLUMN gone INTEGER NOT NULL DEFAULT 0")
    # Import history from the v2.x table (which is left untouched).
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='downloads'").fetchone():
        for album, uri, path, when in db.execute(
                "SELECT album_uri, image_uri, local_path, downloaded_at FROM downloads").fetchall():
            db.execute("INSERT OR IGNORE INTO items(album_uri, image_key, local_path, downloaded_at) "
                       "VALUES (?,?,?,?)", (album, image_key(uri), path, when))
    db.commit()
    return db


# --------------------------- SmugMug discovery -----------------------------

def safe_component(value):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(value or "Untitled"))
    return value.strip(" .") or "Untitled"


def local_dir(url_path):
    return DOWNLOAD_FOLDER.joinpath(*[safe_component(p) for p in url_path.split("/") if p])


def find_root_node(session):
    user = api_get(session, "/api/v2!authuser").json()["Response"]["User"]
    return user, user["Uris"]["Node"]["Uri"]


def refresh_galleries(session, db, root_uri):
    found = 0

    def visit(node_uri, parent_path):
        nonlocal found
        print(f"  reading {parent_path or '/'} ...", flush=True)
        # Note: no slash before "!children".
        for node in paged_items(session, node_uri + "!children", "Node"):
            url_path = node.get("UrlPath") or f"{parent_path}/{node.get('UrlName') or node.get('Name')}"
            if node.get("Type") == "Folder":
                db.execute("INSERT OR REPLACE INTO folders VALUES (?,?,?,?)", ("/" + url_path.strip("/"),
                           node.get("Name"), node.get("Uri"), node.get("WebUri")))
                visit(node["Uri"], url_path)
            elif node.get("Type") == "Album":
                album_uri = node.get("Uris", {}).get("Album", {}).get("Uri")
                if not album_uri:
                    print(f"  ! No album link for {url_path}")
                    continue
                db.execute("""
                    INSERT INTO galleries(album_uri, node_uri, gallery_name, folder_path, url_path)
                    VALUES (?,?,?,?,?)
                    ON CONFLICT(album_uri) DO UPDATE SET node_uri=excluded.node_uri,
                        gallery_name=excluded.gallery_name, folder_path=excluded.folder_path,
                        url_path=excluded.url_path, gone=0, last_seen=CURRENT_TIMESTAMP
                """, (album_uri, node["Uri"], node.get("Name") or "Untitled",
                      parent_path.strip("/"), url_path))
                found += 1

    with db:  # all or nothing: a failed refresh changes nothing
        db.execute("UPDATE galleries SET gone=1")
        db.execute("DELETE FROM folders")
        visit(root_uri, "")
    print(f"Found {found} galleries. New ones start unselected.")


# ------------------------------ Choosing -----------------------------------

def parse_numbers(text, maximum):
    """'1,3-5 8' -> [1,3,4,5,8]. Returns None if anything is invalid."""
    picked = set()
    for part in re.split(r"[,\s]+", text.strip()):
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not match:
            return None
        low, high = int(match[1]), int(match[2] or match[1])
        if not 1 <= low <= high <= maximum:
            return None
        picked.update(range(low, high + 1))
    return sorted(picked)


def choose_galleries(db):
    while True:
        rows = db.execute("SELECT album_uri, url_path, selected FROM galleries "
                          "WHERE gone=0 AND url_path IS NOT NULL ORDER BY url_path COLLATE NOCASE").fetchall()
        print()
        for number, (_, path, selected) in enumerate(rows, 1):
            print(f"{number:4}. [{'x' if selected else ' '}] {path}")
        choice = input("\nToggle numbers (e.g. 1,3-5), A=all, C=clear, D=done: ").strip().lower()
        if choice == "d":
            return
        if choice in ("a", "c"):
            db.execute("UPDATE galleries SET selected=?", (1 if choice == "a" else 0,))
        else:
            numbers = parse_numbers(choice, len(rows))
            if numbers is None:
                print("Not a valid choice.")
                continue
            for n in numbers:
                db.execute("UPDATE galleries SET selected=1-selected WHERE album_uri=?", (rows[n - 1][0],))
        db.commit()


def has_file(path, is_video):
    if not path or not Path(path).is_file():
        return False
    if is_video:  # v2.x could save a JPEG still under a video's name
        with open(path, "rb") as handle:
            return handle.read(3) != b"\xff\xd8\xff"
    return True


def new_items(session, db, album_uri, redownload_missing):
    result, seen = [], {}   # seen: checksum -> name of the copy we are keeping
    everything = list(paged_items(session, album_uri + "!images", "AlbumImage"))
    known = {r[0] for r in db.execute("SELECT image_key FROM items WHERE album_uri=?", (album_uri,))}
    # Copies already in the history win over new ones.
    everything.sort(key=lambda i: (i.get("ImageKey") or image_key(i["Uris"]["Image"]["Uri"])) not in known)
    for item in everything:
        key = item.get("ImageKey") or image_key(item["Uris"]["Image"]["Uri"])
        row = db.execute("SELECT local_path, ignored FROM items WHERE album_uri=? AND image_key=?",
                         (album_uri, key)).fetchone()
        checksum = item.get("ArchivedMD5")   # identical checksum = identical original file
        if row:
            if checksum:
                seen.setdefault(checksum, item.get("FileName", key))
            path, ignored = row
            if ignored:
                continue
            is_video = bool(item.get("IsVideo"))
            bad_video = is_video and path and Path(path).is_file() and not has_file(path, True)
            if not bad_video and (not redownload_missing or has_file(path, is_video)):
                continue
        elif checksum:
            if checksum in seen:
                print(f"  duplicate skipped: {item.get('FileName', key)} (same file as {seen[checksum]})", flush=True)
                continue
            seen[checksum] = item.get("FileName", key)
        item["key"] = key
        result.append(item)
    return result


def choose_items(db, album_uri, url_path, items):
    print(f"\n=== {url_path}: {len(items)} new ===")
    for number, item in enumerate(items, 1):
        kind = "video" if item.get("IsVideo") else "photo"
        size = (item.get("ArchivedSize") or 0) / 1_000_000
        print(f"{number:4}. {kind}  {item.get('FileName', item['key'])}"
              f"  {f'{size:.1f} MB' if size else ''}  {item.get('WebUri', '')}")
    while True:
        choice = input("Download which? numbers (1,3-5), A=all, P=photos, V=videos, "
                       "I <numbers>=never offer again, Enter=skip: ").strip().lower()
        if not choice:
            return []
        if choice == "a":
            return items
        if choice in ("p", "v"):
            return [i for i in items if bool(i.get("IsVideo")) == (choice == "v")]
        ignore = choice.startswith("i ")
        numbers = parse_numbers(choice[2:] if ignore else choice, len(items))
        if numbers is None:
            print("Not a valid choice.")
            continue
        chosen = [items[n - 1] for n in numbers]
        if not ignore:
            return chosen
        with db:
            for item in chosen:
                db.execute("INSERT INTO items(album_uri, image_key, ignored) VALUES (?,?,1) "
                           "ON CONFLICT(album_uri, image_key) DO UPDATE SET ignored=1",
                           (album_uri, item["key"]))
        items = [i for i in items if i not in chosen]
        print(f"Ignored {len(chosen)}.")
        return choose_items(db, album_uri, url_path, items) if items else []


# ----------------------------- Downloading ---------------------------------

def media_source(session, item):
    """Return (url, expected_md5_or_None)."""
    uris = item.get("Uris", {})
    detail = None

    def image_detail():
        return api_get(session, uris["Image"]["Uri"]).json()["Response"]["Image"]

    if item.get("IsVideo"):
        # ArchivedUri is not used for videos; never fall back to a still image.
        link = uris.get("LargestVideo", {}).get("Uri")
        if not link:
            link = image_detail().get("Uris", {}).get("LargestVideo", {}).get("Uri")
        if link:
            url = api_get(session, link).json()["Response"].get("LargestVideo", {}).get("Url")
            if url:
                return url, None
        raise RuntimeError("no video file available (it may still be processing)")

    if item.get("ArchivedUri"):
        return item["ArchivedUri"], item.get("ArchivedMD5")
    detail = image_detail()
    if detail.get("ArchivedUri"):
        return detail["ArchivedUri"], detail.get("ArchivedMD5")
    link = detail.get("Uris", {}).get("LargestImage", {}).get("Uri")
    if link:
        url = api_get(session, link).json()["Response"].get("LargestImage", {}).get("Url")
        if url:
            print("    (original not available; saving the largest size)")
            return url, None
    raise RuntimeError("no downloadable URL")


def unique_target(folder, filename):
    target = folder / safe_component(filename)
    n = 2
    stem, suffix = target.stem, target.suffix
    while target.exists():
        target = folder / f"{stem} ({n}){suffix}"
        n += 1
    return target


def file_md5(path):
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def record(db, album_uri, key, path):
    with db:
        db.execute("INSERT OR REPLACE INTO items(album_uri, image_key, local_path, downloaded_at, ignored) "
                   "VALUES (?,?,?,CURRENT_TIMESTAMP,0)", (album_uri, key, str(path)))


PROGRESS = {}   # current file, read by the browser page


def download_item(session, db, album_uri, url_path, item, allow_unverified=False):
    print(f"  starting {url_path}/{item.get('FileName', item['key'])}", flush=True)
    url, expected_md5 = media_source(session, item)
    folder = local_dir(url_path)
    folder.mkdir(parents=True, exist_ok=True)
    name = item.get("FileName") or item["key"]
    if item.get("IsVideo"):  # served file may be MP4 even if the upload was MOV
        name = Path(name).stem + (Path(urlparse(url).path).suffix or ".mp4")
    elif not Path(name).suffix:
        name += ".jpg"
    existing = folder / safe_component(name)
    if expected_md5 and existing.is_file() and file_md5(existing) == expected_md5.lower():
        record(db, album_uri, item["key"], existing)
        print(f"  = already on disk: {existing}")
        return
    target = unique_target(folder, name)
    temp = target.with_name(target.name + ".part")
    digest = hashlib.md5()
    try:
        with api_get(session, url, stream=True) as response, open(temp, "wb") as output:
            done = 0
            total = int(response.headers.get("Content-Length") or 0)
            PROGRESS.update(name=name, done=0, total=total)
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                output.write(chunk)
                digest.update(chunk)
                before, done = done, done + len(chunk)
                PROGRESS["done"] = done
                if done // 25_000_000 > before // 25_000_000:
                    print(f"    {done / 1e6:.0f} MB so far ...", flush=True)
        if expected_md5 and digest.hexdigest() != expected_md5.lower():
            detail = (f"checksum mismatch (got {temp.stat().st_size} bytes, "
                      f"SmugMug lists {item.get('ArchivedSize', 'unknown')})")
            if not allow_unverified or not temp.stat().st_size:
                raise RuntimeError(detail)
            existing = folder / safe_component(f"{Path(name).stem} (unverified){Path(name).suffix}")
            target = unique_target(folder, existing.name)
            print(f"  UNVERIFIED, saving anyway: {url_path}/{name}: {detail}", flush=True)
        for old in [existing] + sorted(folder.glob("*")):
            stem_ok = old == existing or re.fullmatch(
                re.escape(existing.stem) + r" \(\d+\)" + re.escape(existing.suffix), old.name)
            if (stem_ok and old.is_file() and old.stat().st_size == temp.stat().st_size
                    and file_md5(old) == digest.hexdigest()):
                target = old
                break
        else:
            temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    record(db, album_uri, item["key"], target)
    print(f"  + {target}")


def scan_and_download(session, db):
    galleries = db.execute("SELECT album_uri, url_path FROM galleries WHERE selected=1 AND gone=0 "
                           "AND url_path IS NOT NULL ORDER BY url_path").fetchall()
    if not galleries:
        print("No galleries selected. Use option 2 first.")
        return
    missing = input("Also offer files you downloaded before but are no longer on disk? [y/N]: ").strip().lower() == "y"
    queue = []
    for album_uri, url_path in galleries:
        try:
            items = new_items(session, db, album_uri, missing)
        except Exception as exc:
            print(f"! Could not scan {url_path}: {exc}")
            continue
        if not items:
            print(f"{url_path}: nothing new")
            continue
        queue += [(album_uri, url_path, i) for i in choose_items(db, album_uri, url_path, items)]
    if not queue or input(f"\nDownload {len(queue)} item(s) now? [y/N]: ").strip().lower() != "y":
        print("Nothing downloaded.")
        return
    errors = 0
    for album_uri, url_path, item in queue:
        try:
            for attempt in (1, 2, 3):
                try:
                    download_item(session, db, album_uri, url_path, item)
                    break
                except (OSError, RuntimeError):
                    if attempt == 3:
                        raise
                    time.sleep(5 * attempt)
        except Exception as exc:
            disk = isinstance(exc, sqlite3.OperationalError) or (
                isinstance(exc, OSError) and exc.errno in (5, 28, 30))
            if disk:
                print(f"\nStopping: storage problem while saving {url_path}: {exc!r}\n"
                      f"Database: {local_db_path()}\nDownloads: {DOWNLOAD_FOLDER}")
                return
            errors += 1
            print(f"  ! {url_path}/{item.get('FileName', item['key'])}: {exc}")
    print(f"\nDone: {len(queue) - errors} downloaded, {errors} failed (failures are offered again next time).")


def pending_moves(db):
    """Downloads whose folder no longer matches their gallery URL (for example, after a rename)."""
    moves = []
    for album, key, path, url_path in db.execute(
            "SELECT i.album_uri, i.image_key, i.local_path, g.url_path FROM items i JOIN galleries g "
            "USING(album_uri) WHERE g.gone=0 AND i.local_path IS NOT NULL AND g.url_path IS NOT NULL"):
        source = Path(path)
        if source.is_file() and source.parent != local_dir(url_path):
            moves.append((album, key, source, local_dir(url_path)))
    return moves


def do_moves(db, moves):
    for album, key, source, folder in moves:
        folder.mkdir(parents=True, exist_ok=True)
        target = unique_target(folder, source.name)
        shutil.move(source, target)
        with db:
            db.execute("UPDATE items SET local_path=? WHERE album_uri=? AND image_key=?",
                       (str(target), album, key))


def organize_existing(db):
    moves = pending_moves(db)
    if not moves:
        print("Nothing needs moving.")
        return
    for _, _, source, folder in moves:
        print(f"  {source} -> {folder}")
    if input(f"Move these {len(moves)} file(s)? [y/N]: ").strip().lower() != "y":
        return
    do_moves(db, moves)
    print("Moved.")


# ------------------------------- Inventory ---------------------------------

def inventory_csv(session, db):
    """One row per folder and gallery, fixed columns. Folder counts include everything beneath."""
    saved = dict(db.execute("SELECT album_uri, COUNT(*) FROM items WHERE local_path IS NOT NULL "
                            "GROUP BY album_uri"))
    albums = {}
    try:  # album list: up to 100 galleries per request
        nick = api_get(session, "/api/v2!authuser").json()["Response"]["User"]["NickName"]
        for found in paged_items(session, f"/api/v2/user/{nick}!albums", "Album"):
            albums[found["Uri"]] = found
            if len(albums) % 100 == 0:
                print(f"  counted {len(albums)} galleries ...", flush=True)
    except Exception as exc:
        print(f"  ! Album list failed, counting one gallery at a time: {exc}")

    def parts_of(path):
        return tuple(p for p in path.split("/") if p)

    def new_folder(name="", node="", web=""):
        return {"Type": "Folder", "Name": name, "Node URI": node, "Album URI": "", "Web URI": web,
                "count": 0, "have": 0, "incomplete": False}

    rows = {}
    for url_path, name, node, web in db.execute("SELECT url_path, name, node_uri, web_uri FROM folders"):
        rows[parts_of(url_path)] = new_folder(name, node, web)
    for album, node, name, url_path in db.execute(
            "SELECT album_uri, node_uri, gallery_name, url_path FROM galleries "
            "WHERE gone=0 AND url_path IS NOT NULL").fetchall():
        info = albums.get(album, {})
        if info.get("ImageCount") is None:
            print(f"  counting {url_path} ...", flush=True)
            try:
                info = api_get(session, album).json()["Response"]["Album"]
            except Exception as exc:
                print(f"  ! No count for {url_path}: {exc}")
        parts, count, have = parts_of(url_path), info.get("ImageCount"), saved.get(album, 0)
        rows[parts] = {"Type": "Gallery", "Name": name, "Node URI": node, "Album URI": album,
                       "Web URI": info.get("WebUri", ""), "count": count, "have": have,
                       "incomplete": count is None}
        for depth in range(1, len(parts)):
            folder = rows.setdefault(parts[:depth], new_folder(parts[depth - 1]))
            folder["count"] += count or 0
            folder["have"] += have
            folder["incomplete"] |= count is None

    columns = ["Type", "Name", "Depth", "Parent Folder", "Folder Path", "URL Path", "Node URI",
               "Album URI", "Web URI", "Files on SmugMug", "Files in download history"]
    out = io.StringIO()
    writer = csv.DictWriter(out, columns, extrasaction="ignore")
    writer.writeheader()
    for parts in sorted(rows, key=lambda p: [x.casefold() for x in p]):
        row, parent = rows[parts], parts[:-1]
        row.update({"Depth": len(parts), "URL Path": "/" + "/".join(parts),
                    "Folder Path": "/" + "/".join(parent),
                    "Parent Folder": (rows[parent]["Name"] or parent[-1]) if parent else "",
                    "Files on SmugMug": "unknown" if row["incomplete"] else row["count"],
                    "Files in download history": row["have"]})
        for key in ("Name", "Parent Folder"):  # stop spreadsheets reading a name as a formula
            if str(row[key]).startswith(("=", "+", "-", "@")):
                row[key] = "'" + row[key]
        writer.writerow(row)
    return out.getvalue()


LOG_PATH = Path(os.getenv("SMUGMUG_LOG") or Path.home() / ".smugmug_sync" / "smugmug.log").expanduser()


class Tee:
    """Copy everything shown in the window into the log file, with timestamps."""
    def __init__(self, screen, log):
        self.screen, self.log, self.start = screen, log, True

    def write(self, text):
        self.screen.write(text)
        for line in text.splitlines(keepends=True):
            if self.start:
                self.log.write(time.strftime("%Y-%m-%d %H:%M:%S  "))
            self.log.write(line)
            self.start = line.endswith("\n")
        self.log.flush()

    def flush(self):
        self.screen.flush()
        self.log.flush()


def start_log():
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if LOG_PATH.exists():   # keep only this run and the one before
        LOG_PATH.replace(LOG_PATH.with_name(LOG_PATH.stem + ".previous" + LOG_PATH.suffix))
    log = open(LOG_PATH, "w", encoding="utf-8", errors="replace")
    sys.stdout, sys.stderr = Tee(sys.stdout, log), Tee(sys.stderr, log)
    print(f"--- started; log file: {LOG_PATH}")


def main():
    start_log()
    db = connect_db()
    try:
        session = oauth_login()
        user, root_uri = find_root_node(session)
        print(f"Signed in as {user.get('NickName')}. Saving to {DOWNLOAD_FOLDER}")
        refresh_galleries(session, db, root_uri)
        while True:
            print("\n1. Find new items and choose downloads\n2. Choose galleries\n"
                  "3. Refresh gallery list\n4. Move old downloads into URL-matching folders\n"
                  "5. Restore ignored items\n6. Exit\n7. Export folder/gallery counts (CSV)")
            choice = input("Choose: ").strip()
            if choice == "1":
                scan_and_download(session, db)
            elif choice == "2":
                choose_galleries(db)
            elif choice == "3":
                refresh_galleries(session, db, root_uri)
            elif choice == "4":
                organize_existing(db)
            elif choice == "5":
                with db:
                    db.execute("DELETE FROM items WHERE ignored=1 AND local_path IS NULL")
                    db.execute("UPDATE items SET ignored=0")
                print("Ignored items will be offered again.")
            elif choice == "7":
                report = DOWNLOAD_FOLDER / "smugmug_inventory.csv"
                report.write_text(inventory_csv(session, db), encoding="utf-8-sig", newline="")
                print(f"Saved {report}")
            elif choice == "6":
                return
    finally:
        db.close()


if __name__ == "__main__":
    main()
