# Bharat Document Vault

A personal document-management application. It is an independent project and is not a government service.

## Run locally on Windows

From the `Bharat_Document_Vault` folder:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open <http://127.0.0.1:5000>, create an account, and sign in. There is no default or demo account. The local SQLite database and uploaded files remain in `database/` and `uploads/`; back up both folders and do not share them. The database is never reset during application startup.

The local launcher `START_BHARAT_DOCUMENT_VAULT.bat` can also install requirements and start the app. It uses the `venv/` folder.

## Vercel persistent storage

Vercel functions do not provide durable local disk. For production, the app uses Supabase PostgreSQL for account/document metadata and a **private** Supabase Storage bucket for documents and profile images. No upload is placed on a public URL. Create/configure Supabase before deploying:

1. Create a Supabase project.
2. In **Database → Connect**, choose the **Shared Pooler, Transaction mode** connection string (port `6543`) and set it as `DATABASE_URL`. The app uses SSL and disables prepared statements for compatibility with transaction pooling.
3. In **Storage**, create a bucket and set it to **private**. Set its name as `SUPABASE_STORAGE_BUCKET`. The app checks that the bucket is private during initialization.
4. Copy the project URL to `SUPABASE_URL`. Copy the server-side `service_role` secret key to `SUPABASE_SERVICE_ROLE_KEY`. Keep this key only in Vercel environment settings; never use it in browser code or commit it.
5. In Vercel, add these environment variables for the **Production** environment:

   - `SECRET_KEY` — stable random value, at least 32 characters. Generate one locally with `py -c "import secrets; print(secrets.token_urlsafe(48))"`.
   - `DATABASE_URL` — Supabase PostgreSQL transaction-pooler connection string.
   - `SUPABASE_URL` — Supabase project URL.
   - `SUPABASE_SERVICE_ROLE_KEY` — server-side secret key.
   - `SUPABASE_STORAGE_BUCKET` — name of the private bucket.
   - `BDV_SINGLE_USER_USERNAME` — the one permitted production login username.
   - `BDV_SINGLE_USER_FULL_NAME` — initial profile name.
   - `BDV_SINGLE_USER_PASSWORD` — initial password, at least 6 characters.

   Vercel normally sets `VERCEL=1` automatically. If that system variable is unavailable, also set `BDV_SINGLE_USER_MODE=1`.

The PostgreSQL schema is created safely on first request. The configured account is inserted only when the database has no users; existing accounts and documents are not deleted or overwritten. If the configured account conflicts with existing production data, the app shows a setup error rather than replacing that data. Registration and username changes are disabled for the single production account; document upload, search, preview, download, delete, profile editing, and password changes remain available.

The existing local SQLite database and files are not automatically copied to Supabase. They remain untouched. Plan a separate, explicit migration if those documents should be copied to cloud storage.

## Deploy

If this Git repository is connected to Vercel, set its Root Directory to the folder containing `app.py` and `requirements.txt` (the repository root), configure the production environment variables above, then push the project changes from that repository root:

```powershell
git status
git add app.py config.py requirements.txt README.md templates static tests
git commit -m "Add persistent document storage and functional dashboard"
git push origin main
```

Vercel can then build from the `Bharat_Document_Vault` project directory. To deploy with the Vercel CLI instead, sign in and link the existing Vercel project, then run `vercel --prod`. Do not deploy until the Supabase variables are configured. After deployment, check `https://<your-deployment>/healthz`; it returns ready only after the database and private bucket are initialized.

## Security notes

- Passwords are stored as Werkzeug password hashes; production credentials are supplied through environment variables.
- All state-changing forms require CSRF tokens. Session cookies are HTTP-only and secure on Vercel.
- Document, preview, avatar, and download routes require authentication and verify document ownership.
- Uploads are limited to 10 MB and checked for allowed extensions and matching file signatures on the server.
- Keep the Supabase service-role key and `SECRET_KEY` private. Do not put either in source code or client-side variables.
