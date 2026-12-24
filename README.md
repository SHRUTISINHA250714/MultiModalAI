# EchoLens: Multimodal AI Assistant

**Capture → Understand → Translate → Ask → Listen**

Upload audio, video, documents or screenshots (or record a tab or your microphone). The app transcribes them, translates them, answers questions with clickable source citations, and reads answers aloud. Everything runs on free tiers.

A 3D assistant called **Echo** guides you: it waves hello, covers its eyes while you type the password, thinks while the AI works and cheers when results are ready.

## How it is built

```text
Browser (React)  ──HTTPS──►  FastAPI app (one service)  ──►  Gemini   answers, translation, OCR, search, voice
                              │  background jobs        ──►  Groq     speech-to-text (Whisper)
                              │                         ──►  ElevenLabs (optional voice)
                              ├──► Postgres + pgvector (Neon or Supabase)  text, answers, search vectors
                              └──► File storage (local disk, or Supabase Storage when deployed)
```

```text
multimodal-ai-assistant/
├── app/                  Python backend
│   ├── main.py           API routes, login, serves the React app
│   ├── pipeline.py       processing, translation, search, answers, export
│   ├── ai.py             every AI call: retries, fallbacks, warnings
│   ├── db.py             Postgres tables
│   ├── storage.py        local disk or Supabase Storage
│   └── config.py         reads .env
├── frontend/             React app (Vite)
│   └── src/components/   AddContent, Transcript, AskAI, ExportPanel, Player, Notices
├── api/index.py          Vercel entry point (loads app/main.py)
├── vercel.json           Vercel build, function and routing settings
├── .env.example          every setting, explained
├── Dockerfile            builds React + Python into one image (Render, Railway, Fly…)
└── render.yaml           one-click deploy on Render
```

## What happens when an AI service fails

The app never fails silently. Each problem appears as a message that says what happened and what to do.

| Problem | What you see | What the app does |
|---|---|---|
| Key missing or wrong | "API key not accepted. Check GEMINI_API_KEY in .env" | Uses the other provider if it has a key |
| Model renamed or retired | "Model 'x' not found. Update GEMINI_MODEL in .env" | Falls back where possible |
| Free-tier rate limit | "Wait a minute and press Retry" | Retries automatically first |
| Daily quota used up | "Free quota used up" | Falls back to the other provider |
| Gemini down | Warning: "Used Groq instead" | Answers still work |
| Groq down | Warning: "Used Gemini; timestamps approximate" | Transcription still works |
| Search vectors unavailable | Warning: "using keyword search" | Search and answers still work |
| Part of a long file fails | Warning: "Part 3 of 6 could not be transcribed" | Keeps the rest, with a Retry button |
| Voice service fails | Warning, then fallback voice | "Browser voice" button always works |

A status banner at the top of the app checks every service when the page loads. **Check again** re-tests them.

## 1. Get the free keys (about 10 minutes)

| What | Where | Put in `.env` |
|---|---|---|
| Gemini key | https://aistudio.google.com/apikey | `GEMINI_API_KEY` |
| Groq key | https://console.groq.com/keys | `GROQ_API_KEY` |
| Database | https://neon.tech → New project → copy the connection string | `DATABASE_URL` |
| File storage (for deploying) | https://supabase.com → New project → Project Settings → API | `SUPABASE_URL`, `SUPABASE_SERVICE_KEY` |
| Voice (optional) | https://elevenlabs.io → Profile → API keys | `ELEVENLABS_API_KEY` |

> **Privacy note:** Google may use data sent to Gemini's free tier to improve its products. Use test files, not confidential recordings, while on the free tier.

## 2. Run on your computer

