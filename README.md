# EchoLens: Multimodal AI Assistant

**See it. Hear it. Understand it, in any language.**

EchoLens turns recordings, videos, documents and screenshots into text you can search, translate and ask questions about. Every answer points to the exact second of audio or page of a document it came from, and can be read aloud in your language.

It runs entirely on free tiers (Gemini, Groq, Neon, Supabase, Vercel).

**Capture → Understand → Translate → Ask → Study → Share**

---

## Contents

- [What it does, in 30 seconds](#what-it-does-in-30-seconds)
- [Features](#features)
- [How it works (flowcharts)](#how-it-works)
- [Tech stack](#tech-stack)
- [Project structure](#project-structure)
- [Run it on your computer](#run-it-on-your-computer)
- [Deploy it for free](#deploy-it-for-free)
- [Settings](#settings)
- [Tests and backups](#tests-and-backups)
- [When something goes wrong](#when-something-goes-wrong)
- [Responsible use](#responsible-use)

---

## What it does, in 30 seconds

1. **Add content:** upload a meeting recording, a lecture video, a PDF or a screenshot, or record your microphone or a browser tab.
2. **Get the text:** speech becomes a transcript with timestamps; documents and images become readable text.
3. **Translate:** read it in another language, side by side with the original.
4. **Ask:** ask a question and get an answer with clickable sources. Click a source to hear that exact moment.
5. **Study:** turn your content into flashcards and a quiz.
6. **Listen, export and share:** hear answers spoken aloud, download everything as a Word or text file, or send a read-only link.

A friendly 3D assistant called **Echo** guides you through it. It waves hello, covers its eyes while you type your password, thinks while the AI works and cheers when your results are ready.

---

## Features

### Capture
| Feature | Details |
|---|---|
| Upload files | Audio (MP3, WAV, M4A, OGG, WEBM, FLAC, AAC, OPUS), video (MP4, MOV, MKV, AVI), documents (PDF, DOCX, TXT, MD, CSV), images (PNG, JPG, WEBP) |
| Drag and drop | Several files at once, with a progress bar for each upload |
| Smaller uploads | Large audio and video files are shrunk to a small MP3 in your browser before uploading, so uploads are faster and use less storage |
| Record microphone | Asks for consent before every recording |
| Record a browser tab | Captures the sound of a meeting, lecture or video playing in a tab |
| Live captions | Optional: see the words appear every 15 seconds while you record |
| Screenshot | Captures a screen, window or tab and reads its text |
| Paste text | Type or paste notes directly |

### Understand
| Feature | Details |
|---|---|
| Transcription | Speech to text with timestamps (Groq Whisper); long recordings are split into parts automatically |
| Read images | Text and a short description from screenshots and photos (OCR) |
| Read documents | PDF text with page numbers; scanned PDFs are read with AI vision; Word files supported |
| Language detection | Detects the language of each file; you can correct it |
| Edit transcript | Fix any line by hand |
| Click to play | Click a timestamp to hear that moment in the built-in player |
| Speaker labels | **Guess speakers** labels each line with who is talking (a best guess from the words, which you can clear) |

### Translate
| Feature | Details |
|---|---|
| 18 languages | English, Hindi, French, Spanish, German, Arabic, Chinese, Japanese and more |
| Side by side | Original and translation shown next to each other; the original is never changed |
| Translate answers | Any AI answer can be translated with one click |

### Ask
| Feature | Details |
|---|---|
| Smart search | Combines meaning search with keyword search (hybrid ranking), so both exact words and related ideas are found |
| Ask across all sessions | Switch from **This session** to **All sessions** to search everything you have saved |
| Summary | Key points and action items in your chosen language |
| Find questions | Lists the questions that were asked in the recording or document |
| Cited answers | Every answer shows clickable sources such as `meeting.mp3 @ 12:04` or `handbook.pdf p. 3` |
| Two answer modes | **Source only** (strictly from your content) or **Source + general knowledge** (general knowledge shown in a separate, labelled box) |
| Honest when unsure | Says "Not found in your content" instead of inventing an answer |

### Study
| Feature | Details |
|---|---|
| Flashcards | 10 flip cards made from your content, with shuffle |
| Quiz | 6 multiple-choice questions with a score and an explanation for each answer |
| Any language | Cards and quiz can be made in any of the 18 languages |

### Listen and export
| Feature | Details |
|---|---|
| Spoken answers | Natural AI voices (Gemini, or ElevenLabs if you add a key), saved as MP3 |
| Browser voice | A free backup voice that always works |
| Download audio | Download any generated answer as an MP3 |
| Export | Word (.docx) or plain text with transcript, translation, summary and Q&A, including speaker labels |
| Share link | A read-only link to a session's transcript, summary, answers and study cards. Turn it off any time |
| Install as an app | Install EchoLens on your phone or computer from the **Install app** button (a PWA) |

### Experience and reliability
| Feature | Details |
|---|---|
| Echo, the 3D assistant | Follows your cursor, reacts to what the app is doing, gives tips for each step |
| Smooth design | Light theme, animated pages and tabs, works on phones |
| Session history | Every session is saved; rename or delete it any time |
| Clear warnings | If an AI service fails, a message says what happened and what to do |
| Backup AI providers | If Gemini fails, the app switches to Groq, then to OpenRouter's free models if you add a key |
| Saved results reused | Asking the same question again, or summarizing unchanged content, reuses the saved result and uses no AI request |
| Automatic retry | If a job stops because of a temporary error (busy service, timeout), it tries again by itself after a minute, up to 2 times |
| Live status | A status pill in the header shows whether every service is working |
| Password protection | One app password keeps strangers from using your API keys |
| Daily usage limit | Caps AI requests per day to protect free quotas; today's usage is shown in the footer |
| Per-visitor limit | Each visitor can make at most 60 AI requests per hour, so one person cannot use up the whole day's quota |
| Weekly database backup | A GitHub Action saves an encrypted copy of the database every Sunday |
| Tested on every push | A GitHub Action runs the backend tests and builds the frontend |
| Automatic clean-up | Sessions older than 30 days are deleted by a daily job, which also keeps the free database and storage from going to sleep |

---

## How it works

### 1. What the user does

```mermaid
flowchart LR
    A([Open EchoLens]) --> B[Log in with the app password]
    B --> C[Start a session]
    C --> D[Add content<br/>upload, record, screenshot or text]
    D --> E[Transcript<br/>read, edit, translate]
    E --> F[Ask AI<br/>search, summarize, ask questions]
    F --> ST[Study<br/>flashcards and quiz]
    ST --> G[Listen<br/>spoken answer in any language]
    G --> H([Export or share<br/>Word, text or read-only link])
```

### 2. What happens behind the scenes

```mermaid
flowchart TD
    U[User adds a file] --> C[Shrink audio to MP3<br/>in the browser]
    C --> S[(File storage<br/>Supabase)]
    S --> K{What kind of file?}

    K -->|Audio or video| A1[Convert to small MP3<br/>ffmpeg]
    A1 --> A2[Speech to text with timestamps<br/>Groq Whisper]
    K -->|PDF or Word| D1[Extract text with page numbers]
    D1 -.->|scanned PDF| D2[Read pages with AI vision<br/>Gemini]
    K -->|Image| I1[Read text from image<br/>Gemini]
    K -->|Text| T1[Use as it is]

    A2 --> P[Split into short pieces]
    D1 --> P
    D2 --> P
    I1 --> P
    T1 --> P

    P --> E[Turn each piece into a search vector<br/>Gemini embeddings]
    E --> DB[(Database<br/>Neon Postgres + pgvector)]

    Q[User asks a question] --> R[Find the most relevant pieces<br/>vector + keyword search]
    DB --> R
    R --> L[Write an answer using only those pieces<br/>Gemini, backup: Groq, then OpenRouter]
    L --> ANS[Answer with clickable citations]
    ANS --> TR[Translate<br/>optional]
    ANS --> V[Speak it aloud<br/>Gemini or ElevenLabs voice]
```

### 3. How the parts connect

```mermaid
flowchart LR
    B[Browser<br/>React app + 3D Echo] <-->|HTTPS| API[FastAPI backend<br/>Vercel serverless]
    B -->|large files go directly| ST[(Supabase Storage)]
    API <--> ST
    API <--> DB[(Neon Postgres<br/>+ pgvector)]
    API --> G[Gemini<br/>answers, translation, reading images, voice]
    API --> GR[Groq<br/>speech to text, backup answers]
    API -.-> OR[OpenRouter<br/>optional second backup]
    API -.-> EL[ElevenLabs<br/>optional voice]
    CRON[Daily Vercel job] --> API
    UR[UptimeRobot<br/>optional] -->|/api/ping| API
    GH[GitHub Actions<br/>tests, weekly backup] -.-> DB
```

---

## Tech stack

| Layer | Technology | Why |
|---|---|---|
| Frontend | React 18, Vite | Fast, simple single-page app |
| Animation and 3D | Framer Motion, three.js (React Three Fiber), Lucide icons | Smooth motion and the 3D Echo assistant |
| Backend | Python, FastAPI | Simple, fast API |
| Database | Neon Postgres with pgvector | Stores text, answers and search vectors |
| File storage | Supabase Storage | Keeps uploaded files and generated audio |
| AI: answers, translation, vision, voice | Google Gemini (free tier) | One key for most AI tasks |
| AI: speech to text | Groq Whisper (free tier) | Very fast transcription with timestamps |
| AI: second backup (optional) | OpenRouter free models | Answers still work if Gemini and Groq both fail |
| AI: premium voice (optional) | ElevenLabs | More natural voices |
| Browser audio compression | Web Audio API and lamejs (in a Web Worker) | Shrinks recordings before upload |
| Hosting | Vercel (or Render with Docker) | Free deployment from GitHub |

---

## Project structure

```text
multimodal-ai-assistant/
├── app/                      Python backend
│   ├── main.py               API routes, login, daily job; serves the React app
│   ├── pipeline.py           file processing, translation, search, answers, export
│   ├── ai.py                 every AI call, with retries, backups and warnings
│   ├── usage.py              daily and per-visitor AI usage limits
│   ├── db.py                 database tables
│   ├── storage.py            local disk or Supabase Storage
│   └── config.py             reads settings from .env
├── frontend/                 React app
│   └── src/
│       ├── App.jsx           login, layout, welcome page, tabs
│       ├── components/       AddContent, Transcript, AskAI, Study, ExportPanel, Share,
│       │                     Player, Notices, Mascot, Chrome (header and footer), Brand
│       ├── media/            shrink audio to MP3 in the browser
│       ├── three/Robot3D.jsx the 3D Echo assistant
│       └── styles.css        the design
├── tests/                    backend tests (python tests/run_all.py)
├── .github/workflows/        tests on every push, weekly database backup
├── frontend/public/          app icons, manifest and service worker (install as an app)
├── api/index.py              Vercel entry point
├── vercel.json               Vercel build, routes and daily job
├── .env.example              every setting, explained
├── Dockerfile, render.yaml   for Render, Railway, Fly.io and similar
└── requirements.txt          Python packages
```

---

## Run it on your computer

**You need:** Python 3.12, Node.js 18 or newer, and the free keys below.

### Step 1: get the free keys (about 10 minutes)

| What | Where | Setting name |
|---|---|---|
| Gemini key | https://aistudio.google.com/apikey | `GEMINI_API_KEY` |
| Groq key | https://console.groq.com/keys | `GROQ_API_KEY` |
| Database | https://neon.tech → New project → copy the connection string | `DATABASE_URL` |
| File storage (needed to deploy) | https://supabase.com → New project → Project Settings → API keys | `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` |
| Voice (optional) | https://elevenlabs.io → Profile → API keys | `ELEVENLABS_API_KEY` |

> **Privacy note:** Google may use data sent to Gemini's free tier to improve its products. Use test files, not confidential recordings, while on the free tier.

### Step 2: install and start

```bash
cd multimodal-ai-assistant
copy .env.example .env          # Mac/Linux: cp .env.example .env, then fill in the keys

pip install -r requirements.txt
cd frontend && npm install && npm run build && cd ..

uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000. The database tables are created automatically.

**Working on the design?** Also run `npm run dev` inside `frontend/` and open http://localhost:5173. It reloads instantly as you edit.

---

## Deploy it for free

### On Vercel (recommended)

1. Push the project to GitHub. The `.env` file is never uploaded.
2. Go to https://vercel.com/new and import the repository. Leave the build settings as they are.
3. Under **Environment Variables**, add:

   | Name | Value |
   |---|---|
   | `GEMINI_API_KEY` | your Gemini key |
   | `GROQ_API_KEY` | your Groq key |
   | `DATABASE_URL` | Neon connection string (the **pooled** one) |
   | `STORAGE_BACKEND` | `supabase` |
   | `SUPABASE_URL` | for example `https://abcd.supabase.co` |
   | `SUPABASE_SERVICE_KEY` | Supabase **secret** key (`sb_secret_...`, not the publishable one) |
   | `APP_PASSWORD` | a password, **required**, or anyone with the link can use your keys |
   | `SECRET_KEY` | any long random text |
   | `CRON_SECRET` | any long random text (protects the daily job) |
   | `OPENROUTER_API_KEY` | optional: a free key from https://openrouter.ai/keys, used as a second AI backup |

4. Click **Deploy**. After changing a variable later, redeploy.

**How it fits Vercel's limits:** files go straight from the browser to Supabase, so the 4.5 MB request limit does not apply. Long jobs such as transcribing an hour of audio run in steps of about 4 minutes while the browser tab stays open, saving progress between steps.

### On Render (one server)

Go to https://render.com → **New +** → **Blueprint** → pick the repository, fill in the same keys, and click **Apply**. The same `Dockerfile` also works on Railway, Fly.io, Koyeb and Google Cloud Run.

### Free-tier limits to know

| Service | Limit |
|---|---|
| Supabase Storage | 1 GB in total, 50 MB per file (audio is stored compressed, about 22 MB per hour) |
| Supabase | Pauses after a week without activity (the daily job prevents this) |
| Neon | Sleeps when idle; the first request after a pause takes a few seconds |
| Gemini, Groq | Requests per minute and per day are limited; the app retries, switches provider and shows a clear message |
| Render | The free server sleeps after 15 minutes; the first visit afterwards takes up to a minute |

---

## Settings

All settings live in `.env` (locally) or in the Vercel project settings. The full list, with explanations, is in [.env.example](.env.example). The most useful ones:

| Setting | Default | What it does |
|---|---|---|
| `GEMINI_MODEL` | `gemini-3.5-flash` | Main model for answers |
| `GEMINI_MODEL_FAST` | `gemini-3.5-flash-lite` | Faster model for translation and small tasks |
| `GROQ_STT_MODEL` | `whisper-large-v3` | Speech-to-text model |
| `TTS_PROVIDER` | `gemini` | Voice to try first: `gemini` or `elevenlabs` |
| `MAX_UPLOAD_MB` | `200` (50 with Supabase) | Largest file you can upload |
| `DAILY_AI_LIMIT` | `500` | Most AI requests per day; `0` means no limit |
| `RETENTION_DAYS` | `30` | Delete sessions older than this; `0` keeps them forever |
| `HOURLY_LIMIT_PER_USER` | `60` | Most AI requests one visitor can make per hour; `0` means no limit |
| `AUTO_RETRY` | `2` | How many times a job retries itself after a temporary error; `0` turns it off |
| `OPENROUTER_API_KEY` | empty | Optional second backup AI (free models) |
| `OPENROUTER_MODEL` | empty | Leave empty to pick a free model automatically |

If a provider retires a model, the app picks a current one automatically and tells you which setting to update.

---

## When something goes wrong

The app never fails silently. Every problem appears as a plain message saying what happened and what to do.

| Problem | What you see | What the app does |
|---|---|---|
| Key missing or wrong | "API key not accepted. Check GEMINI_API_KEY" | Uses the other provider if it has a key |
| Model renamed or retired | "Model not found" with the new name to use | Switches to a current model automatically |
| Too many requests | "Wait a minute and press Retry" | Retries automatically first |
| Free quota used up | "Free quota used up" | Switches to the other provider |
| Gemini down | Warning: "Used Groq instead" | Answers still work |
| Groq down | Warning: "Used Gemini; timestamps approximate" | Transcription still works |
| Search vectors unavailable | Warning: "Using keyword search" | Search and answers still work |
| Part of a long file fails | "Part 3 of 6 could not be transcribed" | Keeps the rest, with a Retry button |
| Voice service fails | Warning, then a backup voice | **Browser voice** always works |
| Daily limit reached | "Daily usage limit reached" | AI features resume at midnight UTC |
| Hourly limit reached | "Hourly limit reached" | That visitor can continue next hour |
| Temporary error during a job | "Trying again automatically in 60 seconds" | Retries by itself up to 2 times |

Click the status pill in the header to see every service's status, and **Check again** to re-test them.

**Get an email when the site is down (free):** create a monitor at https://uptimerobot.com of type HTTP(s) for `https://YOUR-APP.vercel.app/api/ping`, every 5 minutes. It returns 200 when the app and database work, and 503 when the database is down. No password is needed for this address.

---

## Tests and backups

### Run the tests

The tests use a real Postgres with pgvector and fake AI replies, so they use no API quota.

```bash
pip install -r requirements.txt pillow   # pillow is only needed by the tests
# Either point the tests at an empty, throw-away database (it is wiped):
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres python tests/run_all.py
# or install pgserver (pip install pgserver) and the tests start their own database:
python tests/run_all.py
```

GitHub runs the same tests, and builds the frontend, on every push (`.github/workflows/tests.yml`).

### Weekly database backup

`.github/workflows/backup.yml` saves an encrypted copy of the database every Sunday and keeps it for 90 days. To turn it on, add two secrets in GitHub → **Settings → Secrets and variables → Actions**:

| Secret | Value |
|---|---|
| `BACKUP_DATABASE_URL` | Neon connection string, the **direct** one (host without `-pooler`) |
| `BACKUP_PASSPHRASE` | a long password; you need it to restore |

To run a backup now: **Actions → Weekly database backup → Run workflow**. To restore, download the file from the run's page, unzip it, then:

```bash
gpg --decrypt BACKUP_FILE.gpg > backup.dump
pg_restore --clean --no-owner -d "YOUR_DATABASE_URL" backup.dump
```

Uploaded files live in Supabase Storage and are not part of this backup.

---

## Responsible use

- Record only with everyone's knowledge and consent. The app asks before every recording.
- Every AI answer is labelled as AI-generated, and general knowledge is kept separate from your content.
- Built for study, meeting notes, interview preparation and accessibility, not for hidden help during real interviews or exams.

## Ideas for later

- Separate user accounts (today everyone shares one password and one history)
- A Chrome extension
- A background job queue (such as Upstash QStash) so long files finish even after the tab is closed
- Cloudflare R2 storage (10 GB free) instead of Supabase's 1 GB
- Voice cloning, with a consent step
