"""每个测试用一个新建的空库，测完删除。连接 docker-compose.yml 中的 PostgreSQL。"""
import os
import uuid

import psycopg
import pytest

ADMIN_URL = os.environ.get("TEST_DATABASE_ADMIN_URL", "postgresql://apply:apply-local@127.0.0.1:54329/apply")


@pytest.fixture
def empty_db():
    name = "test_" + uuid.uuid4().hex[:12]
    with psycopg.connect(ADMIN_URL, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{name}"')
    url = ADMIN_URL.rsplit("/", 1)[0] + "/" + name
    try:
        yield url
    finally:
        with psycopg.connect(ADMIN_URL, autocommit=True) as c:
            c.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
