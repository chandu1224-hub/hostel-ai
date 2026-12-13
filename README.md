# PG Manager AI — Telegram bot for PG owners

An AI assistant that tracks **beds, tenants, rent, advances and vacating dates**
for a paying-guest (PG) hostel. Talk to it by **text or voice**, and it answers in
the **same language** (English / தமிழ் / हिंदी and more).

Built to start on **Telegram**, with the data layer kept separate so the same
backend can be connected to **WhatsApp** later.

---

## What it does

| Capability | Example |
|---|---|
| Bed availability | "How many beds are vacant?" · "எத்தனை படுக்கைகள் காலி?" |
| Vacant / occupied list | "Which beds are free?" |
| Tenant directory | "Show all tenants" |
| Tenant details | "Tell me about Ravi" |
| Add tenant | "Add tenant Ravi, bed R1-B1, rent 6000" |
| Edit tenant | "Change Ravi's phone to 98765..." |
| Move / assign bed | "Move Ravi to R2-B3" |
| Rent tracking | "Who hasn't paid rent?" · "Mark Ravi's rent paid" |
| Advance status | `paid` / `pending` / `partial` per tenant |
| Vacating dates | "Who is vacating this month?" |
| Voice notes | Send a voice message → answer text **and** voice |
| Output formats | "…as a text", "…as a table", "…as a PDF" — in English/Tamil/Hindi |
| Photo of register | Send a photo of your book → OCR → confirm → sheet updated (voice ack) |

---

## 1. One-time setup

### a) Create the Telegram bot
1. Open Telegram → search **@BotFather**
2. Send `/newbot`
3. Pick a name (e.g. `PG Manager AI`) and a username ending in `bot`
4. Copy the **token** (looks like `123456:AAH...`)

### b) Get free AI keys (no card required)
- **Groq** — https://console.groq.com/keys
  - Powers voice transcription (`whisper-large-v3-turbo`) **and** the chat model.
  - This is the recommended single key to start.
- **Gemini** (optional second brain) — https://aistudio.google.com/apikey

### c) Fill in `.env`
```
TELEGRAM_BOT_TOKEN=123456:AAH...
GROQ_API_KEY=gsk_...
GEMINI_API_KEY=...
```

### d) Run
Double-click **`run.bat`** (creates a virtualenv, installs packages, starts the bot).

Or manually:
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python seed.py      # optional demo data
python bot.py
```

Then message your bot on Telegram and send `/start`.

### Reset demo data (start with your real tenants)
Stop the bot, then run:
```powershell
.venv\Scripts\python.exe reset.py
```
Type `DELETE` to confirm. It clears beds, tenants and payments.

---

## 2. Commands

| Command | Purpose |
|---|---|
| `/start` / `/help` | Welcome + examples |
| `/stats` | Beds, tenants, overdue rent, upcoming vacating |
| `/beds` | Every bed with status + occupant |
| `/tenants` | Active tenants, bed, rent, next due |
| `/rent` | Overdue rent list |
| `/vacating` | Vacating dates in the next 60 days |
| `/add Name \| phone \| workplace \| bed \| rent \| advance \| join_date` | Add tenant |
| `/paid Ravi` or `/paid Ravi 6000` | Record a rent payment |
| `/vacate Ravi [YYYY-MM-DD]` | Tenant left → free the bed |
| `/backup` | Download every bed, tenant and payment as a JSON file |

Natural language works too — with an LLM key the bot understands free-form
requests, makes the changes, and confirms them.

---

## 3. Data model (`db.py`)

```
beds(id, label, room, rent, status)
tenants(id, name, phone, emergency_contact, workplace, work_location,
        location, agreed_days, rent_amount, advance_amount, advance_status,
        join_date, vacating_date, bed_id, status, notes)
payments(id, tenant_id, amount, month, paid_on)
```

- `agreed_days` = rent cycle in days (default 30)
- Next rent due = `join_date + agreed_days × payments recorded`
- A bed is **occupied** iff an active tenant points at it

Everything is stored either in `hostel.db` (SQLite, on your PC) or in Postgres
(when `DB_URL` is set) — the same code runs against both.

---

## 4. How the AI works

```
Text  ─┐
       ├─> language detect ─> LLM agent (tools) ─> SQLite
