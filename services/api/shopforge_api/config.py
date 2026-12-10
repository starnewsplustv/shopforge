import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DATABASE_URL = os.environ.get("SHOPFORGE_DATABASE_URL", "postgresql://shopforge@127.0.0.1:5433/shopforge")
OBJECT_ROOT = os.environ.get("SHOPFORGE_OBJECT_ROOT", str(REPO_ROOT / "var" / "objects"))
# HMAC key for short-lived download URLs. Dev default is fine locally; set a real secret in deploy.
URL_SIGNING_KEY = os.environ.get("SHOPFORGE_URL_SIGNING_KEY", "dev-only-not-secret").encode()
DOWNLOAD_URL_TTL_S = int(os.environ.get("SHOPFORGE_DOWNLOAD_URL_TTL_S", "300"))
WEB_DIST = Path(os.environ.get("SHOPFORGE_WEB_DIST", REPO_ROOT / "apps" / "web" / "dist"))
MIGRATIONS = REPO_ROOT / "services" / "api" / "migrations"
