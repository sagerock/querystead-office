# Querystead office

An open-source practice core for solo and small US law firms that already work in **Microsoft 365**.

Querystead is a connecting tool. It connects to the things your firm already has. Your matters, people, tasks,
notes and time entries are ordinary SharePoint lists in **your own** Microsoft 365, and your documents stay in
your own SharePoint library, one folder per client and matter. Querystead adds a simple screen on top. It keeps
no client records of its own, so if you stop using it, nothing is lost: everything is still in your Microsoft 365.

## What it does today

| Piece | Where it lives | What you can do |
|---|---|---|
| **Matters** (number, client, type, stage, fee, dates, next step) | A SharePoint list in one practice site | List, filter, open, create, edit |
| **People** (clients, spouses, beneficiaries, fiduciaries, opposing parties) | SharePoint list | Add to a matter; **conflict search** by name (the attorney decides) |
| **Tasks** | SharePoint list | Due and overdue tasks per matter |
| **Notes** (calls, meetings) | SharePoint list | Add from the matter page |
| **Time entries** | SharePoint list | Log time, see billable and not-yet-billed totals |
| **Documents** | Your SharePoint library: `Clients/<client>/<matter>` with numbered subfolders (configurable) | The folders are created with the matter; files are never copied out |
| **Ask your practice site** (optional) | Microsoft 365 Copilot Retrieval API | Ask a question; answers come only from files the signed-in person can open |

Planned, not built yet: draft invoices in **QuickBooks Online** (the attorney sends them from QuickBooks) and
read-only payment matching from **LawPay**. Querystead will never hold or move money, and does no trust
accounting.

## How it keeps your data safe

- **One site only.** The app's Microsoft permission is `Sites.Selected`: it can open only the one practice site
  your admin grants it, nothing else in your tenant.
- **Your own sign-in.** Everyone signs in with their Microsoft work account. The server does the sign-in
  (authorization code with PKCE) and no Microsoft token ever reaches the browser.
- **No copies.** No client records are stored by the app. Settings live in environment variables.
- **AI is optional and yours to choose.** Everything works with AI turned off (the default). If you turn it on,
  pick Amazon Bedrock, Anthropic, OpenAI or any OpenAI-compatible endpoint, including a model on your own computer.

## Run it yourself

It runs on a built-in **demo backend** (four fictional estate-planning matters held in memory, gone when the
server stops) or on **your own SharePoint site**. Everyone signs in with a Microsoft work account from your own
tenant (see "Sign-in" below). `python -m app` with demo data uses a clearly labeled local-only bypass instead,
which works only from this computer and never with SharePoint data.

**With Docker** (builds in about a minute):

Docker always uses Microsoft sign-in, even with demo data, so do the "Sign-in" app registration below first.

