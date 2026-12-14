"""Configure exact browser origins for the API."""

from fastapi.middleware.cors import CORSMiddleware


STAGING_API_HOST = "docify-staging-api.onrender.com"
STAGING_WEB_ORIGIN = "https://docify-staging-frontend.onrender.com"


def configure_cors(app, env):
    staging = env.get("RENDER_EXTERNAL_HOSTNAME") == STAGING_API_HOST
    if staging:
        default_origin = STAGING_WEB_ORIGIN
    elif env.get("NODE_ENV", "development").strip().lower() == "production":
        default_origin = "https://pdf-rag-nu-one.vercel.app"
    else:
        default_origin = "http://localhost:3000"

    raw_origins = env.get("ALLOWED_ORIGINS", default_origin)
    origins = list(dict.fromkeys(
        origin.strip().rstrip("/") for origin in raw_origins.split(",") if origin.strip()
    ))
    if staging and STAGING_WEB_ORIGIN not in origins:
        origins.append(STAGING_WEB_ORIGIN)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials="*" not in origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )
