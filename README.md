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

### Frontend

In a separate PowerShell window:

```powershell
cd frontend
Copy-Item .env.local.example .env.local
npm install
npm run dev
```

The example config points `NEXT_PUBLIC_API_BASE_URL` to `http://localhost:8000`. Open <http://localhost:3000> to use the dashboard. The frontend reads and writes predictions only through the FastAPI API.
