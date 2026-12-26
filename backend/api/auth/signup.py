import asyncio
import secrets
import smtplib
from typing import Annotated

import asyncpg
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field, StringConstraints
from pwdlib import PasswordHash

from helper.jwt_helper import create_session
from lib.mailer import send_code
from lib.redis_client import redis_client
from middleware.rate_limiter import limit

router = APIRouter()
passwords = PasswordHash.recommended()
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Login(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class Account(Login):
    name: Name
    password: str = Field(min_length=8, max_length=256)


class Signup(Account):
    company_name: Name


class Verify(Signup):
    otp: int = Field(ge=100000, le=999999)


@router.post("/signup")
async def signup(body: Signup, request: Request):
    email = body.email.lower()
    await limit("signup", email, 5, 3600)
    if await request.app.state.pool.fetchval("SELECT 1 FROM users WHERE email=$1", email):
        raise HTTPException(409, "User already exists")
    code = str(secrets.randbelow(900000) + 100000)
    await redis_client.set("otp:" + email, code, ex=300)
    try:
        await asyncio.to_thread(send_code, email, code)
    except (KeyError, OSError, smtplib.SMTPException):
        await redis_client.delete("otp:" + email)
        raise HTTPException(503, "Email delivery unavailable")
    return {"message": "Verification code sent"}


@router.post("/verify-otp")
async def verify(body: Verify, request: Request):
    email = body.email.lower()
    await limit("verify", email, 5, 300)
    consumed = await redis_client.eval("""
        if redis.call('get',KEYS[1]) == ARGV[1] then
          return redis.call('del',KEYS[1])
        end
        return 0
    """, 1, "otp:" + email, str(body.otp))
    if not consumed:
        raise HTTPException(400, "Invalid OTP")
    digest = await asyncio.to_thread(passwords.hash, body.password)
    try:
        async with request.app.state.pool.acquire() as db, db.transaction():
            cid = await db.fetchval("INSERT INTO companies(name) VALUES($1) RETURNING id", body.company_name)
            await db.execute("""INSERT INTO users(company_id,name,email,password_hash,role)
                VALUES($1,$2,$3,$4,'Owner')""", cid, body.name, email, digest)
    except asyncpg.UniqueViolationError:
        raise HTTPException(409, "User already exists")
    return {"message": "Workspace created"}


@router.post("/login")
async def login(body: Login, request: Request):
    email = body.email.lower()
    await limit("login", email, 10, 600)
    user = await request.app.state.pool.fetchrow("SELECT id,password_hash FROM users WHERE email=$1", email)
    if not user or not await asyncio.to_thread(passwords.verify, body.password, user["password_hash"]):
        raise HTTPException(400, "Invalid password")
    return {"access_token": await create_session(user["id"])}


@router.post("/logout")
async def logout(request: Request):
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    if token:
        await redis_client.delete("session:" + token)
    return {"message": "Signed out"}
