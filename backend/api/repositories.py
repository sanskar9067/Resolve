"""Read public GitHub files for repositories linked to the signed-in company."""
import asyncio
import base64
import hashlib
import json
import re
from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Query, Request

from lib.redis_client import redis_client
from middleware.auth_access import session_user
from middleware.rate_limiter import limit

router = APIRouter()
MAX_FILE = 512 * 1024


def github_path(url, path):
    match = re.fullmatch(r"https://(?:www\.)?github\.com/([a-zA-Z0-9-]+)/([a-zA-Z0-9_.-]+)/?", url)
    if not match:
        raise HTTPException(400, "Use a public GitHub repository root URL to browse files.")
    owner, repo = match.groups()
    repo = repo.removesuffix(".git")
    if repo in ("", ".", "..") or (path and any(p in ("", ".", "..") for p in path.split("/"))):
        raise HTTPException(400, "Invalid repository path.")
    if "\\" in path or any(ord(c) < 32 for c in path):
        raise HTTPException(400, "Invalid file name.")
    return f"{owner}/{repo}", quote(path, safe="/")


async def get_contents(project, path):
    endpoint = f"https://api.github.com/repos/{project}/contents"
    if path:
        endpoint += "/" + path
    async with httpx.AsyncClient(timeout=7, follow_redirects=False) as client:
        async with client.stream("GET", endpoint, headers={"Accept":"application/vnd.github+json"}) as response:
            if response.status_code in (403, 429):
                raise HTTPException(429, "GitHub limited access. Try later or open the repository on GitHub.")
            if response.status_code == 404:
                raise HTTPException(404, "This path is missing, the repository is empty, or it requires GitHub access.")
            if response.status_code != 200:
                raise HTTPException(502, "GitHub couldn’t return this content. Try the original link.")
            payload = bytearray()
            async for chunk in response.aiter_bytes():
                payload.extend(chunk)
                if len(payload) > 4 * 1024 * 1024:
                    raise HTTPException(413, "This listing is too large. Open it on GitHub.")
            return json.loads(payload)


def preview(data):
    if isinstance(data, list):
        items = [{"name": item["name"], "type": item["type"], "size": item.get("size", 0)}
                 for item in data]
        items.sort(key=lambda item: (item["type"] != "dir", item["name"].casefold()))
        return {"kind": "directory", "items": items}
    if data.get("type") != "file" or data.get("submodule_git_url"):
        return {"kind": "unavailable", "reason": "Open this linked item on GitHub."}
    if data.get("size", 0) > MAX_FILE or data.get("encoding") != "base64":
        return {"kind": "unavailable", "reason": "Text previews are limited to 512 KiB."}
    raw = base64.b64decode(data["content"])
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = None
    if text is None or "\x00" in text:
        return {"kind": "unavailable", "reason": "Binary files can be viewed on GitHub."}
    return {"kind": "file", "content": text, "size": len(raw)}


@router.get("/repositories/{repo_id}/contents")
async def contents(request: Request, repo_id: int, path: str = Query("", max_length=2048), refresh: bool = False):
    pool = request.app.state.pool
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    user = await session_user(pool, token)
    if not user:
        raise HTTPException(401, "Please sign in again.")
    await limit("repo-read", user["id"], 90, 60)
    url = await pool.fetchval("SELECT url FROM repositories WHERE id=$1 AND company_id=$2",
                              repo_id, user["company_id"])
    if not url:
        raise HTTPException(404, "Repository unavailable.")
    project, encoded = github_path(url, path)
    key = f"repo:v1:{repo_id}:" + hashlib.sha256(f"{project}/{encoded}".encode()).hexdigest()
    if not refresh:
        cached = await redis_client.get(key)
        if cached:
            return json.loads(cached)
    await limit("github", user["id"], 30, 60)
    try:
        async with asyncio.timeout(9):
            result = preview(await get_contents(project, encoded))
    except (TimeoutError, httpx.HTTPError, ValueError, KeyError):
        raise HTTPException(502, "Couldn’t read GitHub. Please retry.")
    await redis_client.set(key, json.dumps(result), ex=60)
    return result
