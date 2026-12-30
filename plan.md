# Called It — Project Plan

## Product

Called It is an esports and gaming tournament prediction intelligence platform. The initial deliverable is the assignment-sized prediction tracker; the longer-term direction is a multi-user SaaS with personalized prediction intelligence and retrieval-augmented generation (RAG).

## Source-of-truth decisions

- **Frontend:** Next.js using JavaScript and JSX only; do not add TypeScript.
- **Backend:** FastAPI and Python.
- **Database:** Supabase PostgreSQL. All persistent prediction data is stored there and accessed through the backend.
- **AI providers:** Google Gemini and local Ollama, behind a provider-independent backend design. The local bonus model is `qwen2.5:0.5b`.
- **Database addition:** Include `game_title` as `TEXT` on the `predictions` table.
- **Secrets:** Keep Supabase service-role and AI provider keys on the backend and out of Git. Never expose them to the frontend.
- **Scope boundary:** Do not implement authentication, payments, RAG, or other future SaaS features in the initial assignment.

## Initial assignment requirements

1. Create the Supabase `predictions` table with the exact assignment-required fields and constraints, plus `game_title TEXT`.
2. Implement FastAPI endpoints:
   - `POST /predictions`
   - `GET /predictions`
   - `PATCH /predictions/{id}`
   - `DELETE /predictions/{id}`
   - `GET /stats`
3. Build a Next.js interface with a prediction form, prediction list, Right/Wrong/Delete actions, and statistics.
4. Have a backend-based AI challenger generate a response saved in `ai_challenge`. AI failure must not prevent saving a prediction.
5. The frontend communicates with FastAPI only; it never accesses Supabase directly.
6. Persist all prediction data in Supabase.

## Planned implementation sequence

1. Confirm the assignment's exact required prediction fields and constraints before defining the database schema.
2. Implement the Supabase schema and backend data/API layer, including statistics and robust prediction saving.
3. Add the provider-independent AI challenger and integrate it so AI errors do not block prediction creation.
4. Implement the JavaScript/JSX Next.js UI against the FastAPI API.
5. Validate the end-to-end assignment behavior and document setup and submission materials.

## Deferred direction

RAG may later use Supabase pgvector and permitted esports data sources. It is not part of the initial assignment implementation. Multi-user identity, personalization beyond the assignment, and other SaaS capabilities are also deferred.
