"""测试执行器用的假应用：不含业务内容。几个活动实现正确，另几个故意出错，看执行器能否拦下。"""
from pathlib import Path

import psycopg
from fastapi import Body, FastAPI, Header
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse

from server import registration
from server.activity import COMPUTE, ActivityRequest, Rejection, Row, Writes, invoke
from server.auth.grants import Grants
from server.projection import Projection

P = Projection.load(Path(__file__).with_name("fake_projection.json"), expect_version="fake-1")
USERS = {"consultant": "00000000-0000-0000-0000-000000000001", "operator": "00000000-0000-0000-0000-000000000002"}


class _Any(dict):
    """假应用中查询和对象的名称随测试而定：都要同一个查看权限。"""
    def get(self, key, default=None):
        return "t:read"

    def keys(self):
        return _Every()


class _Every(set):
    def __rsub__(self, other):
        return set()


def grants(p=P, read=()) -> Grants:
    """由假投影推出的授权表：consultant 能做假投影中的人工活动，并能查询；system 的只由后台执行。read：只要查看权限的接口。"""
    human = {i for i, a in p.activities().items() if a.raw.get("executor") == "human"}
    system = {i for i, a in p.activities().items() if a.raw.get("executor") == "system"} | {"act.t.pack", "act.t.pack_box", "act.t.queue_item"}  # 后三个人和后台都能执行
    ops = {i.rpartition(".")[2]: f"t:{i.rpartition('.')[2]}" for i in human}
    ops |= {i: "t:read" for i in read}
    return Grants({**{x: x for x in ops.values()}, "t:read": "看", "t:runs": "看运行"},
                  {"consultant": frozenset({*ops.values(), "t:read"}), "operator": frozenset({"t:runs"})}, ops, _Any(), _Any(),
                  frozenset({"me", "health", "session_login", "session_logout", "projection_labels"}), frozenset(system))


def Registry() -> registration.Registry:
    reg = registration.Registry()
    reg.grants = grants()
    return reg


STATUS = {"permission": 403, "precondition": 409, "missing_info": 409, "constraint": 422}


