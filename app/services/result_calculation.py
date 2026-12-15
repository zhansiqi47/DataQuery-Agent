import json
import re
from decimal import Decimal

PREVIOUS_SUM = re.compile(r"对上一轮结果中的「([^「」]+)」求和[。？?]?")

MAX_SNAPSHOT_ROWS = 1000
MAX_SNAPSHOT_BYTES = 1024 * 1024


def encode_snapshot(rows: list[dict]) -> str | None:
    if len(rows) > MAX_SNAPSHOT_ROWS:
        return None

    numeric_columns = []
    if rows:
        for column in rows[0]:
            values = [
                row[column] for row in rows
                if row.get(column) is not None
            ]
            if values and all(
                isinstance(value, (int, float, Decimal))
                and not isinstance(value, bool)
                for value in values
            ):
                numeric_columns.append(column)

    try:
        payload = json.dumps(
            {"rows": rows, "numeric_columns": numeric_columns},
            ensure_ascii=False,
            default=str,
            allow_nan=False,
        )
    except ValueError:
        return None

    if len(payload.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
        return None
    return payload


def sum_snapshot(payload_json: str, column: str) -> Decimal:
    payload = json.loads(payload_json, parse_float=Decimal)
    rows = payload["rows"]

    if not rows:
        raise ValueError("上一轮查询没有返回数据。")
    if column not in payload["numeric_columns"]:
        raise ValueError(f"上一轮结果中没有可求和的「{column}」列。")

    values = [
        Decimal(str(row[column])) for row in rows
        if row.get(column) is not None
    ]
    if not all(value.is_finite() for value in values):
        raise ValueError(f"「{column}」列包含无法计算的数值。")

    return sum(values, Decimal("0"))