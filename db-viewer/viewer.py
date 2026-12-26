"""Loopback-only, read-only development browser for Resolve's public schema."""
import os
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse

ROOT = Path(__file__).parent
# Use a positive list so new database columns can't silently expose secrets.
COLUMNS = {
    "companies": "id name",
    "users": "id name email role company_id",
    "teams": "id name manager_id company_id",
    "memberships": "team_id user_id company_id",
    "incidents": "id title priority status team_id assignee_id reporter_id description company_id created_at updated_at version",
    "messages": "id body sender_id team_id recipient_id company_id created_at",
    "repositories": "id name url company_id",
}
TABLES = {name: columns.split() for name, columns in COLUMNS.items()}
KEYS = {name: ["id"] for name in TABLES}
KEYS["memberships"] = ["company_id", "team_id", "user_id"]
LINKS = {
    "company_id": "companies", "team_id": "teams", "manager_id": "users",
    "assignee_id": "users", "reporter_id": "users", "user_id": "users",
    "sender_id": "users", "recipient_id": "users",
}
COUNTS = "SELECT " + ",".join(f"(SELECT count(*) FROM public.{table}) AS {table}" for table in TABLES)
HOSTS = {"127.0.0.1:5050", "localhost:5050"}
PAGE_SIZE = 40


@asynccontextmanager
async def lifespan(app):
    async with asyncpg.create_pool(
        os.environ["DATABASE_URL"], min_size=1, max_size=3, command_timeout=5,
        server_settings={"default_transaction_read_only": "on", "application_name": "resolve-dev-viewer"},
    ) as pool:
        app.state.pool = pool
        yield


app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)


@app.middleware("http")
async def local_requests(request: Request, call_next):
    host = request.headers.get("host")
    origin = request.headers.get("origin")
    if host not in HOSTS or (origin and origin != f"http://{host}"):
        return PlainTextResponse("Local access only", 403)
    if request.url.path.startswith("/api/") and request.headers.get("x-resolve-viewer") != "1":
        return PlainTextResponse("Viewer requests only", 403)
    response = await call_next(request)
    response.headers.update({
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'",
    })
    return response


@app.get("/health")
async def health():
    async with app.state.pool.acquire() as db, db.transaction(readonly=True):
        if await db.fetchval("SELECT current_database()") != "resolve":
            raise HTTPException(503)
        await db.fetchrow(COUNTS)
        return {"ok": True}


@app.get("/api/{table}")
async def browse(table: str, q: str = Query("", max_length=160), page: int = Query(1, ge=1),
                 sort: str = "", direction: str = "desc", row_id: int | None = Query(None, ge=1, le=2147483647)):
    columns = TABLES.get(table)
    if columns is None:
        raise HTTPException(404)
    sort = sort or columns[0]
    if sort not in columns or direction not in ("asc", "desc") or (row_id and "id" not in columns):
        raise HTTPException(400)
    # Identifiers and ordering only come from checked lists. Bind all search values.
    fields = ", ".join(columns)
    order = ", ".join([f"{sort} {direction} NULLS LAST"] + [k for k in KEYS[table] if k != sort])
    args, conditions = [], []
    if q:
        args.append(q)
        conditions.append("(" + " OR ".join(
            f"strpos(lower({col}::text), lower($1)) > 0" for col in columns
        ) + ")")
    if row_id:
        args.append(row_id)
        conditions.append(f"id = ${len(args)}")
    source = f"public.{table}" + (" WHERE " + " AND ".join(conditions) if conditions else "")
    async with app.state.pool.acquire() as db, db.transaction(isolation="repeatable_read", readonly=True):
        counts = dict(await db.fetchrow(COUNTS))
        total = counts[table] if not args else await db.fetchval(f"SELECT count(*) FROM {source}", *args)
        page = min(page, max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE))
        offset = (page - 1) * PAGE_SIZE
        rows = await db.fetch(
            f"SELECT {fields} FROM {source} ORDER BY {order} LIMIT {PAGE_SIZE} OFFSET {offset}", *args
        )
        metadata = await db.fetch("""
            SELECT column_name, udt_name, is_nullable FROM information_schema.columns
            WHERE table_schema='public' AND table_name=$1 AND column_name=ANY($2::text[])
        """, table, columns)
        types = {row["column_name"]: row for row in metadata}
        version = await db.fetchval("SHOW server_version")
    return {
        "counts": counts, "total": total, "page": page, "size": PAGE_SIZE, "sort": sort,
        "keys": KEYS[table], "version": version.split()[0], "rows": [dict(row) for row in rows],
        "columns": [{"name": col, "type": types[col]["udt_name"],
                     "nullable": types[col]["is_nullable"] == "YES", "link": LINKS.get(col)}
                    for col in columns],
    }


@app.get("/")
async def index():
    return FileResponse(ROOT / "index.html")


@app.get("/{asset}")
async def asset(asset: str):
    if asset not in {"viewer.css", "viewer.js"}:
        raise HTTPException(404)
    return FileResponse(ROOT / asset)