def build(db_url: str) -> FastAPI:
    app = FastAPI()
    reg = Registry()
    app.state.registry = reg

    def run(aid, target, inputs, role, after=None):
        with psycopg.connect(db_url, autocommit=True) as c:
            try:
                r = invoke(P, reg, ActivityRequest(aid, target, inputs, (USERS[role], role), "page"), c)
            except Rejection as ex:
                return JSONResponse({"kind": ex.kind, "activity_id": ex.activity_id, "rule_id": ex.rule_id,
                                     "failed": ex.failed}, status_code=STATUS[ex.kind])
            if after:
                after(c, r)
            return {"transition": r.transition, "events": r.events, "flags": r.flags,
                    "withheld": [list(w) for w in r.withheld]}

    # —— 由系统执行、经扩展点取数的（Q-236）：没有接口，执行器经任务处理函数执行 ——
    reg.provides("ext.t.measure", COMPUTE)(lambda inputs: {"盒子": {"容量": 1}})  # 真实实现；执行器换成按签名生成的假实现

    @reg.handles("act.t.measure_sys")
    def measure(ctx):
        out = ctx.extension("ext.t.measure")({"盒子": {}})["盒子"]
        return Writes(rows=[Row("box", ctx.request.target[1], {"capacity": ctx.projection.columns("盒子", out)["capacity"]})])

    @reg.handles("act.t.measure_bad")
    def measure_bad(ctx):
        out = ctx.extension("ext.t.measure")({"盒子": {}})["盒子"]
        return Writes(rows=[Row("box", ctx.request.target[1], ctx.projection.columns("盒子", out))])  # 连颜色也写了

    # —— 实现正确的 ——
    reg.handles("act.t.seal")(lambda ctx: Writes(rows=[Row("box", ctx.request.target[1], {"note": "封"})]))

    @app.post("/boxes/{id}/seal", operation_id="seal")
    def seal(id: int, x_role: str = Header()):
        return run("act.t.seal", ("盒子", id), {}, x_role)

    reg.handles("act.t.label_item")(lambda ctx: Writes(rows=[Row("item", ctx.request.target[1], {"label": "贴"})]))  # 策略的目标活动，由任务执行
    reg.handles("act.t.resize")(lambda ctx: Writes(rows=[Row("box", ctx.request.target[1], {"capacity": ctx.request.inputs["容量"]})]))

    # 逐项约束（Q-232）：正确的实现标明写的是哪一项；pack_raw 漏标，约束不起作用
    reg.handles("act.t.pack")(lambda ctx: Writes(rows=[Row(
        "box", ctx.request.target[1], {"note": ctx.request.inputs["部件"]}, item=(ctx.request.target, ctx.request.inputs["部件"]))]))
    reg.handles("act.t.pack_raw")(lambda ctx: Writes(rows=[Row("box", ctx.request.target[1], {"note": ctx.request.inputs["部件"]})]))

    @app.post("/boxes/{id}/pack", operation_id="pack")
    def pack(id: int, part: str = Body("lamp", embed=True, title="部件"), x_role: str = Header()):
        return run("act.t.pack", ("盒子", id), {"部件": part}, x_role)

    @app.post("/boxes/{id}/pack_raw", operation_id="pack_raw")
    def pack_raw(id: int, part: str = Body("lamp", embed=True, title="部件"), x_role: str = Header()):
        return run("act.t.pack_raw", ("盒子", id), {"部件": part}, x_role)

    @app.post("/boxes/{id}/resize", operation_id="resize")
    def resize(id: int, capacity: int = Body(embed=True, title="容量"), x_role: str = Header()):
        return run("act.t.resize", ("盒子", id), {"容量": capacity}, x_role)

    # 选填的备注收下了却没写：restyle 当作写了，refit 的接口没有这个字段
    for name in ("restyle", "refit"):
        reg.handles(f"act.t.{name}")(lambda ctx: Writes(rows=[Row("box", ctx.request.target[1], {"capacity": ctx.request.inputs["容量"]})]))

    @app.post("/boxes/{id}/restyle", operation_id="restyle")
    def restyle(id: int, capacity: int = Body(embed=True, title="容量"), note: str | None = Body(None, embed=True, title="备注"),
                x_role: str = Header()):
        return run("act.t.restyle", ("盒子", id), {"容量": capacity, "备注": note}, x_role)

    @app.post("/boxes/{id}/refit", operation_id="refit")
    def refit(id: int, capacity: int = Body(embed=True, title="容量"), x_role: str = Header()):
        return run("act.t.refit", ("盒子", id), {"容量": capacity}, x_role)

    reg.handles("act.t.make_box")(lambda ctx: Writes(rows=[Row("box", None, {"capacity": ctx.request.inputs["容量"]})]))

    @app.post("/boxes", operation_id="make_box")
    def make_box(capacity: int = Body(embed=True, title="容量"), x_role: str = Header()):
        return run("act.t.make_box", None, {"容量": capacity}, x_role)

    reg.handles("act.t.add_item")(lambda ctx: Writes(rows=[Row("item", None, {"box_id": ctx.request.target[1], "weight": 1})]))

    @app.post("/boxes/{id}/items", operation_id="add_item")
    def add_item(id: int, x_role: str = Header()):
        return run("act.t.add_item", ("盒子", id), {}, x_role)

    # 新建类活动：对象约束的值来自请求体
    reg.handles("act.t.name_item")(lambda ctx: Writes(rows=[Row("item", None, {"box_id": ctx.request.target[1],
                                                                               "label": ctx.request.inputs["名称"]})]))

    @app.post("/boxes/{id}/named-items", operation_id="name_item")
    def name_item(id: int = PathParam(title="盒子"), label: str = Body(embed=True, title="名称"), x_role: str = Header()):
        return run("act.t.name_item", ("盒子", id), {"名称": label}, x_role)

    # 顾问发起、系统执行（如提取背景事实）：接口只登记任务，活动由任务入口以系统身份执行
    reg.handles("act.t.queue_item")(lambda ctx: Writes(rows=[Row("item", None, {"box_id": ctx.request.target[1],
                                                                                "label": ctx.request.inputs["名称"]})]))

    @app.post("/boxes/{id}/queued-items", operation_id="queue_item", openapi_extra={"x-runs-as": "task"})
    def queue_item(id: int = PathParam(title="盒子"), label: str = Body(embed=True, title="名称"), x_role: str = Header()):
        return {"task": "登记任务（假应用不执行）"}

    # —— 故意出错的 ——
    @app.post("/boxes/{id}/relabel", operation_id="relabel")  # 绕过入口：不查权限和前置条件
    def relabel(id: int, x_role: str = Header()):
        with psycopg.connect(db_url, autocommit=True) as c:
            c.execute("UPDATE box SET note = 'x' WHERE id = %s", (id,))
        return {}

    def paint(ctx):  # 偷写后置结果以外的列
        ctx.conn.execute("UPDATE box SET color = 'blue' WHERE id = %s", (ctx.request.target[1],))
        return Writes(rows=[Row("box", ctx.request.target[1], {"note": "x"})])
    reg.handles("act.t.paint")(paint)

    @app.post("/boxes/{id}/paint", operation_id="paint")
    def paint_route(id: int, x_role: str = Header()):
        return run("act.t.paint", ("盒子", id), {}, x_role)

    def shout(ctx):  # 多发一个活动不产生的事件
        ctx.conn.execute("INSERT INTO event (event_id, object_table, object_pk, model_version) VALUES ('evt.t.extra', 'box', %s, 'x')",
                         (str(ctx.request.target[1]),))
        return Writes(rows=[Row("box", ctx.request.target[1], {"note": "x"})])
    reg.handles("act.t.shout")(shout)

    @app.post("/boxes/{id}/shout", operation_id="shout")
    def shout_route(id: int, x_role: str = Header()):
        return run("act.t.shout", ("盒子", id), {}, x_role)

    def dump(ctx):  # 删了后置结果没有声明的行
        ctx.conn.execute("DELETE FROM item WHERE id = (SELECT min(id) FROM item)")
        return Writes(rows=[Row("box", ctx.request.target[1], {"note": "x"})])
    reg.handles("act.t.dump")(dump)

    @app.post("/boxes/{id}/dump", operation_id="dump")
    def dump_route(id: int, x_role: str = Header()):
        return run("act.t.dump", ("盒子", id), {}, x_role)

    reg.handles("act.t.flip")(lambda ctx: Writes(rows=[Row("box", ctx.request.target[1], {"note": "x"})]))

    @app.post("/boxes/{id}/flip", operation_id="flip")  # 入口之后又把状态改回去
    def flip(id: int, x_role: str = Header()):
        return run("act.t.flip", ("盒子", id), {}, x_role,
                   after=lambda c, r: c.execute("UPDATE box SET status = 'open' WHERE id = %s", (id,)))

    return app
