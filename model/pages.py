"""采集页面（Q-340）：地址、名称和入口权限取自前端的页面清单 web/src/pages/pages.json，
页面提供哪些业务活动，由清单中写明的代码文件里出现的活动编号得出。

共用组件里的活动，由清单把这个文件列给用到它的页面；不沿引用自动推，否则会带出页面上没有的操作。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ACTIVITY = re.compile(r"\bact\.[a-z_]+\.[a-z0-9_]+")


def collect(src: Path, reachable: set[str], permissions: set[str], excused: dict[str, str] | None = None) -> tuple[list[dict], list[str]]:
    """（页面，对不上的说明）。src：前端代码目录；reachable：有接口的业务活动；excused：确实没有页面的活动和原因。"""
    here, out, wrong, listed, offered = src / "pages", [], [], set(), set()
    for x in json.loads((here / "pages.json").read_text(encoding="utf-8")):
        address = re.sub(r"/:\w+\?", "", x["path"]) or "/"
        if x["needs"] not in permissions:
            wrong.append(f"页面 {address} 需要的权限点 {x['needs']} 不在授权表中")
        acts = set()
        for name in x["files"]:
            f = (here / f"{name}.tsx").resolve()
            if not f.is_file():
                wrong.append(f"页面 {address} 的文件 {name} 不存在")
                continue
            listed.add(f)
            acts |= set(ACTIVITY.findall(f.read_text(encoding="utf-8")))
        if not x.get("name"):
            wrong.append(f"页面 {address} 没有名称")
        offered |= acts
        out.append({"address": address, "name": x.get("name", ""), **({"menu": x["menu"]} if x.get("menu") else {}), "needs": x["needs"],
                    "activities": sorted(acts)})
    for f in sorted(src.rglob("*.tsx")):
        if ".test." not in f.name and f.resolve() not in listed and ACTIVITY.search(f.read_text(encoding="utf-8")):
            wrong.append(f"{f.relative_to(src)} 写了业务活动，没有登记在任何页面中")
    said = excused or {}
    wrong += [f"业务活动 {a} 有接口，没有页面提供它" for a in sorted(reachable - offered - said.keys())]
    wrong += [f"业务活动 {a} 已有页面或没有接口，删掉没有页面的说明" for a in sorted(said.keys() - (reachable - offered))]
    return out, wrong
