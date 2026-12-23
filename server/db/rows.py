"""查询结果转成接口返回的取值。"""
from uuid import UUID


def json_value(v):
    if isinstance(v, UUID):
        return str(v)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if hasattr(v, "is_integer"):  # numeric：整数分值不带小数
        return int(v) if v == int(v) else float(v)
    return v


def rows(conn, sql, args, cols) -> list[dict]:
    return [{k: json_value(v) for k, v in zip(cols, r)} for r in conn.execute(sql, args)]
