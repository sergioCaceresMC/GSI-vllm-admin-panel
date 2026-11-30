"""Expose only the authenticated inference routes of the LiteLLM ASGI app."""

import hmac
import os
import secrets

from fastapi import HTTPException
from litellm.proxy._types import UserAPIKeyAuth
from starlette.responses import JSONResponse


INFERENCE_ROUTES = {("GET", "/v1/models"), ("POST", "/v1/chat/completions")}
TOKEN = os.environ["VLLM_GATEWAY_KEY"].encode()
if len(TOKEN) < 32 or not TOKEN.isascii() or any(byte <= 32 or byte == 127 for byte in TOKEN):
    raise ValueError("VLLM_GATEWAY_KEY debe tener al menos 32 caracteres ASCII sin espacios")

EXPECTED_AUTH = b"Bearer " + TOKEN

# LiteLLM requires an administrative key at startup. Keep it internal to this process.
os.environ["LITELLM_MASTER_KEY"] = "sk-" + secrets.token_hex(32)
from litellm.proxy.proxy_server import app as litellm_app


async def authenticate_inference(request, api_key):
    if not hmac.compare_digest((api_key or "").encode(), TOKEN):
        raise HTTPException(status_code=401, detail="Clave de inferencia no válida")
    return UserAPIKeyAuth(user_id="vllm-inference", user_role="internal_user")


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        await litellm_app(scope, receive, send)
        return
    if scope["type"] == "websocket":
        await send({"type": "websocket.close", "code": 1008})
        return

    method, path = scope["method"], scope["path"]
    if (method, path) == ("GET", "/health/liveliness") and (
        scope.get("client") and scope["client"][0] == "127.0.0.1"
    ):
        await litellm_app(scope, receive, send)
        return

    if (method, path) not in INFERENCE_ROUTES:
        response = JSONResponse({"error": {"message": "Ruta no disponible"}}, status_code=404)
    else:
        auth = [value for name, value in scope["headers"] if name == b"authorization"]
        if len(auth) == 1 and hmac.compare_digest(auth[0], EXPECTED_AUTH):
            scope = {
                **scope,
                "headers": [
                    (name, value) for name, value in scope["headers"]
                    if name not in {b"x-litellm-api-key", b"x-api-key"}
                ],
            }
            await litellm_app(scope, receive, send)
            return
        response = JSONResponse(
            {"error": {"message": "Clave de inferencia no válida"}},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
    await response(scope, receive, send)
