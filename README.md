# Resolve

Run Docker Desktop, then run `docker compose up -d --build --wait` from this directory. Open http://localhost:3000. Keep GOOGLE_APP_EMAIL and GOOGLE_APP_PASSWORD (Gmail app password) in backend/.env for owner registration. Use the same hostname throughout a session. The API health check is http://localhost:8080/health.

The workspace now uses a dedicated PostgreSQL volume and Redis. Both services stay on the Compose network. Existing Supabase records are untouched and do not automatically appear. See Resolve-Interview-Guide.txt for the reviewed import procedure, roles, architecture, Redis details and demo walkthrough. The older PDF guides and reference SQL describe an earlier design.

To stop the stack while keeping the database, use `docker compose down`. Removing the volume deletes local data. This Compose setup is for local development.

## Integration tests

Use a separate Compose project with unused ports. The tests insert synthetic records and simulate email delivery.

```sh
export RESOLVE_PORT=13000 API_PORT=18080 FLOWER_PORT=15555
docker compose -p resolvecheck up -d --build --wait
docker compose -p resolvecheck exec -T backend1 python -m unittest discover -s tests -p test_signup.py
docker compose -p resolvecheck exec -T -e RESOLVE_TEST=1 backend1 python tests/test_auth.py
docker compose -p resolvecheck down
unset RESOLVE_PORT API_PORT FLOWER_PORT
```

## Development database viewer

Open [Resolve Database](http://127.0.0.1:5050/) on this Mac. The optional
viewer browses the seven application tables in the local resolve database.
Start the Resolve stack first so the application can initialize its tables.

```sh
docker compose --profile dev up -d --build --wait --no-deps db-viewer
docker compose --profile dev stop db-viewer
```

Use the first command to start the viewer and the second to stop it. These
commands leave the Wi-Fi configuration of the main app unchanged. The viewer
has no app login. Anyone with access to the local port can inspect company
data including message text. Keep it on a trusted development Mac and stop
it after use. Compose binds the viewer to loopback only. The app has no
proxy route to it. It runs read-only queries, hides password hashes, and
refreshes visible data every three seconds while Live is on. Search covers
displayed fields. Select a row for full values, or click a linked ID to
follow a relationship. The Structure tab lists types, keys and nullability.

## Claude assistant

Set ANTHROPIC_API_KEY in backend/.env. ANTHROPIC_MODEL defaults to
claude-sonnet-4-6. Use a model that supports native JSON schema outputs.
Keep backend/.env out of Git. After a key or model change, run

```sh
docker compose up -d --build --wait
```

Use AI or Investigate with AI on an incident. Link a public GitHub root URL
first. The app and code browser work without a key. Generation uses the
paid Anthropic API. The worker sends the task, relevant source or draft
excerpts, recent task history and selected incident or conversation context.
Only attach material you may share. Redis VADD and VSIM use deterministic
code features without a local model. See sections 13–15 of the guide.

```sh
docker compose exec -T backend1 python -m unittest discover -s tests -p test_ai.py
```

### Coding workspace

In AI, choose a repository and ask a question or describe a change.
Opening a file only changes the editor. Use + File or + Context to add
up to four files for one message. The agent selects related files, reads
source, and returns a plan with an answer, a clarification or a proposed
edit. Attach an incident or chat before the first request. Use New
task to change those attachments. Review a proposal, apply it to the
task draft or reject it. Edit and save files in Code, then export the
combined patch from Changes. Check it with `git apply --check` in a clean
checkout of the displayed commit. Resolve never pushes these edits.
Removing a repository deletes its tasks and drafts across the company.

```sh
docker compose exec -T backend1 python -m unittest discover -s tests -p test_studio.py
```

### AI queue and monitoring

The default Compose stack starts one Celery inference worker and Flower.
Use [Flower](http://127.0.0.1:5555) locally. Anyone on this machine who
can reach that port can operate the worker. Keep it on loopback.
Redis database 1 holds broker messages and database 0 holds app state.
Set AI_MAX_JOBS in the Compose environment to change the default cap
of 12 outstanding jobs. The per-user AI limit is 10 requests per minute.
See section 15 of the guide for the failure modes and cache policy.

```sh
docker compose exec -T backend1 python -m assistant.metrics
docker compose stats --no-stream
docker compose logs --tail 50 worker
```

For the queue test, start the isolated resolvecheck project above and run
the following before taking it down. It uses exact line lookups without a provider key.
It inserts fixtures, locks the test worker and simulates a model outage.
Never run the integration script on the live project.

```sh
docker compose -p resolvecheck exec -T -e RESOLVE_TEST=1 -e ISOLATED_QUEUE=1 backend1 python - < backend/tests/queue_integration.py
```

### Optional LangSmith tracing

In backend/.env set LANGSMITH_TRACING=true, LANGSMITH_API_KEY to your
LangSmith key and LANGSMITH_PROJECT=resolve-ai. Use the endpoint for your
workspace region if required. Keep keys out of source control. Run

```sh
docker compose up -d --build --wait
docker compose exec -T backend1 python -m assistant.metrics
```

The metrics report shows configuration status, not remote connectivity.
Run an AI task and look for Resolve agent in the selected LangSmith
project. Each inference attempt has its own trace. Filter by job_id to
match Flower and PostgreSQL. Resolve cache hit records served from Redis
have no model calls. No key is required to run Resolve with tracing off.
See section 16 of Resolve-Interview-Guide.txt for privacy and test details.
