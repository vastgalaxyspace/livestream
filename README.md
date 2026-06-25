# LiveStreamData Clevguard Runner

This project runs `main.py`, opens the configured Clevguard live screen, captures images, sends them to Google Vision OCR, and posts the extracted values to the configured API.

## Run On A New PC

1. Install Python 3.10 or newer.
   Make sure "Add python.exe to PATH" is selected during install.
2. Copy this `LiveStreamData` folder to the new PC.
3. Double-click `Main_run.bat`.

On first run, `Main_run.bat` calls `setup_and_run.bat` automatically. It creates a fresh `venv`, installs `requirements.txt`, installs Playwright Chromium, then starts `main.py`.

After setup is complete, use `Main_run.bat` every time.

## Keep These Files

- `Main_run.bat`
- `setup_and_run.bat`
- `requirements.txt`
- `main.py`
- `app\config\users.json`
- `app\credentials\service_account.json`

Do not copy an old `venv` folder from another PC. The launcher creates it again.
