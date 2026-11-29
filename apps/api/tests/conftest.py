import os
from pathlib import Path

# Must be set before app modules import: settings (and so alembic + app.tasks)
# read DATABASE_URL once at import time.
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://ccos:ccos@localhost:5433/ccos_test"
)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

import asyncpg  # noqa: E402
import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from alembic import command  # noqa: E402
from app.core.auth import Tenant, get_tenant  # noqa: E402
from app.core.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ORG_A = Tenant(user_id="user_a", org_id="org_a", org_role="org:admin")
ORG_B = Tenant(user_id="user_b", org_id="org_b", org_role="org:admin")


@pytest.fixture(scope="session", autouse=True)
def _migrated_db():
    """Create ccos_test if missing, then Alembic upgrade head once per session."""
    import asyncio

    url = make_url(TEST_DATABASE_URL)

    async def ensure_db():
        conn = await asyncpg.connect(
            user=url.username,
            password=url.password,
            host=url.host,
            port=url.port,
            database="postgres",
        )
        try:
            if not await conn.fetchval("SELECT 1 FROM pg_database WHERE datname=$1", url.database):
                await conn.execute(f'CREATE DATABASE "{url.database}"')
        finally:
            await conn.close()

    asyncio.run(ensure_db())
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    command.upgrade(cfg, "head")


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def db(session_factory):
    async with session_factory() as session:
        yield session


@pytest.fixture
def as_org():
    """Switch the authenticated tenant: ``as_org(ORG_B)``."""

    def switch(tenant: Tenant) -> None:
        app.dependency_overrides[get_tenant] = lambda: tenant

    switch(ORG_A)
    yield switch
    app.dependency_overrides.pop(get_tenant, None)


@pytest_asyncio.fixture
async def client(session_factory, as_org):
    async def override_db():
        async with session_factory() as session:
            yield session
            await session.commit()

    app.dependency_overrides[get_db] = override_db
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.pop(get_db, None)
