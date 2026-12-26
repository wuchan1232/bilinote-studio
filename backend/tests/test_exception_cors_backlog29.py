"""Backlog #29: use the production handlers and CORS policy, without main/lifespan."""
import asyncio

import unittest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.studio_auth import DESKTOP_CORS_ORIGIN_REGEX, StudioCORSMiddleware
from app.exceptions import exception_handlers
from app.exceptions.biz_exception import BizException

GOOD = "tauri://localhost"
BAD = "https://untrusted.invalid"
SECRET = "private-backlog29-marker"


def make_client():
    app = FastAPI()

    @app.get("/boom")
    async def boom():
        raise RuntimeError(SECRET)

    @app.get("/biz")
    async def biz():
        # Exercise handler dispatch without coupling this fixture to constructor defaults.
        class FixtureBiz(BizException):
            def __init__(self):
                Exception.__init__(self)
                self.code = 409123
                self.message = "业务提示"

        raise FixtureBiz()

    @app.get("/specific/{number}")
    async def specific(number: int):
        raise HTTPException(418, "短路")

    exception_handlers.register_exception_handlers(app)
    app.add_middleware(StudioCORSMiddleware, allow_origin_regex=DESKTOP_CORS_ORIGIN_REGEX)
    return TestClient(app, raise_server_exceptions=False)


class ExceptionCorsTests(unittest.TestCase):
    def test_allowed_origin(self):
        self.check_generic(GOOD, GOOD)

    def test_rejected_origin(self):
        self.check_generic(BAD, None)

    def check_generic(self, origin, expected):
        with make_client() as client:
            res = client.get("/boom", headers={"Origin": origin})
        self.assertEqual(res.headers.get("access-control-allow-origin"), expected)
        self.assertEqual(res.status_code, 200)  # existing R.error wire contract
        self.assertEqual(res.json(), {"code": 500000, "msg": "系统异常", "data": None})
        self.assertNotIn(SECRET, res.text)

    def test_specific_handlers_keep_priority(self):
        headers = {"Origin": GOOD}
        with make_client() as client:
            biz = client.get("/biz", headers=headers)
            self.assertEqual(client.get("/specific/1", headers=headers).status_code, 418)
            self.assertEqual(client.get("/specific/not-an-int", headers=headers).status_code, 422)
        self.assertEqual(biz.headers["access-control-allow-origin"], GOOD)
        self.assertEqual(biz.status_code, 200)
        self.assertEqual(biz.json(), {"code": 409123, "msg": "业务提示", "data": None})

    def test_started_stream_is_not_replaced(self):
        messages = []

        async def stream(scope, receive, send):
            await send({"type": "http.response.start", "status": 206, "headers": []})
            await send({"type": "http.response.body", "body": b"part", "more_body": True})
            raise RuntimeError("after headers")

        async def send(message):
            messages.append(message)

        async def receive():
            return {"type": "http.disconnect"}

        with self.assertRaisesRegex(RuntimeError, "after headers"):
            asyncio.run(exception_handlers.UnhandledHTTPErrorMiddleware(stream)(
                {"type": "http"}, receive, send
            ))
        self.assertEqual([m["type"] for m in messages], ["http.response.start", "http.response.body"])
        self.assertEqual(messages[0]["status"], 206)
        self.assertEqual(messages[1]["body"], b"part")
