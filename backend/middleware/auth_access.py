from lib.redis_client import redis_client


async def session_user(pool, token):
    uid = await redis_client.get("session:" + token) if token else None
    if uid:
        return await pool.fetchrow("""
            SELECT u.id,u.company_id,u.name,u.email,u.role,c.name AS company_name
            FROM users u JOIN companies c ON c.id=u.company_id WHERE u.id=$1
        """, int(uid))
