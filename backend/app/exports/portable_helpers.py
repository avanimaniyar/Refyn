"""Small, fixed helpers copied into portable exports. No generated expressions."""

import json
import re
import unicodedata
from datetime import datetime
from decimal import Decimal, DecimalException, localcontext
from statistics import median

import pandas as pd


def load_frame(path, kind, options, names):
    if kind == "json":
        with open(path, encoding="utf-8-sig") as stream:
            rows = json.load(stream, parse_float=Decimal)
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ValueError("Expected a JSON array of flat records")
        frame = pd.DataFrame(rows, dtype=object)
    else:
        header = options["header_row"]
        kwargs = {
            "dtype": object,
            "header": None if header is None else header - 1,
            "na_filter": False,
        }
        if header is None:
            kwargs["names"] = names
        if kind == "csv":
            frame = pd.read_csv(
                path,
                sep=options["delimiter"],
                encoding=options["encoding"],
                skip_blank_lines=False,
                **kwargs,
            )
        else:
            frame = pd.read_excel(path, sheet_name=options["sheet"] or 0, **kwargs)
    if list(frame.columns) != names:
        raise ValueError("Input schema does not match the recorded import")
    return frame.astype(object).where(frame.notna(), None)


def gap(value, policy):
    return (
        value is None
        or isinstance(value, str)
        and (
            (policy.get("empty") and value == "")
            or (policy.get("whitespace") and value.isspace())
            or value in policy.get("tokens", [])
        )
    )


def statistic(values, method):
    if method == "mode":
        counts = pd.Series(values, dtype=object).value_counts()
        if len(counts) > 1 and counts.iloc[0] == counts.iloc[1]:
            return None
        return counts.index[0]
    numbers = [Decimal(str(v)) for v in values]
    with localcontext() as ctx:
        ctx.prec = 34
        return median(numbers) if method == "median" else sum(numbers) / len(numbers)


def fill_groups(frame, p, policies):
    key = p["column_id"]
    buckets = {}
    valid = []
    groups = []
    gaps = []
    for row in frame.to_dict("records"):
        group = tuple(
            None if gap(row[k], policies.get(k, {})) else row[k] for k in p["groups"]
        )
        if None in group and p["missing_keys"] != "include":
            group = None
        groups.append(group)
        gaps.append(bool(gap(row[key], policies.get(key, {}))))
        if not gaps[-1]:
            valid.append(row[key])
            if group is not None:
                buckets.setdefault(group, []).append(row[key])

    def fit(values):
        return statistic(values, p["method"]) if len(values) >= p["minimum"] else None

    fitted = {g: fit(v) for g, v in buckets.items()}
    fallback = fit(valid) if p["fallback"] == "global" else None
    result = list(frame[key])
    for i, g in enumerate(groups):
        if not gaps[i] or (g is None and p["missing_keys"] == "leave"):
            continue
        value = fitted.get(g)
        if value is None:
            if p["fallback"] == "leave":
                continue
            if fallback is None:
                raise ValueError("Insufficient group or tied mode")
            value = fallback
        result[i] = value
    frame[key] = pd.Series(result, index=frame.index, dtype=object)
    if p.get("indicator"):
        frame[p["indicator"]] = gaps


def feature(frame, p, policies):
    method = p["method"]
    fit = p.get("fitted") or {}
    keys = [p["column_id"]]
    if method == "combine":
        keys += p["additional"]
    elif p.get("other"):
        keys.append(p["other"])
    labels = fit.get("labels", [])
    size = (
        len(labels)
        if method == "one_hot"
        else p.get("parts", 2)
        if method == "split"
        else 1
    )
    names = (
        [p["name"] + "_" + str(i + 1) for i in range(size)]
        if method in ("split", "one_hot")
        else [p["name"]]
    )

    def compute(values):
        v = values[0]
        if method in ("one_hot", "ordinal", "frequency"):
            k = labels.index(v)
            if method == "one_hot":
                return [int(i == k) for i in range(size)]
            return [
                k
                if method == "ordinal"
                else Decimal(fit["counts"][k]) / Decimal(fit["total"])
            ]
        if method in ("year", "month", "day", "weekday"):
            day = datetime.fromisoformat(str(v))
            return [
                {
                    "year": day.year,
                    "month": day.month,
                    "day": day.day,
                    "weekday": day.isoweekday(),
                }[method]
            ]
        if method == "combine":
            return [p.get("delimiter", "").join(map(str, values))]
        if method in (
            "length",
            "remove_prefix",
            "remove_suffix",
            "split",
            "substring",
            "whitespace",
            "unicode",
            "regex_extract",
            "regex_replace",
        ):
            if not isinstance(v, str):
                raise ValueError("Expected text")
            if method == "split":
                parts = v.split(p["delimiter"], size - 1)
                return parts + [None] * (size - len(parts))
            start = p.get("start", 0)
            return [
                {
                    "length": lambda: len(v),
                    "remove_prefix": lambda: v.removeprefix(p["delimiter"]),
                    "remove_suffix": lambda: v.removesuffix(p["delimiter"]),
                    "substring": lambda: v[start : start + p.get("length", 1)],
                    "whitespace": lambda: " ".join(v.split()),
                    "unicode": lambda: unicodedata.normalize(
                        p.get("normalization", "NFC"), v
                    ),
                    "regex_extract": lambda: re.search(p["pattern"], v).group(),
                    "regex_replace": lambda: re.sub(
                        p["pattern"], lambda _: p.get("replacement", ""), v
                    ),
                }[method]()
            ]
        x = Decimal(str(v))
        if method in ("standard", "robust", "minmax"):
            return [(x - Decimal(fit["center"])) / Decimal(fit["spread"])]
        if method in ("quantile", "equal_width"):
            return [1 + sum(x > Decimal(edge) for edge in fit["edges"])]
        if method in ("sqrt", "log"):
            if x < 0 or (method == "log" and x == 0):
                raise ValueError("Invalid domain")
            return [x.sqrt() if method == "sqrt" else x.ln()]
        y = Decimal(str(values[1] if len(values) > 1 else p["constant"]))
        if method == "condition":
            ok = {
                "gt": x > y,
                "ge": x >= y,
                "lt": x < y,
                "le": x <= y,
                "eq": x == y,
                "ne": x != y,
            }[p.get("comparison", "gt")]
            return [p.get("yes", "Yes") if ok else p.get("no", "No")]
        return [
            {
                "add": lambda: x + y,
                "subtract": lambda: x - y,
                "multiply": lambda: x * y,
                "divide": lambda: x / y,
                "percentage": lambda: x / y * 100,
            }[method]()
        ]

    output = []
    with localcontext() as ctx:
        ctx.prec = 34 if p.get("allow_rounding") else 1100
        for values in frame[keys].itertuples(index=False, name=None):
            if any(
                gap(v, policies.get(k, {})) for k, v in zip(keys, values, strict=True)
            ):
                output.append([None] * size)
                continue
            try:
                output.append(compute(values))
            except (DecimalException, ValueError, AttributeError, TypeError):
                if p.get("failures") != "null":
                    raise
                output.append([None] * size)
    frame[names] = pd.DataFrame(output, index=frame.index, columns=names, dtype=object)
