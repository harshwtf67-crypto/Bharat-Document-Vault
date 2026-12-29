# DigiLocker (BDV)

A personal document locker that runs on your own laptop. Independent project: not DigiLocker and not a government service.

## Windows setup
1. Install Python 3.10 or newer from python.org and tick **Add Python to PATH**.
2. Extract the ZIP, open the `bharat_document_vault` folder, type `cmd` in the address bar and press Enter.
3. Run once:

       py -m venv venv
       venv\Scripts\pip install -r requirements.txt

4. Start the server:

       venv\Scripts\python app.py

5. Open http://127.0.0.1:5000. The **demo / demo123** account is created only when a new database is first initialized; if you already have accounts, use your existing username and password.

Stop with `Ctrl + C`. Next time, only step 4 is needed.

## Open on your phone
- Connect the phone and laptop to the same Wi-Fi.
- Use the "Phone:" address printed when the server starts, or the IPv4 address under the laptop's Wi-Fi adapter in `ipconfig`. Do not use `127.0.0.1` on the phone.
- On a trusted home Wi-Fi, set the Windows network profile to **Private** and allow Python through Windows Firewall on **Private networks** if prompted. Avoid enabling access on public Wi-Fi.

## First steps
After creating a new account, you are signed in and taken to the dashboard automatically.

1. Open **Profile** and set your photo, name, date of birth and gender. The **Activity** page shows account creation, sign-ins, profile updates, and document uploads, previews, downloads, and deletions.
2. Use **Add Documents** to upload files (10 MB each).
3. Tap **Preview**, then the round photo at the top right.

## Reset password
There is no password recovery flow. While signed in, change your password in **Settings**. If locked out, stop the server and run:

    venv\Scripts\python -c "import app,sqlite3;from werkzeug.security import generate_password_hash as h;c=sqlite3.connect(app.config.DATABASE);c.execute('UPDATE users SET password_hash=? WHERE id=1',(h('demo123'),));c.commit()"

This sets the password for database user ID 1 to `demo123`; the username is unchanged.
After resetting, sign in with the username belonging to database user ID 1; it may not be `demo`.

## Notes
- Data lives in `database/` and `uploads/`. Back up both. Do not share them.
- Files are not encrypted on disk and traffic is plain HTTP. Use only on a trusted Wi-Fi. This is not production-secure.
- Android browsers can't show PDFs inside a page: tap **Open PDF full screen**.


## Quick local test
Double-click `START_BHARAT_DOCUMENT_VAULT.bat`. It creates a virtual environment, installs dependencies, and opens the app at http://127.0.0.1:5000. Account creation and sign-in do not use SMS codes. The app is reachable from devices on the same trusted Wi-Fi; do not use public Wi-Fi or expose it to the internet.
