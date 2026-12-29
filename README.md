# Download Your SmugMug Photos Using the API

A Python tool that backs up new SmugMug photos and videos into folders matching your SmugMug URLs. You choose what to download. It never changes or deletes anything on SmugMug.

## 🚀 Features

- OAuth 1.0a sign-in with PIN (read-only access).
- Browser page or text menu; choose galleries, then individual items.
- SQLite history, so downloaded files are not offered again.
- Skips identical duplicates within a gallery.
- Checksum verification, retries, rate-limit handling, progress and Stop.
- **My library**: browse, play, search, sort, copy, find duplicates.
- **Compare with SmugMug**: mirror moves and removals locally, after you confirm.
- CSV inventory of folders and galleries. Log file.

## 🔐 SmugMug API Credentials

Before using this script, you need to register your application with SmugMug and obtain an API key and API secret.

**Useful links:**

- [SmugMug API Documentation – Basics](https://api.smugmug.com/api/v2/doc/tutorial/basics.html)
- [SmugMug API Documentation](https://api.smugmug.com/api/v2/doc)
- [SmugMug Developer Portal](https://www.smugmug.com/app/developer)

## 🛠️ Requirements

- Python 3.9+
- `requests`
- `requests-oauthlib`
- `python-dotenv`

### Install Dependencies

Open Command Prompt or PowerShell in your project directory.

Run:

```powershell
python -m pip install -r requirements.txt
```

**Important:** Do not execute `requirements.txt` as a Python script. It is a package installation file.

The `requirements.txt` file should contain:

```text
requests
requests-oauthlib
python-dotenv
```

## 📁 Project Structure

Your project directory should look like this:

```text
D:\DOWNLOAD_SMUGMUG\
│
├── smugmug_gui.py
├── smugmug_sync_v3.py
├── smugmug_library.py
├── requirements.txt
├── .env
├── .env.example
├── .gitignore
└── README.md
```

## 🔐 Configuration (.env)

All configuration settings are stored in a `.env` file located in the same directory as the Python script.

Create a `.env` file by copying `.env.example`.

**Example `.env` configuration:**

```dotenv
SMUGMUG_API_KEY=YOUR_API_KEY
SMUGMUG_API_SECRET=YOUR_API_SECRET
DOWNLOAD_FOLDER=P:\MySmugMugBackup
# Optional
SMUGMUG_DB=D:/DOWNLOAD_SMUGMUG/history.sqlite3
SMUGMUG_LOG=D:/DOWNLOAD_SMUGMUG/smugmug.log
# SMUGMUG_TOKEN_FILE=D:/DOWNLOAD_SMUGMUG/smugmug_oauth.json
```

Keep the database on a local drive, not a NAS or synced folder (this avoids `disk I/O error`). By default the database and log are in `.smugmug_sync` in your user folder. Keep the saved token file private and out of Git, like `.env`.

Replace `YOUR_API_KEY` and `YOUR_API_SECRET` with your actual SmugMug credentials.

### Download Folder

The `DOWNLOAD_FOLDER` variable determines where your photos and videos will be saved.

Default configuration:

```dotenv
DOWNLOAD_FOLDER=P:\MySmugMugBackup
```

You can change this to any accessible local or network drive.

For example:

```dotenv
DOWNLOAD_FOLDER=D:\Photos\SmugMug
```

The destination folder and individual album folders are automatically created if they do not already exist.

**Security note:**

- Never share your `.env` file.
- Never commit `.env` to GitHub.
- The `.gitignore` file excludes `.env` from Git tracking.
- Keep `.env.example` as a template without real credentials.

## 📥 Folder Structure After Download

Folders follow each gallery's URL: `/Travel/Italy/Rome-2024` becomes `DOWNLOAD_FOLDER\Travel\Italy\Rome-2024\`.

## 🧪 Usage

```powershell
python smugmug_gui.py
```

Sign in when asked, then use the page that opens. Keep the terminal open; Ctrl+C quits.

1. Tick galleries, then **Find new items**.
2. Tick items (Shift-click selects a range), then **Download selected**.
3. **Never show selected** hides items. **Stop after current** ends a batch.
4. **Refresh gallery list** after adding or renaming galleries. It lists renamed URLs and offers to move your files.
5. **Export counts (CSV)** writes one row per folder and gallery.

**Include downloaded files that are now gone** offers recorded files again if they are no longer where they were saved. **Keep files that fail the checksum** saves them with `(unverified)` in the name; check them yourself.

### My library

Browse and play local files (some video formats will not play in a browser), search, sort, and save copies elsewhere.

- **Find duplicates** compares contents within each folder and moves the extras you confirm to `_Duplicates`.
- **Compare with SmugMug** reads every gallery. Moved images are moved locally; files no longer found go to `_Removed from SmugMug`. You review the list first. It only covers files in the download history.

Nothing is deleted. Empty those two folders yourself when you are sure.

### Text menu

`python smugmug_sync_v3.py` offers downloading, choosing galleries, refreshing, moving files to match URLs, restoring hidden items and the CSV export. Restoring hidden items is only available here. Run one of the two scripts at a time.

## 🧠 Troubleshooting

- **Log:** `smugmug.log` is the current run and `smugmug.previous.log` the one before. Older runs are removed.
- **Looks stuck:** watch the progress bar. In Windows, clicking in the terminal can pause the script; press Enter.
- **`Rate limited`:** the script waits and continues.
- **Checksum mismatch:** the file is retried three times and not saved unless you allow it.
- **Sign-in problems:** delete the saved token file (`smugmug_oauth.json` by default) and sign in again.

## 📄 License

MIT License. Use freely and modify as needed.
