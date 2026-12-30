"""检查“读模型运行的代码”中没有业务内容（ADR 0003 第 1 节）。

业务内容：元素 ID、成员编号、元素与成员名称、取值名称、业务术语及别名。
这些都从模型读出，不在代码里维护清单。用法：python3 scripts/check_no_business.py <文件或目录> ...
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "model"))
import validate as V  # noqa: E402

# 通用词：元模型的类型名、字段名、通用取值，以及恰好与模型中名称相同的日常用词。
# 只在确认它在代码里是通用含义时才加进来，并写明原因。
GENERIC = {"是", "否", "状态", "名称", "内容", "来源", "未知", "其他", "文本", "日期", "数值", "列表", "枚举", "引用", "角色", "说明",
           "类别",    # 关系类别、规则类别
           "匹配度",  # 检索结果的匹配分数
           "可用",    # “可用概念示例”
           "英文", "中文",  # 分词时的字符类别
           "方向",    # 关系探索的方向参数
           "变化",    # 描述里的日常用词“某类变化”
           "系统",    # 执行者类型（元模型的人、agent、系统，Q-142），以及“系统提示词”“系统判定”
           "时间",    # 元模型的属性类型（精确到时刻），不是某个对象的“时间”属性
           "编号",    # 元素编号、成员编号、取值编号（元模型用语）；Q-158 起也是背景事实的标识属性名
           "版本",    # 模型版本（ADR 0003 第 4 节）；Q-158 起也是 PS 编写标准、客户材料的标识属性名
           "原因",    # 日志、拦截说明中的日常用词；Q-285 起也是递交记录改正的属性名
           "包含", "属于", "依据", "适用", "用于", "使用", "参考", "影响",  # 对象关系的名称写成动词（元模型标准第 5 节），都是日常用词
           "提交",    # 提交事务、提交表单、提交代码；Q-335 起也是“递交”的别名，“递交”仍然检查
           "分支"}    # git 分支（评测分支）；Q-158 起也是项目要求的标识属性名


def vocabulary():
    els = V.load()
    ids, words = set(), set()
    for i, e in els.items():
        ids.add(i)
        if e.get("name"):
            words.add(e["name"])
        for a in e.get("attributes") or []:
            words.add(a["name"])
            if a.get("key"):
                ids.add(f"{i}/{a['key']}")
            words.update(a.get("values") or [])
        st = e.get("states") or {}
        words.update(st.get("values") or [])
        if e["_type"] == "fact":
            words.update(e.get("values") or [])
        for al in e.get("aliases") or []:
            words.add(al)
    words = {w for w in words if isinstance(w, str) and len(w) >= 2 and w not in GENERIC}
    return ids, words


def scan(paths):
    _, words = vocabulary()
    ctxs = sorted({i.split(".")[1] for i in V.load() if i.count(".") >= 1 and "/" not in i})  # 模型中实际的上下文名
    id_re = re.compile(r"\b%s\.(?:%s)\b(?:\.[a-z0-9_]+)?" % (V.PREFIX, "|".join(map(re.escape, ctxs))))
    hits = []
    for p in paths:
        files = [p] if p.is_file() else sorted(p.rglob("*.py")) + sorted(p.rglob("*.ts")) + sorted(p.rglob("*.tsx")) + sorted(p.rglob("*.go"))
        for f in files:
            if "test" in f.name:
                continue
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                s = line.lstrip()
                line = "" if s.startswith(("#", "//")) else line.split("  # ")[0].split(" // ")[0]  # 注释不算
                found = {m.group(0) for m in id_re.finditer(line)}
                found |= {w for w in words if w in line}
                for w in sorted(found):
                    hits.append(f"{f.relative_to(ROOT)}:{n}: {w}")
    return hits


if __name__ == "__main__":
    hits = scan([Path(a).resolve() for a in sys.argv[1:]])
    for h in hits:
        print(h)
    print(f"业务内容 {len(hits)} 处")
    sys.exit(1 if hits else 0)
