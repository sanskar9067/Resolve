# Resolve backend

See the project README and Resolve-Interview-Guide.txt at the repository root. Compose runs two copies of main:app, PostgreSQL and Redis. Use database/schema.sql for the current schema. The older reference SQL at the root is a separate learning example.

For a standalone development API, supply DATABASE_URL, REDIS_URL and the two mail settings from .env.example, then run uv sync --frozen and uv run uvicorn main:app --reload. The PostgreSQL database must be dedicated to Resolve. Startup creates the tables. Do not target an existing legacy schema.

HTTP endpoints are POST /signup, /verify-otp, /login and /logout, plus GET /health. Workspace commands now go through /ws. The client sends JSON with id, action and data. Responses have the same id and either data or error. Event frames have an event property. See main.py, api/workspace.py and api/chat.py.