```bash
cd multimodal-ai-assistant
copy .env.example .env          # then fill in the keys (Mac/Linux: cp)

pip install -r requirements.txt
cd frontend && npm install && npm run build && cd ..

uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000. The tables are created automatically on first start.

**Changing the React code?** Run `npm run dev` inside `frontend/` as well, and open http://localhost:5173. It reloads instantly and sends API calls to port 8000.

## 3. Deploy on Vercel (free)

Vercel serves the React app and runs the Python API as a serverless function (`api/index.py`, configured in `vercel.json`). Because serverless functions stop when they reply and accept at most 4.5 MB:
- files go **straight from the browser to Supabase Storage** (Supabase is required on Vercel), and
- long jobs (transcribing, translating) are **run by the open browser tab** in steps of about 4 minutes, saving progress between steps. Keep the tab open until a file shows **Done**.

**Option A: from GitHub (easiest)**
1. Push the project to GitHub (`.env` is ignored).
2. Go to https://vercel.com/new and import the repository. Vercel reads `vercel.json`; leave the build settings as they are.
3. Under **Environment Variables**, add:

   | Name | Value |
   |---|---|
   | `GEMINI_API_KEY` | your Gemini key |
   | `GROQ_API_KEY` | your Groq key |
   | `DATABASE_URL` | Neon connection string (use the **pooled** one, ending in `?sslmode=require`) |
   | `STORAGE_BACKEND` | `supabase` |
   | `SUPABASE_URL` | e.g. `https://abcd.supabase.co` |
   | `SUPABASE_SERVICE_KEY` | Supabase **secret** key (`sb_secret_...`, not the publishable one) |
   | `APP_PASSWORD` | a password, **required**, or anyone with the link can use your keys |
   | `SECRET_KEY` | any long random text |

4. Click **Deploy**. You get a URL like `https://multimodal-ai-assistant.vercel.app`.

**Option B: from this computer**
```bash
npx vercel login                 # opens the browser once
npx vercel                       # first deploy: answer the questions, accept the defaults
npx vercel env add GEMINI_API_KEY   # repeat for each variable in the table above
npx vercel --prod                # deploy to production with the variables
```

Vercel free-tier limits to know:
- Each step of a job can run up to 5 minutes; the app stops at 4 and continues in the next step.
- Uploads are limited by Supabase's free tier: **50 MB per file**. For long videos, extract or compress the audio first.
- After changing an environment variable, redeploy for it to take effect.

## 3b. Or deploy on Render (free, one server)

1. Put the project on GitHub (the `.gitignore` already keeps `.env` out).
2. Go to https://render.com → **New +** → **Blueprint** → pick the repository. Render reads `render.yaml`.
3. Fill in the values it asks for:
   - `GEMINI_API_KEY`, `GROQ_API_KEY`, `DATABASE_URL`
   - `APP_PASSWORD`: **required**. Without it, anyone with the link can spend your API quota.
   - `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`: keeps files when the server restarts.
4. Click **Apply**. The first build takes about 5 minutes. You get a URL like `https://multimodal-ai-assistant.onrender.com`.

Free-tier limits to know:
- Render's free server sleeps after 15 minutes without visits; the first visit afterwards takes up to a minute.
- Neon's free database sleeps when idle; the first query after a pause can take a few seconds.
- Supabase's free storage is 1 GB, with a 50 MB limit per file. Audio is stored compressed (about 22 MB per hour), so this lasts a long time.
- Supabase pauses free projects after a week without activity; resume it from the dashboard.

The same `Dockerfile` also works on Railway, Fly.io, Koyeb or Google Cloud Run.

## Using it

1. **Add content**: drop files, record your microphone or a browser tab (tick "Share tab audio"), take a screenshot, or paste text.
2. **Transcript**: pick a language and press Translate. The original and the translation appear side by side. Click any timestamp to hear that moment; click the pencil to fix a mistake.
3. **Ask AI**: search, summarize, find the questions asked in the content, or ask your own. Answers show **From your content** with clickable sources, or **Not found in your content**. **Source + general knowledge** adds a separately labelled general answer. Translate any answer, generate audio and download it.
4. **Export**: download a Word or text file. For a PDF, open the Word file and use Save as PDF.

## Built-in protection and upkeep

- **Daily AI limit** (`DAILY_AI_LIMIT`, default 500): once reached, AI features pause until midnight UTC with a clear message. Today's usage is shown in the footer.
- **Daily job** (`/api/cron/daily`, scheduled in `vercel.json`): keeps the free Supabase and Neon projects active, and deletes sessions older than `RETENTION_DAYS` (default 30). Set `CRON_SECRET` in Vercel so only Vercel can run it.
- **Upload progress**: large files go straight from the browser to storage with a progress bar.

## Responsible use

- Record only with everyone's knowledge and consent. The app asks before every recording.
- Every AI answer is labelled as AI-generated, and general knowledge is kept separate from your content.
- Built for study, interview preparation and accessibility, not for hidden help during real interviews or exams.

## Not included yet (next steps)

- User accounts: today it is one shared password, so everyone who logs in sees the same history.
- Chrome extension wrapper.
- Voice cloning (needs a consent flow).