Voice ─┘        │                    │
                │                    └─> reply in user's language
                └─> Groq Whisper (STT)
                                       └─> gTTS voice note (TTS)
```

- **STT**: Groq `whisper-large-v3-turbo` (free tier), optional local
  `faster-whisper` fallback.
- **Brain**: Gemini or Groq with **function calling** — the model can only touch
  data through the 11 defined tools, never free-form SQL.
- **No-key mode**: a rule-based engine answers the common questions
  (vacancy, tenants, rent, vacating) using the same database.
- **TTS**: Google gTTS — replies as an audio message in the detected language.

### Output formats
Ask for the answer `as text`, `as a table` or `as a PDF` (works in English, Tamil,
Hindi — e.g. “காலி படுக்கைகளை அட்டவணையாக அனுப்பு”, “बेड पीडीएफ में भेजो”).
Text/table requests never trigger a voice reply. PDFs are built with `fpdf2` and
bundled Noto fonts (`fonts/`) so Tamil/Hindi render correctly.

### Photo of the register
Send a photo of the handwritten/printed register page (with or without a caption). The
bot reads it with Groq's multimodal model, lists what it found, and asks for a voice
confirmation ("I read 3 entries: Ravi R1-B1, Priya R2-B1… Add/update them?"). Say
**yes** and it writes the rows to the database, in the language you have been using.

### Write safety
Every data-changing tool first returns `confirmation_required`. The bot asks a short
yes/no question and only applies the change after you confirm — this stops a noisy
voice note from creating or renaming tenants by mistake.

---

## 6. Run it in the cloud (free, no card)

So the bot keeps working when your PC is off — or gone — deploy it to **Render**
(code) and **Neon** (Postgres). Full click-by-click guide: **[DEPLOY.md](DEPLOY.md)**.

```powershell
# 1. point at the cloud database and copy your data up
$env:DB_URL = "postgresql://..."
.venv\Scripts\python.exe migrate.py

# 2. Render reads render.yaml, builds the Dockerfile and runs bot.py
# 3. keep it awake with a free 5-minute ping (cron-job.org or the bundled workflow)
```

After that: GitHub holds the code, Neon holds the data, Render runs the bot, and
your PC is optional. Never run the local copy and the cloud copy at the same time
(one Telegram bot can only have one poller).

---

## 7. Moving to WhatsApp later

The Telegram handlers are the only Telegram-specific code. The reusable core is:

```
db.py · nlp.py · tools.py · llm.py · voice.py
```

For WhatsApp, add a webhook (Meta Cloud API / Twilio) that turns an incoming
message into `(text, lang)` and calls the same `_process()` pipeline, then sends
the reply back. `db.py` needs one extra column (`owner_id`) when you support
multiple PG owners.

---

## 8. Notes for production

- Keep `OWNER_CHAT_ID` set so only you can use the bot.
- Back up with `/backup` now and then; in the cloud, Neon also keeps a history
  window for point-in-time restore.
- Free tiers have daily limits — for commercial use, upgrade Groq/Gemini or
  self-host a model.
- To turn text replies into true Telegram *voice notes* (instead of audio files),
  install **FFmpeg** and convert mp3 → ogg/opus before `sendVoice`.


## AI-generated companion visuals (optional)

Normal text and voice conversation answers may be followed by a separately generated AI illustration. Existing text, voice, GIF, response cards, and dashboard behavior remains intact. Telegram buttons allow regenerating the image or exploring the idea in chat. Image-generation errors are non-blocking.

Enable by setting CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN in deployment environment. The token should have Workers AI: Run permission. Blank settings disable the feature. Cloudflare Workers AI free plan has a shared daily neuron allocation; quota/rate-limit failures cause visuals to skip until available, with no paid-provider fallback. See https://developers.cloudflare.com/workers-ai/platform/pricing/.

The response text is used to generate the image prompt. Common phone numbers, email addresses, currency amounts and long digit sequences are scrubbed, but this is not complete anonymization.
