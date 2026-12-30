# Called It

Called It is an esports and gaming tournament prediction intelligence platform. The initial project scope is a prediction tracker with an AI challenger; longer-term plans include personalized intelligence and RAG.

## Technology stack

- **Frontend:** Next.js, JavaScript, and JSX (no TypeScript)
- **Backend:** FastAPI and Python
- **Database:** Supabase PostgreSQL
- **AI providers:** Google Gemini and local Ollama (`qwen2.5:0.5b` bonus model)

The frontend will communicate with the FastAPI backend, which owns Supabase and AI-provider access. See [plan.md](./plan.md) for requirements, scope, and implementation sequence.
