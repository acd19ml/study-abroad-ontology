"""服务入口：加载投影、注册各模块的处理函数和路由（模块设计 web.md 第 1 节）。

运行：uv run uvicorn server.main:app --factory（DATABASE_URL 指向数据库）。
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import Any

from server.auth.grants import Grants
from server.projection import Projection
from server.redis import Store
from server.redis.limits import Slots
from server.registration import Registry, RegistryError
from server.scope import undeclared
from server.web import app as web_app

PROJECTION = Path(__file__).with_name("projection") / "data" / "projection.json"


_UNSET: Any = object()


def create_app(db_url: str | None = None, clock=None, projection: Projection | None = None, registry: Registry | None = None,
               fetch=None, llm_client=_UNSET, data_dir=None, ocr=_UNSET, ask=_UNSET, *, encoder=None, schools=None, store: Store | None = None, environment: str | None = None):
    """llm_client：大模型出口，缺省按环境变量配置（没配为 None）；测试传假实现。data_dir：上传文件的数据盘目录。
    encoder：定义检索的向量模型，由 app() 按环境变量给出；没有时只按字面检索。
    ask：问 AI 的模型与工具（server.ask_ai.Ask）；测试传假模型、假工具。
    schools：按校名索引的学校配置，默认读仓库中的配置。store：Redis，缺省按环境变量 REDIS_URL。
    environment：运行环境的名称，由 app() 和后台进程核对后传入。"""
    import json
    db_url = db_url or os.environ.get("DATABASE_URL", "postgresql://apply:apply-local@127.0.0.1:54329/apply")
    store = store or Store.from_env(db_url)
    if projection is None:
        projection = Projection.load(PROJECTION, expect_version=os.environ.get("MODEL_VERSION") or json.loads(PROJECTION.read_text(encoding="utf-8"))["version"])
    from server import application, control, files, llm, program_knowledge, ps, student_profile, tasks
    from server.application import api as application_api
    from server.ps import api as ps_api
    from server.files import api as files_api
    from server.activity import check_registry
    from server.program_knowledge import api as program_api
    from server.student_profile import api as student_api
    if llm_client is _UNSET:
        cfg = llm.Config.from_env()
        llm_client = llm.Llm(cfg, db_url, slots=Slots(store, "llm", llm.CONCURRENT).hold) if cfg else None
    data_dir = Path(data_dir or os.environ.get("DATA_DIR", Path(__file__).parent.parent / "var" / "data"))
    if registry is None:
        from server.page_store import Store as Snapshots
        registry = Registry()
        program_knowledge.register(registry, projection, fetch=fetch, clock=clock, schools=schools,
                                   snapshots=Snapshots(data_dir, db_url, clock), llm_client=llm_client, data_dir=data_dir)
        student_profile.register(registry, projection, clock=clock, llm_client=llm_client, db_url=db_url)
        application.register(registry, projection, clock=clock)
        ps.register(registry, projection, clock=clock)
    if registry.anchor is None:
        raise RegistryError("没有登记数据归属（Registry.belongs），不能按用户限定范围")
    if unclear := undeclared(projection, registry.anchor, registry.shared):
        raise RegistryError(f"归属不明的业务对象：{unclear}（既没有归属也没有用 Registry.shares 声明，或两者都有）")
    if registry.grants is None:
        registry.grants = Grants.load()
    if isinstance(llm_client, llm.Llm):
        llm_client.names = registry.hidden_names
    registry.grants.check(objects=projection.objects(), activities=registry.ids())
    app = web_app.build(db_url, projection, registry, clock, store, environment)
    for forget in (control.forgetter(app.state.clock), files.forget, tasks.forgetter(app.state.clock)):  # 文件要按任务找，在任务之前
        registry.forgets(forget)
    app.state.task_kinds |= {tasks.EXPIRE: tasks.expirer(app.state.clock), control.EXPIRE: control.expirer(app.state.clock)}
    app.state.daily_kinds |= {tasks.EXPIRE, control.EXPIRE}
    app.state.llm = llm_client
    app.state.data_dir = data_dir
    if ocr is _UNSET:
        from server.files import ocr as ocr_engine
        ocr = ocr_engine.from_env()
    files_api.mount(app, files.Deps(data_dir, projection.version, vision=llm_client, ocr=ocr))
    program_api.mount(app)
    student_api.mount(app)
    application_api.mount(app)
    ps_api.mount(app)
    from server.semantic import Semantic
    # 本次发布能否使用：注册了处理函数的业务活动（Q-245 第 5 项）
    app.state.semantic = Semantic(projection.semantic_index(), projection.version, released=set(registry.ids()),
                                  encoder=encoder, cache=data_dir / "definitions")
    from server import ask_ai
    from server.ask_ai import api as ask_api
    if ask is _UNSET:  # 配了大模型才能问 AI；工具与系统提示按投影和语义服务构造
        from server.ask_ai import tools as ask_tools
        ask = None if llm_client is None else ask_ai.Ask(
            chat=lambda run_id: llm_client.chat("ask_ai", run_id), context=getattr(getattr(llm_client, "config", None), "context", None),
            tools=ask_tools.build(app.state.query, app.state.semantic, app.state.db_url),
            system_prompt=ask_tools.system_prompt(app.state.query, app.state.semantic),
            describe_type=lambda t: ask_tools.describe_type(projection, t), semantic=app.state.semantic)
    ask_api.mount(app, ask)
    from server.notify import api as notify_api
    from server.observe import api as observe_api
    notify_api.mount(app)
    observe_api.mount(app)
    check_registry(projection, registry, program_knowledge.ACTIVITIES + student_profile.ACTIVITIES + application.ACTIVITIES + ps.ACTIVITIES)
    return web_app.finish(app)


def app():
    from server import environment
    from server.semantic.vectors import Encoder
    return create_app(environment=environment.ready(), encoder=Encoder.from_env())


def login(client, role: str):
    """测试与门禁用：以某角色登录，返回带会话的客户端（账号不存在时新建，密码随机）。"""
    import psycopg
    from fastapi.testclient import TestClient

    from server import auth
    cache = client.app.state.__dict__.setdefault("_test_clients", {})
    if role not in cache:
        name, password = f"gate-{role}", secrets.token_urlsafe(16)
        with psycopg.connect(client.app.state.db_url, autocommit=True) as c:
            auth.provide_user(c, name, role, password)
        t = TestClient(client.app, headers={"origin": "http://testserver"})
        t.post("/api/session", json={"login": name, "password": password}).raise_for_status()
        cache[role] = t
    return cache[role]
