# Supabase Auth Setup (EduPilot)

This project uses Supabase Auth for email/password login on the frontend, while the backend keeps its own role/profile record in the app database.

## 1) Environment variables

Set these as environment variables (locally in your `.env` / shell, and on Render as service environment variables). **Do not commit real secret values.**

### Frontend (Streamlit / UI)

- `SUPABASE_URL` = your Supabase project URL
- `SUPABASE_ANON_KEY` = your Supabase anon/public key  
  (or `SUPABASE_PUBLISHABLE_KEY` if your setup uses that name)
- `API_URL` = backend API base URL (for local dev this is usually your local backend URL; on Render use the deployed backend URL)

### Backend (FastAPI)

- `DATABASE_URL` = backend database connection string (keep this configured)
- `SUPABASE_URL` = your Supabase project URL (optional but recommended to keep config consistent)
- `SUPABASE_ANON_KEY` = your Supabase anon/public key (optional; no service role key required for this flow)
- `ADMIN_PASSWORD` = admin password for the built-in admin-token login fallback (local/admin recovery)

Notes:
- Never paste real keys/passwords into docs, screenshots, or source control.
- The frontend must use only public Supabase keys (anon/publishable). Do not use a Supabase service role key in the frontend.

## 2) Enable Email auth in Supabase

1. Open your Supabase project dashboard.
2. Go to **Authentication > Providers > Email**.
3. Enable **Email** provider.
4. Configure email confirmation settings as you prefer (for local/testing you may disable confirmation; for production keep confirmation enabled).
5. Save changes.

After this, users can sign up / sign in with email and password from the EduPilot app.

## 2b) Enable Google sign-in (OAuth) in Supabase

Google sign-in is optional but supported by the app ("Continue with Google").

1. In Google Cloud Console, create an OAuth client (Web application) and copy the **Client ID** and **Client Secret**.
2. In Supabase Dashboard, go to **Authentication > Providers > Google** and enable Google.
3. Paste the Google OAuth Client ID/Secret into the Supabase Google provider settings.
4. In Supabase **Authentication > URL Configuration**, set the Site URL / Redirect URLs to include your frontend URL(s), for example:
   - local: `http://localhost:8501`
   - Render: your deployed frontend URL (the exact Render frontend URL must be in the allow-list)
5. In Google Cloud OAuth settings, add Supabase's callback URL as an authorized redirect URI (Supabase shows this on the Google provider page).

If Google provider is not enabled/configured, the app shows a clear "Google sign-in is not configured yet" message (it does not crash).

## 3) Create an admin user (role promotion)

Roles are stored in the backend `profiles` table (app database), not in Supabase user metadata.

1. In the EduPilot app, sign up once using the admin email address (normal email/password signup).
2. Open Supabase Dashboard > **Table Editor**.
3. Open the `profiles` table (in the app database used by the backend).
4. Find the row for that admin user's email / auth user.
5. Set `role` to `admin`.
6. Save the row.

Important:
- Keep role values only: `student` or `admin`.
- New profiles default to `student`.
- `ADMIN_PASSWORD` env fallback still works for local/admin-token login (`/admin/login`) even when using Supabase Auth for regular users.

## 4) Profiles table (auto-created)

- The backend auto-creates the `profiles` table on startup/use (via `ensure_profiles_table()` / platform DB initialization).
- You do not need to manually create the `profiles` table.
- If the table is missing in a fresh environment, starting/using the backend will create it automatically.

## Quick local checklist

- Backend has `DATABASE_URL` set (and `ADMIN_PASSWORD` if you want admin-token login).
- Frontend has `SUPABASE_URL`, `SUPABASE_ANON_KEY` (or `SUPABASE_PUBLISHABLE_KEY`), and `API_URL` set.
- Email provider is enabled in Supabase Authentication.
- Admin user signs up once, then their `profiles.role` is set to `admin`.
