import os
import tempfile

os.environ.setdefault("SHOPFORGE_DATABASE_URL", "postgresql://shopforge@127.0.0.1:5433/shopforge_test")
os.environ["SHOPFORGE_OBJECT_ROOT"] = tempfile.mkdtemp(prefix="shopforge-test-objects-")
os.environ["SHOPFORGE_WEB_DIST"] = "/nonexistent"
os.environ["SHOPFORGE_ALLOW_FAULT_INJECTION"] = "1"  # test-only: lets a release request key force one PDF export failure

import psycopg  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from shopforge_api.migrate import migrate  # noqa: E402
from shopforge_api.seed import seed  # noqa: E402
from shopforge_cad.runner import WarmRunner  # noqa: E402
from shopforge_cad.worker import claim, process  # noqa: E402
from shopforge_contracts.storage import LocalObjectStore  # noqa: E402

DSN = os.environ["SHOPFORGE_DATABASE_URL"]


@pytest.fixture(scope="session")
def runner():
    r = WarmRunner(pool=1)
    r.warm()
    yield r
    r.close()


@pytest.fixture(scope="session")
def drain(runner):
    store = LocalObjectStore(os.environ["SHOPFORGE_OBJECT_ROOT"])

    def _drain():
        with psycopg.connect(DSN, autocommit=True, row_factory=dict_row) as conn:
            while (item := claim(conn)) is not None:
                process(conn, store, runner, item)
    return _drain


@pytest.fixture()
def env(drain):
    migrate(DSN, reset=True)
    job_id = seed(DSN)
    drain()
    from shopforge_api import db
    from shopforge_api.main import app
    db.close()
    with psycopg.connect(DSN, autocommit=True) as conn:
        pan_id = str(conn.execute("SELECT id FROM jobs WHERE asset_label LIKE %s", ("%drip pan",)).fetchone()[0])
    with TestClient(app) as client:
        yield {"client": client, "job_id": job_id, "pan_id": pan_id, "drain": drain}


def auth(user):
    return {"Authorization": f"Bearer dev-{user}"}
