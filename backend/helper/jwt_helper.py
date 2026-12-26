"""Legacy import location. Resolve now uses revocable opaque sessions."""
import secrets
from lib.redis_client import redis_client


async def create_session(user_id):
    token = secrets.token_urlsafe(32)
    await redis_client.set("session:" + token, user_id, ex=3600)
    return token
