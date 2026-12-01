# Deploying NEXORA AI for â‚¹0 on Render Free + Neon Free (Windows 11 guide)

This guide puts NEXORA AI on one public web address using **one Render Free web service** (it serves both the React website and the FastAPI backend) and **one Neon Free PostgreSQL database**. Nothing here requires a paid plan or a paid package.

> **Read this first â€” what "free" means here**
> - The site **goes to sleep after 15 minutes without visitors** and takes about a minute to wake up (Render's documented behaviour).
> - Files stored on the server's disk are **erased on every restart, redeploy and sleep**. Chats, memory, accounts and extracted document text live in PostgreSQL and survive. See [Limits on Render Free](#limits-on-render-free) for the full list.
> - Free-tier rules (hours, storage, sign-up requirements) are set by Render and Neon and **change over time**. Check their pricing pages before you start. If either service asks you to pick a paid plan or enter a card to continue, **stop** â€” this guide does not need one.
> - The author has **not deployed this** on Render or Neon. Everything marked **NOT VERIFIED** below can only be confirmed by you after deploying. The verification report in `DEPLOYMENT_VERIFICATION_REPORT.md` lists exactly what was and was not tested.

## What you need

- A GitHub account that owns your NEXORA repository.
- **Git for Windows** (https://git-scm.com/download/win â€” accept the defaults).
- A free **Neon** account (https://neon.com) and a free **Render** account (https://render.com). You can sign in to both with GitHub.
- Windows PowerShell (press **Start**, type `Terminal`, press Enter). No Python or Node.js is needed on your PC for deployment.

---

## Step 1 â€” Publish the updated code to GitHub

Do this once. The commands never force-push.

```powershell
cd C:\path\to\your\NEXORA-AI        # the folder where you cloned your repository
git status                           # should say "nothing to commit, working tree clean"
git checkout main
git pull origin main
git checkout -b public-deployment
```

Now unzip `NEXORA-AI-PUBLIC-DEPLOYMENT-FINAL.zip` **over** that folder (right-click the ZIP â†’ *Extract Allâ€¦* â†’ choose the same folder â†’ *Replace files* if asked). Then:

```powershell
git status                           # review the list of changed and new files
git add -A
git commit -m "Prepare NEXORA AI for Render Free + Neon Free deployment"
git push -u origin public-deployment
```

Open your repository on GitHub, click **Compare & pull request**, review, and **Merge**. Render will deploy from `main`.

Check that none of these appear in `git status` before committing: `.env`, `*.db`, `workspace/`, `data/`, `node_modules/`, `frontend/dist/`. They are ignored on purpose. If you ever see a password or key in a file, do **not** commit it.

## Step 2 â€” Create your secrets (on your PC, never in GitHub)

Generate two values in PowerShell. Copy each into a private note (a password manager is best). **Never paste them into GitHub, chat, or screenshots.**

**A. The server secret key** (encrypts any API key you save later; 44 characters):

```powershell
$b = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); [Convert]::ToBase64String($b).Replace('+','-').Replace('/','_')
```

**B. Your administrator password** (24 characters):

```powershell
$b = New-Object byte[] 18; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); [Convert]::ToBase64String($b).Replace('+','A').Replace('/','B')
```

Also choose an **admin username**: 3â€“32 letters, digits, `.`, `_` or `-` (for example `owner`).

> Keep the secret key forever. If you lose or change it, API keys saved in the app can no longer be decrypted (you would simply re-enter them). Passwords are not affected.

## Step 3 â€” Create the free Neon database

1. Sign in at https://neon.com and create a **Project**. Pick a name (for example `nexora`), keep the default Postgres version, and choose a region near you (AWS Singapore for India, if offered).
2. Open the project's **Connect** (connection details) panel. Choose the **direct** connection (turn *Connection pooling* **off**; the host should **not** contain `-pooler`). Neon's labels change, so look for the toggle or dropdown.
3. Copy the **connection string**. It looks like
   `postgresql://USER:PASSWORD@ep-something.region.aws.neon.tech/neondb?sslmode=require`
   Treat it as a password. NEXORA converts the `postgresql://` start automatically; paste it exactly as Neon gives it.
4. Do not create tables. NEXORA creates and upgrades them itself on first start (Alembic migrations, revision 0006).

Neon facts (from Neon's own pages, November 2026 â€” **check your plan page, numbers change**): the free plan lists about 1 GB of storage and 100 compute-hours per month per project, and compute **suspends after 5 minutes without queries** (cannot be turned off). NEXORA is set up so it does not keep the database awake while nobody uses the site (see *Idle behaviour* below).

Optional: Neon supports the `pgvector` extension, which NEXORA uses for faster memory search. If it is unavailable, NEXORA falls back to a slower built-in method automatically. **NOT VERIFIED on Neon.**

## Step 4 â€” Create the Render web service

1. Sign in at https://render.com â†’ **New +** â†’ **Web Service** â†’ connect GitHub â†’ choose your NEXORA repository.
2. Fill in exactly:

| Field | Value |
|---|---|
| Name | `nexora-ai` (this becomes `https://nexora-ai.onrender.com`; pick another name if taken) |
| Region | Closest to your Neon region (for example Singapore) |
| Branch | `main` |
| Runtime / Language | **Python 3** |
| Build Command | `bash render-build.sh` |
| Start Command | `python -m nexora` |
| Instance Type | **Free** â€” do not choose any other |

3. Open **Advanced** â†’ set **Health Check Path** to `/api/health`.
4. Under **Environment Variables**, add the following. Values marked **secret** come from Steps 2â€“3.

| Key | Value |
|---|---|
| `PYTHON_VERSION` | `3.12.3` |
| `NEXORA_ENV` | `production` |
| `NEXORA_DATABASE_URL` | the Neon connection string (**secret**) |
| `NEXORA_SECRET_KEY` | the 44-character key from Step 2A (**secret**) |
| `NEXORA_ADMIN_USERNAME` | your admin username |
| `NEXORA_ADMIN_PASSWORD` | the password from Step 2B (**secret**) |
| `NEXORA_ALLOW_REGISTRATION` | `false` |
| `NEXORA_CLIENT_IP_HEADER` | `cf-connecting-ip` |
| `NEXORA_HSTS` | `true` |
| `NEXORA_IDLE_DB_SLEEP_SECONDS` | `180` |
| `NEXORA_SANDBOX` | `none` |
| `NEXORA_WORKSPACE` | `/tmp/nexora/workspace` |
| `NEXORA_BACKUP_DIR` | `/tmp/nexora/backups` |
| `NEXORA_BACKUP_MAX_MB` | `100` |
| `NEXORA_TASK_WORKERS` | `2` |
| `NEXORA_ENABLE_EXTERNAL` | `false` (change later only if you add a cloud AI provider) |

5. Click **Create Web Service**. (The repository also contains `render.yaml`, which lists the same settings for Render's *Blueprint* feature. It was not validated against Render, so the manual steps above are the supported path.)

You will **not** need any other Render product. Do **not** add a Render PostgreSQL database or a disk â€” both are paid or time-limited.

## Step 5 â€” First deploy

Open the **Logs** tab. A good build prints, in order: `==> Python: Python 3.12.3`, pip installing requirements, `==> Installing Node 22 from PyPI` (or `Using system Node`), the Vite build, then `==> Frontend built`. The build took about 30 seconds on a fast computer in testing; expect a few minutes on Render. Then the service starts and Render marks it **Live**.

If the logs say `Refusing to start in NEXORA_ENV=production:` it lists exactly which variable is missing or invalid â€” fix it under **Environment** and Render redeploys.

## Step 6 â€” Check it works

1. Open `https://YOUR-NAME.onrender.com/api/health`. You should see `{"status":"ok","version":"0.7.0"}`. (The first request after sleep can take about a minute.)
2. Open `https://YOUR-NAME.onrender.com/`, sign in with your admin username and password.
3. You should see a **â€œTemporary file storageâ€** notice â€” that is expected and honest.
4. Open the **Account** page and use the **Change password** card to set a new strong password.
5. Open the **Providers** page: Ollama will show *unreachable* (normal â€” see limits). With no cloud provider configured, chat answers with a notice that no model is connected; built-in tools (`calc 12*(3+4)`, notes, time) still work.

## First login, admin account and migrations

- **Admin bootstrap:** on startup, if **no account exists**, NEXORA creates your administrator from `NEXORA_ADMIN_USERNAME` / `NEXORA_ADMIN_PASSWORD`. It never overwrites or resets an existing account, so changing the variable later does nothing.
- After your first login you can **delete `NEXORA_ADMIN_PASSWORD`** from Render (the account already exists). Keep `NEXORA_ADMIN_USERNAME` if you like.
- Without these variables, production **refuses** to let the first visitor register (otherwise a stranger could become administrator).
- **Migrations** run automatically at every start and only apply what is missing. The database check at start retries for up to about two minutes while Neon wakes up. A successful sign-in proves the tables exist (login reads the users table). You can also run them by hand from your PC (needs Python 3.12 and the repository):
  ```powershell
  $env:NEXORA_DATABASE_URL = "PASTE-NEON-STRING-HERE"
  python -m alembic upgrade head
  Remove-Item Env:NEXORA_DATABASE_URL
  ```
- **Adding other people:** registration is closed on purpose. To let a friend register, set `NEXORA_ALLOW_REGISTRATION` to `true`, wait for the redeploy, let them register, then set it back to `false`. While it is `true`, **anyone on the internet** can create an account and use your server's CPU and (if enabled) your cloud AI quota.

## Optional: a free cloud AI model

Without this, chat has no language model on Render (your laptop's Ollama cannot be reached from the internet). NEXORA can use any **OpenAI-compatible** provider. Several companies have offered free tiers; their terms change, they may require sign-up details, and the author did **not** verify that any is free today. Check the provider's own pricing page, and stop if it asks for payment you do not want to make.

Add these in Render â†’ Environment:

| Key | Value |
|---|---|
| `NEXORA_ENABLE_EXTERNAL` | `true` |
| `NEXORA_EXTERNAL_URL` | the provider's base URL (see below) |
| `NEXORA_EXTERNAL_KEY` | your API key (**secret**) |
| `NEXORA_EXTERNAL_MODEL` | a model name copied from the provider's own list |
| `NEXORA_DEFAULT_PROVIDER` | `external` (makes chat and agents use it; leave `auto` to keep it off) |

Base URLs reported by third-party guides (confirm in the provider's docs): Groq `https://api.groq.com/openai/v1`, Google Gemini `https://generativelanguage.googleapis.com/v1beta/openai/`, OpenRouter `https://openrouter.ai/api/v1`.

The key stays on the server: it is never sent to the browser. Everyone who can sign in uses **your** quota, so keep registration closed. If the provider rate-limits you, chat shows a clear *failed* message with the provider's HTTP status instead of inventing an answer.

---

## Limits on Render Free

| Feature | Status on Render Free |
|---|---|
| Local **Ollama** | **Not available.** Render cannot reach your Windows laptop. Ollama stays optional for local installs. |
| **Code sandbox** (Coding Studio run/tests, autonomous builds) | **Not available.** It needs `bubblewrap`, which Render's runtime does not provide; code execution stays disabled (never unrestricted). |
| **Uploaded document originals**, Coding Studio and Website Builder projects, Data Intelligence files, **backup ZIPs** | Stored on the ephemeral disk â†’ **lost on restart, redeploy and sleep.** Extracted document text, chats, memory and accounts persist in PostgreSQL. |
| **Backups** | Created on the ephemeral disk; **download the ZIP immediately** to keep it. Any backups left on the server are lost with the disk. |
| **Background tasks / schedules** | Run only while the service is awake. Nothing runs while it sleeps; how overdue schedules catch up after waking has not been tested here. Tasks interrupted by a restart are resumed from their saved checkpoint when the service starts again. |
| **Sleep** | After 15 minutes without requests. First visit afterwards â‰ˆ 1 minute. |
| **Memory (512 MB)** | Measured **locally** at about 90 MB idle and 110 MB after chat and file-upload activity (not measured on Render). Large PDFs/OCR/data analysis, many parallel research jobs or big backups could exceed 512 MB; if Render logs show *out of memory*, reduce usage. |
| **Research Engine** | Uses keyless DuckDuckGo HTML search. Render's shared IP addresses may be rate-limited or blocked by search sites. **NOT VERIFIED.** |
| **Semantic memory** | Needs an embedding model (Ollama) â†’ uses the labelled lexical fallback on Render. |
| **OCR** | Needs Tesseract, which is not installed on Render â†’ image/scanned-PDF OCR unavailable. |
| **Rate limits** | Held in memory; reset on restart. Fine for one instance. |
| **Uptime pingers** | **Not recommended.** Keeping the site awake 24/7 would also keep Neon's compute busy and can use up its free monthly hours. |

### Idle behaviour (why Neon can sleep)

NEXORA's scheduler normally checks the database every second. In production `NEXORA_IDLE_DB_SLEEP_SECONDS=180` pauses those checks when nobody has used the signed-in app for 3 minutes and nothing is running, so Neon can suspend. `/api/health` never touches the database, so Render's health check does not wake it. Whether Neon actually suspends and how many hours you use must be checked in the **Neon console** (NOT VERIFIED).

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Build fails with `render-build.sh: No such file` | The file was not committed. Run `git ls-files render-build.sh` â€” it must print the name. |
| Build fails at `npm ci` or Vite | Open the log. Retry with **Manual Deploy â†’ Clear build cache & deploy**. If memory ran out during the build, tell me the log lines; the build cap is 450 MB. |
| Log: `Refusing to start â€¦ NEXORA_SECRET_KEY` | Add or fix the variable (44 characters, from Step 2A). |
| Log: `database unreachable after 8 attempts` | Wrong or incomplete connection string, or Neon quota/project suspended. Open Neon â†’ check the project is active and copy the string again. Never share the string. |
| Site says "Not Found" or shows an old page | Wait for the deploy to be **Live**; hard-refresh (Ctrl+F5). |
| `registration is disabled` / `no administrator exists yet` | Closed on purpose. Set `NEXORA_ADMIN_USERNAME` and `NEXORA_ADMIN_PASSWORD`, then redeploy (only works while there are no accounts). |
| Cannot log in as admin after the first deploy | The account is created only when the user table is empty. If you registered earlier, use that account; otherwise create a fresh Neon database (or ask me for the safe reset steps). |
| `Too many requests` (429) | Rate limit; wait a minute. If everyone shares one limit, check `NEXORA_CLIENT_IP_HEADER=cf-connecting-ip`, then compare the address NEXORA records for your sessions (it should be your real address, not a Render/Cloudflare one). **NOT VERIFIED on Render.** |
| Chat says no model is connected | Normal until you configure a cloud provider (above). |
| Chat shows `external failed: HTTP 401/429` | Wrong key (401) or provider rate limit (429). |
| Uploaded file/project disappeared | The disk is ephemeral (see limits). |
| Saved provider key stopped working | `NEXORA_SECRET_KEY` changed. Re-enter the key in Settings. |
| Very slow first page | Sleep wake-up (â‰ˆ1 min) plus Neon wake-up (a few seconds). |
| Neon says quota exceeded | Free compute hours or storage used up; compute stays off until the allowance resets or you delete data. Do not upgrade if you want â‚¹0. |

## Rollback

- **Code:** in Render open the service â†’ **Events** (deploy history). Render's dashboard offers a **Rollback** on earlier successful deploys (availability on your plan: check the dashboard). The dependable alternative is Git: `git revert <commit>` then `git push origin main`, which redeploys the older behaviour.
- **Settings:** an environment-variable change is undone by editing it back; Render redeploys.
- **Database:** migrations only add tables/columns. Do not run `alembic downgrade` on production data. Before risky changes, sign in as admin and download a backup ZIP (Backups page) to your PC. Neon also has its own history/restore feature; its availability and window on the free plan must be checked in the Neon console (**NOT VERIFIED**).
- **Panic button:** to take the site offline immediately, Render â†’ service â†’ **Settings â†’ Suspend Service**. Your data in Neon stays.

## Never spend money by accident

Do **not** click *Upgrade*, add a persistent disk, create a Render database, or choose Starter/Standard. Free Render web services and Neon Free have no pay-as-you-go step in this guide. Review both dashboards' billing pages after deploying.

## Keeping it secure

- Keep `NEXORA_ALLOW_REGISTRATION=false` unless you are inviting someone.
- Never put keys in GitHub. `.env` files are ignored by Git on purpose.
- Rotate anything that leaked: change the admin password in the app; replace the Neon password in Neon (then update `NEXORA_DATABASE_URL` in Render); delete and recreate any provider key at the provider.
- See `SECURITY.md` for the full list of protections and the known limits of this deployment.
