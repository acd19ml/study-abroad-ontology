"""5 张权限表的识别与读取，三个脚本共用。"""
import csv
import io
import re
from pathlib import Path

# 具备全部关键列才认定为该表
KEYS = {
    "角色": ["角色编码", "角色名称", "角色类型"],
    "功能点": ["功能点编码", "功能点名称", "应用服务编码"],
    "权限点": ["部署单元编码", "权限点类型", "资源编码", "操作编码"],
    "角色功能关系": ["角色编码", "功能点编码"],
    "功权关系": ["功能点编码", "权限点部署单元名称", "权限点类型", "权限点资源编码", "权限点操作编码"],
}
HEADER_WITHIN = 5  # 表头最多出现在前几条记录

ROLE_CODE = re.compile(r"[A-Za-z][\w.\-]*", re.A)


def column(name):
    return name.strip().lstrip("*＊").strip()


def decode(data):
    """文本内容；二进制（含改了后缀的 Excel）返回 None。"""
    if data[:2] == b"PK" or b"\0" in data:
        return None
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return None


def records(text):
    return list(csv.reader(io.StringIO(text, newline=""), strict=True))


def identify(rows):
    """返回（表名, 表头位置, 疑似表名）。列名对上一部分的只给疑似。"""
    suspect = None
    for i, row in enumerate(rows[:HEADER_WITHIN]):
        names = {column(c) for c in row}
        # 列多的先比：关系表的关键列可能被别的表包含
        for table, keys in sorted(KEYS.items(), key=lambda kv: -len(kv[1])):
            hit = sum(k in names for k in keys)
            if hit == len(keys):
                return table, i, None
            if hit >= 2:
                suspect = suspect or table
    return None, None, suspect


class Table:
    """一张表。rows 为（记录号, 单元格列表），记录号从 1 开始，含表头；空行不算数据。"""

    def __init__(self, path):
        text = decode(Path(path).read_bytes())
        if text is None:
            raise SystemExit(f"不是文本表格：{path}")
        try:
            rows = records(text)
        except csv.Error as e:
            raise SystemExit(f"无法解析 {path}：{e}")
        self.kind, head, _ = identify(rows)
        if self.kind is None:
            raise SystemExit(f"缺少关键列：{path}")
        self.path = Path(path)
        self.columns = [column(c) for c in rows[head]]
        self.rows = [(i + 1, r) for i, r in enumerate(rows) if i > head and any(c.strip() for c in r)]

    def get(self, row, name):
        """该列的值；没有这一列返回空。"""
        return row[self.columns.index(name)].strip() if name in self.columns else ""


def restore_role(table, row):
    """返回（还原后的行, 是否还原）；不能确定时返回（None, 原因）。原因中不带单元格内容。"""
    name, moved = table.columns.index("角色名称"), False
    if not row[name].strip():
        if name != 0:
            return None, "角色名称为空"
        row, moved = row[1:] + [""], True  # 内容整体右移了一格
    problems = []
    if not table.get(row, "角色名称"):
        problems.append("角色名称为空")
    if not ROLE_CODE.fullmatch(table.get(row, "角色编码")):
        problems.append("角色编码不像编码")
    if "ROLE" not in table.get(row, "角色类型").upper():
        problems.append("角色类型不像类型")
    if "角色状态" in table.columns and not 0 < len(table.get(row, "角色状态")) <= 10:
        problems.append("角色状态不像状态")
    if problems:
        return None, ("首列为空，按右移一格还原后仍不合理：" if moved else "单元格内容与列名不符：") + "、".join(problems)
    return row, moved


def deleted(value):
    """True、False；空为 None；其他取值返回原文。"""
    v = value.strip()
    return {"是": True, "Y": True, "否": False, "N": False, "": None}.get(v.upper(), v)


def permission_code(table, row):
    names = (["部署单元编码", "权限点类型", "资源编码", "操作编码"] if table.kind == "权限点"
             else ["权限点部署单元名称", "权限点类型", "权限点资源编码", "权限点操作编码"])
    parts = [table.get(row, n) for n in names]
    return "$".join(parts) if all(parts) else None
