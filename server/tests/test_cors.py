import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.cors import STAGING_API_HOST, STAGING_WEB_ORIGIN, configure_cors


class TestStagingCORS(unittest.TestCase):
    def preflight(self, env, path, method, origin):
        app = FastAPI()
        configure_cors(app, env)
        with TestClient(app) as client:
            return client.options(path, headers={
                "Origin": origin,
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": "authorization,content-type",
            })

    def test_staging_allows_the_frontend_with_absent_or_stale_configuration(self):
        for configured in (None, "https://pdf-rag-nu-one.vercel.app"):
            env = {"NODE_ENV": "production", "RENDER_EXTERNAL_HOSTNAME": STAGING_API_HOST}
            if configured:
                env["ALLOWED_ORIGINS"] = configured
            for path, method in (("/chat/sessions", "GET"), ("/upload/files", "GET"), ("/upload", "POST")):
                with self.subTest(configured=configured, path=path):
                    response = self.preflight(env, path, method, STAGING_WEB_ORIGIN)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.headers["access-control-allow-origin"], STAGING_WEB_ORIGIN)

    def test_staging_rejects_other_origins_and_does_not_change_production_default(self):
        for host, origin in (
            (STAGING_API_HOST, "https://untrusted.example"),
            ("another-api.onrender.com", STAGING_WEB_ORIGIN),
        ):
            with self.subTest(host=host, origin=origin):
                response = self.preflight(
                    {"NODE_ENV": "production", "RENDER_EXTERNAL_HOSTNAME": host},
                    "/upload", "POST", origin,
                )
                self.assertEqual(response.status_code, 400)
                self.assertNotIn("access-control-allow-origin", response.headers)

    def test_separately_configured_local_origin_still_works(self):
        env = {"RENDER_EXTERNAL_HOSTNAME": STAGING_API_HOST, "ALLOWED_ORIGINS": " http://localhost:3000/ "}
        response = self.preflight(env, "/chat/sessions", "GET", "http://localhost:3000")
        self.assertEqual(response.headers["access-control-allow-origin"], "http://localhost:3000")
