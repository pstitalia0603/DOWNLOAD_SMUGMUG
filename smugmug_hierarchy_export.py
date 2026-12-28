"""
SmugMug Hierarchy Export

Creates an Excel inventory of the authenticated SmugMug account's folders
and galleries. This is a read-only companion utility to smugmug_sync_v3.py.

Output:
  - Hierarchy: folders and galleries in parent-child order
  - Galleries: flat gallery inventory
  - Data Dictionary: definitions of exported columns

Install:
  pip install requests requests-oauthlib python-dotenv openpyxl

Uses the same .env variables and OAuth token file as smugmug_sync_v3.py:
  SMUGMUG_API_KEY
  SMUGMUG_API_SECRET
  SMUGMUG_TOKEN_FILE (optional)

Optional:
  SMUGMUG_EXPORT_XLSX (default: smugmug_hierarchy.xlsx)

Run:
  python smugmug_hierarchy_export.py

This script only reads SmugMug metadata and writes a local Excel file.
It does not download, move, delete, or modify SmugMug content.
"""

import os
import json
import time
from pathlib import Path
from urllib.parse import urljoin

from dotenv import load_dotenv
from requests_oauthlib import OAuth1Session
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.utils import get_column_letter

load_dotenv()

API_KEY = os.getenv("SMUGMUG_API_KEY")
API_SECRET = os.getenv("SMUGMUG_API_SECRET")
TOKEN_FILE = Path(
    os.getenv("SMUGMUG_TOKEN_FILE", "smugmug_oauth.json")
).expanduser()
OUTPUT_FILE = Path(
    os.getenv("SMUGMUG_EXPORT_XLSX", "smugmug_hierarchy.xlsx")
).expanduser()

API_ROOT = "https://api.smugmug.com"
REQUEST_TOKEN_URL = API_ROOT + "/services/oauth/1.0a/getRequestToken"
AUTHORIZE_URL = API_ROOT + "/services/oauth/1.0a/authorize"
ACCESS_TOKEN_URL = API_ROOT + "/services/oauth/1.0a/getAccessToken"
HEADERS = {"Accept": "application/json"}


def save_tokens(token, secret):
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(
        json.dumps({
            "oauth_token": token,
            "oauth_token_secret": secret,
            "access": "Full",
        }, indent=2),
        encoding="utf-8",
    )
    try:
        TOKEN_FILE.chmod(0o600)
    except OSError:
        pass


def oauth_login():
    """Reuse the full-access token from the sync script, or authorize once."""
    if TOKEN_FILE.exists():
        try:
            saved = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
            if saved.get("access") == "Full":
                return OAuth1Session(
                    API_KEY,
                    client_secret=API_SECRET,
                    resource_owner_key=saved["oauth_token"],
                    resource_owner_secret=saved["oauth_token_secret"],
                )
        except (ValueError, KeyError, OSError):
            pass

    request_session = OAuth1Session(
        API_KEY, client_secret=API_SECRET, callback_uri="oob"
    )
    request_tokens = request_session.fetch_request_token(REQUEST_TOKEN_URL)

    print("\nAuthorize this application at:\n")
    print(request_session.authorization_url(
        AUTHORIZE_URL, Access="Full", Permissions="Read"
    ))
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


def api_get(session, uri_or_url, params=None):
    url = (
        uri_or_url
        if uri_or_url.startswith("http")
        else urljoin(API_ROOT, uri_or_url)
    )
    while True:
        response = session.get(
            url, headers=HEADERS, params=params, timeout=(20, 120)
        )
        if response.status_code == 429:
            wait = int(response.headers.get("Retry-After", "60"))
            print(f"Rate limited; waiting {wait} seconds...")
            time.sleep(max(wait, 1))
            continue
        response.raise_for_status()
        return response


def paged_items(session, uri, collection_key, count=100):
    """Yield every item from a paginated SmugMug endpoint."""
    url = uri
    params = {"count": count}
    while url:
        response = api_get(session, url, params=params)
        params = None
        response_data = response.json().get("Response", {})
        yield from response_data.get(collection_key, [])
        pages = response_data.get("Pages") or {}
        url = pages.get("NextPage") or response_data.get("NextPage")


def get_root_node(session):
    response = api_get(session, "/api/v2!authuser").json()["Response"]
    user = response["User"]
    root_uri = user["Uris"]["Node"]["Uri"]
    return user, root_uri


def build_inventory(session, root_uri):
    """
    Walk the SmugMug node tree.

    Each output row represents a Folder or Album. Folder rows are retained
    even when they contain no galleries.
    """
    hierarchy_rows = []
    gallery_rows = []
    visited_nodes = set()

    def visit(node_uri, parent_path="", parent_name=""):
        if node_uri in visited_nodes:
            return
        visited_nodes.add(node_uri)

        for node in paged_items(session, node_uri + "!children", "Node"):
            node_type = node.get("Type")
            if node_type not in ("Folder", "Album"):
                continue

            name = node.get("Name") or node.get("UrlName") or "Untitled"
            url_path = (
                node.get("UrlPath")
                or "/".join(part for part in (parent_path, name) if part)
            ).strip("/")
            depth = len([part for part in url_path.split("/") if part])
            node_link = node.get("Uri", "")
            album_uri = (
                node.get("Uris", {}).get("Album", {}).get("Uri", "")
                if node_type == "Album" else ""
            )
            web_uri = node.get("WebUri", "")

            row = {
                "Type": node_type,
                "Name": name,
                "Depth": depth,
                "Parent Folder": parent_path,
                "Folder Path": url_path if node_type == "Folder" else parent_path,
                "URL Path": url_path,
                "Node URI": node_link,
                "Album URI": album_uri,
                "Web URI": web_uri,
            }
            hierarchy_rows.append(row)

            if node_type == "Folder":
                visit(node_link, url_path, name)
            else:
                gallery_rows.append({
                    "Gallery Name": name,
                    "Folder Path": parent_path,
                    "URL Path": url_path,
                    "Depth": depth,
                    "Node URI": node_link,
                    "Album URI": album_uri,
                    "Web URI": web_uri,
                })

    visit(root_uri)
    return hierarchy_rows, gallery_rows


