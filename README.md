# Download Your SmugMug Photos Using the API

A Python-based tool to download your SmugMug photos and videos using the SmugMug API.

## 📸 SmugMug Photo Downloader

This Python script authenticates with the SmugMug API using OAuth 1.0a, retrieves your albums and images, and downloads them into locally organized folders.

API credentials and download settings are stored securely in a `.env` file instead of being hardcoded into the Python script.

## 🚀 Features

- OAuth 1.0a authentication with manual PIN entry.
- Fetches authenticated user information (nickname, user key, etc.).
- Retrieves all SmugMug albums with automatic pagination.
- Retrieves all images within each album with automatic pagination.
- Downloads photos and supported videos.
- Organizes downloads into individual album folders.
- Configurable download destination through `.env`.
- Handles SmugMug API rate limits (HTTP 429).
- Respects `Retry-After` headers when rate limits are reached.
- Displays API rate-limit information.
- Skips files that have already been downloaded.

## 🔐 SmugMug API Credentials

Before using this script, you need to register your application with SmugMug and obtain an API key and API secret.

**Useful links:**

- [SmugMug API Documentation – Basics](https://api.smugmug.com/api/v2/doc/tutorial/basics.html)
- [SmugMug API Documentation](https://api.smugmug.com/api/v2/doc)
- [SmugMug Developer Portal](https://www.smugmug.com/app/developer)

## 🛠️ Requirements

- Python 3.7+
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
├── smugmug_downloader.py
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
```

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

Photos and videos are organized by album name.

Example:

```text
P:\MySmugMugBackup\
│
├── Summer Vacation 2023\
│   ├── IMG_001.jpg
│   ├── IMG_002.jpg
│   └── ...
│
├── Family Reunion\
│   ├── photo1.jpg
│   ├── photo2.jpg
│   └── ...
│
└── Other Albums\
    └── ...
```

## 🧪 Usage

### 1. Install Dependencies

```powershell
python -m pip install -r requirements.txt
```

### 2. Configure Credentials

Make sure your `.env` file contains:

- SmugMug API key
- SmugMug API secret
- Desired download folder

### 3. Run the Downloader

```powershell
python smugmug_downloader.py
```

### 4. Authenticate with SmugMug

The script will:

1. Start an OAuth 1.0a authentication session.
2. Display a SmugMug authorization URL.
3. Open the URL in your browser.
4. Authorize the application.
5. Provide a PIN.
6. Enter the PIN into the command prompt.

Once authenticated, the script retrieves your albums.

### 5. Select Albums to Download

The downloader displays your albums in pages of 15.

Available commands:

| Input        | Action                      |
| ------------ | --------------------------- |
| Album number | Download the selected album |
| `n`          | Next page                   |
| `p`          | Previous page               |
| `q`          | Quit                        |

After downloading an album, you can choose whether to download another.

## 🧠 Notes

- SmugMug API responses are automatically paginated.
- API rate limits are monitored using response headers.
- When HTTP 429 is received, the script waits before retrying.
- Existing files are skipped to avoid unnecessary downloads.
- Photos and supported videos are downloaded into their respective album folders.
- The download destination is controlled by `DOWNLOAD_FOLDER` in `.env`.
- Make sure your configured destination drive is accessible before running the script.
- If authentication fails or access is forbidden, you may need to authenticate again.

## 📝 To-Do

Potential future improvements:

- [ ] Incremental syncing (download only new or changed files).
- [ ] Progress bar showing download status.
- [ ] Logging to a file.
- [ ] Download summary report.
- [ ] Retry handling for temporary network errors.
- [ ] Resume interrupted album downloads.
- [ ] Configurable album selection and filtering.

## 📄 License

MIT License. Use freely and modify as needed.
