from app.storage.snapshots import encode_cell, json_line


def portable_value(value: object) -> str | None:
    if isinstance(value, str) and len(value) > 4096:
        return None
    # A string token preserves big integers, float identity and Decimal scale in JavaScript.
    token = json_line(encode_cell(value)).decode("utf-8").rstrip("\n")
    return token if len(token) <= 4096 else None