def add_table_sheet(workbook, title, headers, rows, table_name):
    ws = workbook.create_sheet(title)
    ws.append(headers)

    for row in rows:
        ws.append([row.get(header, "") for header in headers])

    ws.freeze_panes = "A2"
    ws.sheet_view.showGridLines = False

    if rows:
        end_cell = f"{get_column_letter(len(headers))}{len(rows) + 1}"
        table = Table(displayName=table_name, ref=f"A1:{end_cell}")
        table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium2",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        ws.add_table(table)
        ws.auto_filter.ref = f"A1:{end_cell}"

    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="244062")
        cell.alignment = Alignment(vertical="center")

    for column_cells in ws.columns:
        values = [len(str(c.value or "")) for c in column_cells]
        width = min(max(max(values, default=10) + 2, 12), 65)
        ws.column_dimensions[get_column_letter(column_cells[0].column)].width = width

    ws.row_dimensions[1].height = 24
    return ws


def add_hierarchy_sheet(workbook, rows):
    headers = [
        "Type", "Name", "Depth", "Parent Folder", "Folder Path",
        "URL Path", "Node URI", "Album URI", "Web URI",
    ]
    ws = add_table_sheet(workbook, "Hierarchy", headers, rows, "HierarchyTable")

    # Indent names to make the parent-child structure easy to scan in Excel.
    for row_number, row in enumerate(rows, start=2):
        name_cell = ws.cell(row=row_number, column=2)
        name_cell.alignment = Alignment(indent=min(row["Depth"], 15))
        if row["Type"] == "Folder":
            name_cell.font = Font(bold=True, color="1F4E78")
        else:
            name_cell.font = Font(color="333333")

    ws.column_dimensions["B"].width = 42
    ws.column_dimensions["D"].width = 38
    ws.column_dimensions["E"].width = 38
    ws.column_dimensions["F"].width = 48
    return ws


def add_dictionary_sheet(workbook):
    definitions = [
        ("Type", "Node type returned by SmugMug: Folder or Album."),
        ("Name", "Display name of the folder or gallery."),
        ("Depth", "Number of path levels below the account's root."),
        ("Parent Folder", "URL-style path of the folder that directly contains the item. For a top-level item, this is blank."),
        ("Folder Path", "For a folder, its own path. For a gallery, the containing folder path."),
        ("URL Path", "Full SmugMug URL path represented by the folder or gallery."),
        ("Node URI", "SmugMug API URI identifying the folder or album node."),
        ("Album URI", "SmugMug API URI for the gallery album. Blank for folders."),
        ("Web URI", "Website URI supplied on the SmugMug node, when available."),
        ("Gallery Name", "Gallery display name; used on the flat Galleries worksheet."),
    ]

    ws = workbook.create_sheet("Data Dictionary")
    ws.append(["Field", "Definition"])
    for item in definitions:
        ws.append(list(item))

    ws.freeze_panes = "A2"
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 105

    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="244062")

    for row in ws.iter_rows(min_row=2):
        row[1].alignment = Alignment(wrap_text=True, vertical="top")

    for row_number in range(2, ws.max_row + 1):
        ws.row_dimensions[row_number].height = 32


def export_excel(user, hierarchy_rows, gallery_rows):
    workbook = Workbook()
    # Replace the default worksheet with the three purpose-built sheets.
    default = workbook.active
    workbook.remove(default)

    add_hierarchy_sheet(workbook, hierarchy_rows)

    gallery_headers = [
        "Gallery Name", "Folder Path", "URL Path", "Depth",
        "Node URI", "Album URI", "Web URI",
    ]
    add_table_sheet(
        workbook, "Galleries", gallery_headers, gallery_rows, "GalleriesTable"
    )
    add_dictionary_sheet(workbook)

    # Add account and export metadata in workbook properties.
    workbook.properties.title = "SmugMug Folder and Gallery Hierarchy"
    workbook.properties.subject = "Read-only SmugMug data dictionary export"
    workbook.properties.creator = "SmugMug Hierarchy Export"

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(OUTPUT_FILE)
    print(f"\nExcel export created: {OUTPUT_FILE.resolve()}")
    print(f"Account: {user.get('NickName', 'SmugMug user')}")
    print(f"Folders: {sum(r['Type'] == 'Folder' for r in hierarchy_rows)}")
    print(f"Galleries: {len(gallery_rows)}")


def main():
    if not API_KEY or not API_SECRET:
        raise RuntimeError(
            "Missing SmugMug credentials. Set SMUGMUG_API_KEY and "
            "SMUGMUG_API_SECRET in your .env file."
        )

    print("Connecting to SmugMug...")
    session = oauth_login()
    user, root_uri = get_root_node(session)

    print(f"Reading folder and gallery hierarchy for {user.get('NickName')}...")
    hierarchy_rows, gallery_rows = build_inventory(session, root_uri)

    export_excel(user, hierarchy_rows, gallery_rows)


if __name__ == "__main__":
    main()
