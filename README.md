# Called It

Called It is an esports prediction diary and analytics application for recording esports calls, tracking outcomes, and reviewing prediction accuracy. The backend can optionally generate a concise Gemini challenge for each new prediction; broader personalized prediction intelligence remains future work.

## Technology stack

- **Frontend:** Next.js, JavaScript, and JSX (no TypeScript)
- **Backend:** FastAPI and Python
- **Database:** Supabase PostgreSQL
- **AI:** Google Gemini or local Ollama (`qwen2.5:0.5b`) for the prediction challenger

The frontend communicates with the FastAPI backend, which owns Supabase and AI-provider access. See [plan.md](./plan.md) for requirements, scope, and implementation sequence.

## Run locally

### Backend

In PowerShell:

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` in `backend/.env`. Choose one AI provider:

- **Gemini API:** Set `GEMINI_API_KEY`; `GEMINI_MODEL` defaults to `gemini-3.5-flash-lite` and `AI_PROVIDER` defaults to `api`.
- **Local Ollama:** Set `AI_PROVIDER=ollama`; `OLLAMA_BASE_URL` defaults to `http://localhost:11434` and `OLLAMA_MODEL` defaults to `qwen2.5:0.5b`. Start Ollama locally and make sure the model is installed.

AI generation is optional. If the selected provider is unavailable, times out, or returns an unusable response, prediction creation still succeeds and the challenge is unavailable. `FRONTEND_ORIGIN` defaults to `http://localhost:3000`. Then start the API:

```powershell
python -m uvicorn app.main:app --reload
```

The backend API docs are available at <http://localhost:8000/docs>. Keep the service-role key in the backend environment only.

### Collect approved knowledge documents

The manual collector reads only approved entries in `backend/app/collector_sources.json`. The manifest starts empty; add a source only after reviewing its terms and access rules. Each entry requires an `id`, `url`, `game` (`dota2`, `valorant`, or `cs2`), `topic`, and `source_type` (`official` or `secondary`). `title` and `published_at` are optional; publication dates use `YYYY-MM-DD`. From the `backend` directory, run:

```powershell
python -m app.collect_documents
python -m app.collect_documents --source-id approved-source-id
```

Collected JSON documents are saved under `backend/data/collected_knowledge/`, which is ignored by Git because it may contain copied third-party content. The collector honors `robots.txt`, validates redirect destinations and public IP addresses, and does not write downloaded HTML to disk. It rejects URL userinfo and common credential/token parameter names in query strings or query-style fragments case-insensitively; this is a name-based denylist and cannot identify secrets under arbitrary parameter names or in path text. Never put credentials in source URLs.

Each source collection has a 60-second total deadline and accepts `robots.txt` crawl delays up to 10 seconds by default. An invalid or larger published delay blocks collection rather than being ignored. Override these limits explicitly with `--deadline-seconds` (maximum 300 seconds) and `--max-crawl-delay-seconds` (maximum 60 seconds). Timed-out operating-system DNS lookups cannot be cancelled; the collector stops waiting and permits only one outstanding resolver worker, so a stuck lookup can block further DNS attempts in that process until the OS call returns.

### Frontend

In a separate PowerShell window:

```powershell
cd frontend
Copy-Item .env.local.example .env.local
npm install
npm run dev
```

The example config points `NEXT_PUBLIC_API_BASE_URL` to `http://localhost:8000`. Open <http://localhost:3000> to use the dashboard. The frontend reads and writes predictions only through the FastAPI API.
