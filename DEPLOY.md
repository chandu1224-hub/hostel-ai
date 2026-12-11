# Put the bot in the cloud (free, no credit card)

After this, the bot runs on Render, the data lives in Neon Postgres, and your
PC can be switched off — or even wiped — without affecting the bot.

```
Telegram  ->  Render (runs bot.py 24/7)  ->  Neon (Postgres database)
                     ^
        cron-job.org pings it every 5 min so Render never sleeps
```

| Thing | Where it lives after this | What happens if you delete your PC folder |
|---|---|---|
| Code | GitHub (`chandu1224-hub/hostel-ai`) + Render | Nothing — Render builds from GitHub |
| Data | Neon Postgres | Nothing — it is not on your PC |
| Secrets | Render environment variables | Nothing |
| Local `hostel.db` | still there, now just a spare copy | Nothing |

---

## Step 1 — Create the free database (Neon)

1. Open <https://neon.com> → **Sign up** with GitHub (`chandu1224-hub`). No card.
2. **Create project**:
   - Name: `hostel-ai`
   - Postgres version: 16
   - Region: **AWS ap-southeast-1 (Singapore)** — closest to Chennai
3. On the project dashboard press **Connect** and copy the connection string.
   It looks like:
   ```
   postgresql://neondb_owner:xxxx@ep-cool-name-123456.ap-southeast-1.aws.neon.tech/neondb?sslmode=require
   ```
   Keep it secret — it is the key to your data.

## Step 2 — Copy your current data into Neon

In this folder on your PC:

```powershell
$env:DB_URL = "paste the connection string here"
.\.venv\Scripts\python.exe migrate.py
```

Expected output:

```
✅ Copied 24 rows to the cloud database.
```

Run it again any time you want to push your local data up to the cloud.

## Step 3 — Deploy on Render

1. Open <https://render.com> → **Get Started** → sign in with GitHub. No card.
2. **New +** → **Blueprint**.
3. Choose the repository **hostel-ai** (it is private, so allow Render access).
   Render reads `render.yaml` automatically.
4. It asks for three secret values:
   | Key | Value |
   |---|---|
   | `TELEGRAM_BOT_TOKEN` | the token from `.env` |
   | `GROQ_API_KEY` | the Groq key from `.env` |
   | `DB_URL` | the Neon connection string from Step 1 |
5. Press **Apply** / **Create**. First build takes ~3–5 minutes.
6. When it says **Live**, copy the URL, e.g.
   `https://hostel-ai-abcd.onrender.com`. Opening it must show
   `PG Manager AI is running`.

## Step 4 — Keep it awake

Render's free web service sleeps after 15 minutes without visitors, and a
sleeping bot cannot answer you. Two free ways to stop that:

**Option A — cron-job.org (recommended, checks every 5 min)**
1. <https://cron-job.org> → sign up free.
2. **Create cronjob** → URL = your Render URL → schedule **every 5 minutes**.
3. Save. Test run should return `200`.

**Option B — GitHub Actions (no extra account, every 10 min)**
1. GitHub → repo → **Settings → Secrets and variables → Actions → Variables**.
2. **New repository variable**: name `BOT_URL`, value = your Render URL.
3. The workflow `.github/workflows/keepalive.yml` pings it automatically.

## Step 5 — Switch over

**Only one copy of a Telegram bot can receive messages.** Stop the PC copy
before relying on the cloud one:

- Press `Ctrl+C` in the window running `bot.py`, and do not launch `run.bat`.
- Leave the cloud service running.

Now send the bot a message. It answers with your PC switched off.

## Step 6 — Check the data came across

Send: `/stats` and "how many beds are vacant". The numbers must match what your
PC showed. If they do not match, re-run Step 2.

---

## Everyday facts

| Situation | What happens |
|---|---|
| PC switched off / unplugged | Bot keeps answering |
| You delete your PC folder | Bot unaffected (code on GitHub, data on Neon) |
| You change code and `git push` | Render redeploys automatically in ~2 min |
| Want a copy of the data | Send `/backup` in chat — get a JSON file |
| Bot silent | Render dashboard → `hostel-ai` → **Logs** |
| Need to edit data by hand | Neon dashboard → **SQL Editor** (stop the bot first) |

### Free limits
- **Render**: 750 running hours/month (one always-on service ≈ 730 h), 512 MB RAM.
- **Neon**: 0.5 GB storage, compute sleeps when idle and wakes on your message.
- **Groq**: free tier quota for text, voice transcription and photo reading.

### Security
- `TELEGRAM_BOT_TOKEN` and `GROQ_API_KEY` live only in Render's environment
  variables (and your local `.env`). They are not in GitHub.
- `OWNER_CHAT_ID` is set, so only your Telegram account can talk to the bot.

### Using the local copy again
Unplugging the cloud is fine: run `run.bat` on the PC and it uses `hostel.db`
again. Just never run both at the same time — Telegram delivers each message to
whichever copy asks first.
