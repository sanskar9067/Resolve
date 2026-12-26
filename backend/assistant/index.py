"""Bounded public source snapshots. Never unpack or execute the archive."""

import asyncio
import io
import json
import hashlib
import re
import secrets
import stat
import struct
import zipfile
from pathlib import PurePosixPath

import httpx
from fastapi import HTTPException


from lib.redis_client import redis_client as redis

EMBED = "code-lexical-v1"
EXTENSIONS = set(
    "py js jsx ts tsx vue svelte rb php rs go java kt scala c cs cpp h hpp swift dart sql html css scss md yaml yml toml json sh ex erl lua gradle xml".split()
)
SKIP = set(
    ".git node_modules vendor dist build coverage .next .venv target __pycache__ .ssh .aws".split()
)
SECRET = re.compile(
    r"(?i)(?:\.env|credential|passwords?\.|private.key|secrets?\.|\.pem|\.key|id_rsa|\.min\.|-lock\.json|\.lock)"
)
SENSITIVE = re.compile(
    r"-----BEGIN .{0,30}PRIVATE KEY|(?:gh[pousr]_|sk-)[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16}"
)


def split_archive(raw):
    files, chunks, total, limited = {}, [], 0, False
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for item in sorted(archive.infolist(), key=lambda f: f.filename):
            path = item.filename.partition("/")[2]
            p = PurePosixPath(path)
            if (
                not path
                or item.is_dir()
                or stat.S_ISLNK(item.external_attr >> 16)
                or p.is_absolute()
                or ".." in p.parts
                or SKIP.intersection(p.parts)
                or SECRET.search(path)
                or any(ord(c) < 32 for c in path)
                or (
                    p.suffix[1:].lower() not in EXTENSIONS
                    and p.name not in ("Dockerfile", "Makefile")
                )
            ):
                continue
            if item.file_size > 128 * 1024:
                limited = True
                continue
            total += item.file_size
            if total > 3_000_000 or len(chunks) >= 600:
                limited = True
                break
            text = archive.read(item).decode("utf-8", errors="replace")
            if not text.strip() or "\x00" in text or SENSITIVE.search(text):
                continue
            files[path] = text
            lines = text.splitlines(keepends=True)
            start = 0
            while start < len(lines):
                if len(chunks) >= 600:
                    limited = True
                    break
                stop = start + 1
                length = len(lines[start])
                while (
                    stop < len(lines)
                    and stop - start < 36
                    and length + len(lines[stop]) < 1200
                ):
                    length += len(lines[stop])
                    stop += 1
                content = "".join(lines[start:stop])
                if len(content) > 1600:
                    limited = True
                chunks.append(
                    dict(path=path, start=start + 1, end=stop, text=content[:1600])
                )
                if stop == len(lines):
                    break
                start = max(start + 1, stop - 4)
    if not chunks:
        raise HTTPException(
            422, "No supported text source files found on the default branch."
        )
    return dict(files=files, chunks=chunks, limited=limited)


async def load_source(client, project, sha):
    url = f"https://codeload.github.com/{project}/zip/{sha}"
    async with client.stream("GET", url) as res:
        if res.status_code != 200:
            raise HTTPException(502, "GitHub could not supply this source snapshot.")
        raw = bytearray()
        async for part in res.aiter_bytes():
            raw.extend(part)
            if len(raw) > 20 * 1024 * 1024:
                raise HTTPException(413, "The archive exceeds the local 20 MiB limit.")
    return await asyncio.to_thread(split_archive, raw)


def features(text):
    """Stable signed feature hashing across processes, with whole and camel-case tokens."""
    words = re.findall(r"[a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower())
    terms = set(words) | set(re.findall(r"[a-z0-9_]+", text.lower()))
    values = [0.0] * 1024
    for term in sorted(terms or {"<empty>"}):
        number = int.from_bytes(
            hashlib.blake2s(term.encode(), digest_size=4).digest(), "little"
        )
        values[number % 1024] += 1.0 if number & 1024 else -1.0
    if not any(values):
        values[0] = 1.0
    return values


def vector(values):
    return struct.pack(f"<{len(values)}f", *values)


async def snapshot(scope, project, sha=None):
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        if not sha:
            head_key = f"studio:head:{scope}:{project}"
            sha = await redis.get(head_key)
            if not sha:
                res = await client.get(
                    f"https://api.github.com/repos/{project}/commits/HEAD",
                    headers={"Accept": "application/vnd.github.sha"},
                )
                sha = res.text.strip()
                if not re.fullmatch("[0-9a-f]{40}", sha):
                    raise HTTPException(
                        502,
                        "Cannot read the public default branch. Check GitHub access and rate limits.",
                    )
                await redis.set(head_key, sha, ex=30)
        base = f"ai:v1:{scope}:{sha}:{EMBED}"
        cached = await redis.get(base)
        if cached:
            return sha, json.loads(cached)
        source = await load_source(client, project, sha)
        await redis.set(base, json.dumps(source), ex=3600)
        return sha, source


async def retrieve(scope, project, question, sha=None, drafts=None):
    sha, source = await snapshot(scope, project, sha)
    base = f"ai:v1:{scope}:{sha}:{EMBED}"
    if not source.get("index") or not await redis.exists(source["index"]):
        index = base + ":" + secrets.token_hex(8)
        chunks = source["chunks"]
        for start in range(0, len(chunks), 32):
            batch = chunks[start : start + 32]
            vectors = [features(c["path"] + "\n" + c["text"]) for c in batch]
            async with redis.pipeline(transaction=True) as pipe:
                for i, values in enumerate(vectors, start):
                    pipe.execute_command("VADD", index, "FP32", vector(values), str(i))
                pipe.expire(index, 3900)
                await pipe.execute()
        source["index"] = index
        await redis.set(base, json.dumps(source), ex=3600)
    chunks = source["chunks"]
    query = features(question[:8000])
    hits = await redis.execute_command(
        "VSIM", source["index"], "FP32", vector(query), "COUNT", 12
    )
    scores_to_skip = set()
    if drafts:
        # Work on a private copy only. Shared vectors always describe the original commit.
        source["files"].update(drafts)
        for i, c in enumerate(chunks):
            if c["path"] in drafts:
                scores_to_skip.add(i)
        for path, text in drafts.items():
            lines = text.splitlines(keepends=True)
            for n in range(0, len(lines), 22):
                chunks.append(
                    dict(
                        path=path,
                        start=n + 1,
                        end=min(len(lines), n + 26),
                        text="".join(lines[n : n + 26])[:1500],
                    )
                )
    words = set(re.findall(r"[a-z0-9_]{3,}", question.lower())) - set(
        "the this and for with from that you are should".split()
    )
    scores = {int(i): 1 / (rank + 2) for rank, i in enumerate(hits)}

    def score(i):
        c = chunks[i]
        tokens = set(
            re.findall(r"[a-z0-9_]{3,}", (c["text"] + " " + c["path"]).lower())
        )
        return (
            scores.get(i, 0)
            + len(words & tokens) * 0.17
            + (1 if c["path"] in question else 0)
        )

    chosen = sorted(
        (i for i in range(len(chunks)) if i not in scores_to_skip),
        key=score,
        reverse=True,
    )
    # Show the selector a diverse shortlist, keeping the best hit per file.
    shortlist = {}
    for i in chosen:
        c = chunks[i]
        shortlist.setdefault(c["path"], c)
        if len(shortlist) == 8:
            break
    return dict(
        project=project,
        sha=sha,
        files=source["files"],
        limited=source["limited"],
        excerpts=list(shortlist.values()),
    )