1. Copy the settings file: `cp .env.example .env` (it stays next to `docker-compose.yml` and is never committed).
2. Fill in `AUTH_TENANT_ID`, `AUTH_CLIENT_ID`, `AUTH_CLIENT_SECRET` and `AUTH_SESSION_SECRET`, and change
   `AUTH_REDIRECT_URI` to `http://localhost:8080/auth/callback` (the example's 5070 is for running without Docker).
   Add that same address as a Web redirect URI on the sign-in app registration.
3. Leave `STORAGE_BACKEND=fake` for the demo matters, or set `sharepoint` and the SharePoint settings
   (see "Connect your own SharePoint site").
4. Start it:

   ```sh
   docker compose up --build -d
   # open http://localhost:8080 and sign in with your work account
   docker compose logs -f       # if it doesn't load
   docker compose down          # stop it (otherwise it restarts with Docker)
   ```

If a setting is missing the container keeps restarting; `docker compose logs` names the missing settings.
Docker always uses Microsoft sign-in: the local no-sign-in demo (`AUTH_MODE=dev`) works only with
`python -m app` on your own computer.

**Without Docker** (Python 3.12, Node 22):

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m app                      # API on http://127.0.0.1:5070
cd web && npm install && npm run dev         # app on http://127.0.0.1:5173 (proxies /api)
```

Or build the frontend once (`cd web && npm run build`) and `python -m app` serves everything on port 5070.

**Tests:** `.venv/bin/python -m pytest`

**Settings** (environment variables; names in `.env.example`, never commit values):

| Variable | What it does |
|---|---|
| `STORAGE_BACKEND` | `fake` (default, demo data) or `sharepoint` |
| `SHAREPOINT_SITE_ID` or `SHAREPOINT_HOST` + `SHAREPOINT_SITE_PATH` | Your practice site, e.g. `contoso.sharepoint.com` + `sites/Practice` |
| `MS_TENANT_ID`, `MS_CLIENT_ID`, `MS_CLIENT_SECRET` | Your app registration (see below) |
| `FAKE_SEED` | `0` starts the demo backend empty |
| `MATTER_SUBFOLDERS` | Comma-separated folder set per matter; default `1 Intake,2 Drafts,3 Signed,4 Correspondence,5 Funding` |
| `AUTH_TENANT_ID`, `AUTH_CLIENT_ID`, `AUTH_CLIENT_SECRET` | Sign-in app registration (see "Sign-in"); tenant must equal `MS_TENANT_ID` |
| `AUTH_REDIRECT_URI` | `https://<your host>/auth/callback` (`http://localhost:<port>/auth/callback` for testing) |
| `AUTH_SESSION_SECRET` | 32+ random characters (signs the cookie) |
| `AUTH_ALLOWED_USERS`, `AUTH_ALLOWED_GROUPS` | Optional: Entra object ids of the users/groups who may sign in (default: anyone in your tenant) |
| `AUTH_SESSION_HOURS`, `AUTH_IDLE_MINUTES` | Defaults 8 and 60 |
| `AUTH_MODE` | `entra` (default) or `dev` (local bypass, demo data only) |
| `AI_PROVIDER` | `none` (default), `bedrock`, `anthropic`, `openai`, `openai_compatible`; nothing uses AI yet |

### Sign-in

Register a second app in Microsoft Entra (single tenant, "Accounts in this organizational directory only"): a
**Web** platform redirect URI equal to `AUTH_REDIRECT_URI`, a client secret, and only the delegated sign-in
permissions `openid`, `profile`, `email`. The server does the whole sign-in (authorization code with PKCE) and
keeps sessions in memory, so no token reaches the browser; run one worker process. Signing in again is needed
after a restart, after 60 idle minutes and after 8 hours.

### Connect your own SharePoint site

1. **One practice site** (a SharePoint team site) holds everything: lists for matters, people, tasks, notes and
   time, and client folders in its Documents library.
2. **Register an app** in your Microsoft Entra admin center with the Microsoft Graph application permission
   **Sites.Selected** (admin consent), and a client secret. Then grant that app **write** on your one site only
   (`POST /sites/{site-id}/permissions` with `roles: ["write"]`, done by an admin). It can't see anything else
   in your tenant.
3. **Set up the lists** with the provisioning script. Dry run first; it only prints what it would do:

   ```sh
   .venv/bin/python scripts/provision_sharepoint.py --host contoso.sharepoint.com --site-path sites/Practice \
       --auth device --client-id 14d82eec-204b-4c2f-b7e8-296a70dab67e --tenant contoso.com
   # review the plan, then add --apply
   ```

   `--auth device` signs you in as a site owner with a code. The client id above is Microsoft's own
   "Microsoft Graph Command Line Tools" app; Microsoft asks you to approve it the first time. Prefer not to?
   Give your app `manage` instead of `write` in step 2, run the script with `--auth app` (it uses the app's
   `MS_*` settings), then change the grant back to `write`. Everyday use needs only `write`. The script is safe to re-run: it adds what's missing (lists,
   columns, the MatterNumber index, backfills), never deletes or renames, and reports choice values that
   differ from `app/storage/schema.py` instead of changing them. `--help` lists all options.
4. Run the app with `STORAGE_BACKEND=sharepoint` and the variables above.

In each new app registration, Microsoft Entra adds the `User.Read` permission by default. Remove it: the
SharePoint app needs only `Sites.Selected`, and the sign-in app only `openid`, `profile` and `email`.

### Optional: ask your practice site

If your firm has Microsoft 365 Copilot licenses, an **Ask** page can answer questions from the files in your
practice site, using Microsoft's Copilot Retrieval API. Microsoft returns only passages the signed-in person may
open, and the app drops anything outside the practice site. To turn it on, add the delegated permissions
`Files.Read.All` and `Sites.Read.All` to the sign-in app and set `AUTH_GRAPH_SCOPES="Files.Read.All Sites.Read.All"`.
With AI off, Ask shows the matching passages; with AI on, your chosen model writes a short answer with sources.
Questions and answers are not logged.

Live check against a test site with fictional data: `QO_LIVE_SHAREPOINT=1 .venv/bin/python -m pytest tests/test_live_sharepoint.py`
(adds one marked task, note and time entry to matter 2026-901, then deletes exactly those).

**Layout:** `app/` Flask API (`storage/` adapters and `schema.py`, the list/column map; `service.py` rules, `conflicts.py` name search, `ai.py`
optional AI), `scripts/provision_sharepoint.py`, `web/` React + Vite, `docs/data-model.md` the SharePoint lists the app reads and writes.

Licensed MIT (`LICENSE`). The code is free to use; the Querystead name is SageRock's trademark, so forks run
under their own name.
