import json
import functools
import inspect
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from blacksheep import Request, Response, redirect
from config import SECRET_KEY, SESSION_COOKIE_NAME
from tables import User

serializer = URLSafeTimedSerializer(SECRET_KEY)


def create_session(user_id: int, username: str) -> str:
    data = {"user_id": user_id, "username": username}
    return serializer.dumps(data)


def get_current_user(request: Request) -> dict | None:
    cookie = request.cookies.get(SESSION_COOKIE_NAME)
    if not cookie:
        return None
    try:
        data = serializer.loads(cookie, max_age=86400)
        return data
    except (BadSignature, SignatureExpired):
        return None


def require_auth(func):
    original_sig = inspect.signature(func)

    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        request = kwargs.get("request") or args[0] if args else None
        if request is None:
            return redirect("/login")
        user = get_current_user(request)
        if user is None:
            return redirect("/login")
        request.user = user
        return await func(*args, **kwargs)

    wrapper.__signature__ = original_sig
    return wrapper
