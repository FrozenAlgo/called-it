# Called It

Called It is an esports prediction diary and analytics application for recording esports calls, tracking outcomes, and reviewing prediction accuracy. AI challenges and additional prediction intelligence are planned as later milestones.

## Technology stack

- **Frontend:** Next.js, JavaScript, and JSX (no TypeScript)
- **Backend:** FastAPI and Python
- **Database:** Supabase PostgreSQL
- **AI providers:** Google Gemini and local Ollama (`qwen2.5:0.5b` bonus model)

The frontend will communicate with the FastAPI backend, which owns Supabase and AI-provider access. See [plan.md](./plan.md) for requirements, scope, and implementation sequence.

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

Set `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, and optionally `FRONTEND_ORIGIN` in `backend/.env`, then start the API:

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
