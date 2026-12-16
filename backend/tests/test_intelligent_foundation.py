import json
from datetime import date
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
import test_exploration
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy.stats import describe, pearsonr
from test_cleaning import fixture, run, values
from test_exploration import API, install, profile, version
from test_exports import applied, navigate, options

from app.analytics.relationships import pearson
from app.exploration.profiling import numeric_profile
from app.ingestion.inference import infer
from app.quality.detectors import detect_column
from app.value_parsing import date_formats, parse_number_text


def test_reference_statistics_and_pairwise_correlation():
    valid = np.array([1.25, -2, 8.125, 6, 10, -0.75])
    expected = describe(valid)
    actual = numeric_profile([*valid.tolist(), "unparseable"])
    assert actual.mean == pytest.approx(expected.mean)
    assert actual.sample_variance == pytest.approx(expected.variance)
    assert actual.invalid == 1
    x = np.array([1, np.nan, 4, 8, 6, 9], dtype=float)
    y = np.array([8, 6, 4, np.inf, 3, 0], dtype=float)
    mask = np.isfinite(x) & np.isfinite(y)
    result = pearson(x, y)
    assert result.pairs == mask.sum() and result.coefficient == pytest.approx(
        pearsonr(x[mask], y[mask]).statistic
    )


@given(st.integers(-(10**30), 10**30), st.integers(0, 9999))
@settings(max_examples=80, derandomize=True)
def test_explicit_locales_preserve_decimal_scale(whole, cents):
    sign = "-" if whole < 0 else ""
    grouped = f"{abs(whole):,}".replace(",", ".")
    result = parse_number_text(f"{sign}€{grouped},{cents:04}", "de_DE", currency="€")
    assert result.as_tuple() == Decimal(f"{whole}.{cents:04}").as_tuple()


@given(st.dates(min_value=date(1900, 1, 1)), st.sampled_from(["-", ".", "/"]))
@settings(max_examples=50, derandomize=True)
def test_detected_date_format_can_convert(day, separator):
    text = separator.join(map(str, (day.day, day.month, day.year)))
    assert "dmy" in date_formats(text)
    converted = run(
        fixture([text], kinds=("text",)),
        "parse_format_date",
        method="parse_date",
        format="dmy",
        flexible_date=True,
    )
    assert values(converted) == [day]


def test_ambiguous_dates_and_dominant_types_keep_stored_values():
    source = pd.DataFrame(
        {
            "units": ["1", "2", "3", "??", "4"],
            "event": ["1.2.2025", "22/2/2025", "23/2/2025", "??", "24/2/2025"],
            "postal_code": ["0012", "0013", "0014", "0015", "0016"],
            "price": ["€1.234,50", "(€2.345,60)", "€3.456,70", "err", "€4.567,80"],
        }
    )
    columns, _ = infer(source)
    assert columns[0].type_evidence.dominant_type == "integer"
    assert columns[0].type_evidence.incompatible == 1
    assert columns[1].type_evidence.dominant_type == "date"
    assert columns[1].type_evidence.ambiguous == 1
    assert columns[2].type_evidence.role == "identifier"
    assert columns[3].type_evidence.ambiguous == 4
    assert source.iloc[0].tolist() == ["1", "1.2.2025", "0012", "€1.234,50"]
    base, schema = fixture(["1.2.2025", "31/01/2025"], kinds=("text",))
    flags = detect_column(base.rows, 0, schema[0]).candidates
    assert [
        row.id
        for item in flags
        if item.subtype == "ambiguous_date"
        for row in item.rows
    ] == [base.rows[0].id]
    assert values(run((base, schema), "convert_type", target="date")) == [
        "1.2.2025",
        "31/01/2025",
    ]


def test_currency_percent_accounting_and_leading_zero_need_explicit_options():
    data = fixture(["(€1.234,50)", "2,125%", "0042", "$2,00", "1,234"], kinds=("text",))
    result = run(
        data,
        "convert_type",
        target="decimal",
        failures="preserve",
        numeric_locale="de_DE",
        currency="€",
        percent="fraction",
        accounting=True,
    )
    assert values(result) == [
        Decimal("-1234.50"),
        Decimal("0.02125"),
        "0042",
        "$2,00",
        Decimal("1.234"),
    ]
    assert result.execution.columns[0].type_source == "confirmed"
    assert parse_number_text("1,234", "plain") is None
    assert parse_number_text("1,234", "en_US") == Decimal(1234)
    assert parse_number_text("1,234", "de_DE") == Decimal("1.234")


def test_ambiguous_decimal_requires_explicit_locale():
    data = fixture(["1.234"], kinds=("text",))
    assert infer(pd.DataFrame({"price": ["1.234"]}))[0][0].type_evidence.ambiguous == 1
    assert values(run(data, "convert_type", target="decimal")) == ["1.234"]
    for locale, expected in [("plain", "1.234"), ("de_DE", "1234")]:
        assert values(
            run(data, "convert_type", target="decimal", numeric_locale=locale)
        ) == [Decimal(expected)]


def test_literal_category_and_exact_mode_without_row_ids():
    result = run(
        fixture(["é", "e", "é"], kinds=("categorical",)),
        "map_categories",
        mappings=[
            {"source_text": "é", "target": {"kind": "text", "value": "accented"}}
        ],
    )
    assert values(result) == ["accented", "e", "accented"]
    filled = run(
        fixture([1, "1", None], kinds=("mixed",)),
        "fill_missing",
        method="mode",
        mode_value='"1"',
    )
    assert values(filled) == [1, "1", "1"]


foundation_client = test_exploration.client


def test_versioned_policy_preserves_storage_and_reads_consistently(foundation_client):
    client = foundation_client
    source = json.dumps(
        [
            {"value": 12, "label": ""},
            {"value": 14, "label": " "},
            {"value": 16, "label": "—"},
            {"value": 18, "label": "Open"},
            {"value": 20, "label": None},
            {"value": 22},
        ]
    ).encode()
    first = install(client, "synthetic.json", source)
    dataset_id = first["id"]
    label = options(client, first)["columns"][1]["id"]
    assert profile(client, first)["missing_cells"] == 2
    second = applied(
        client,
        first,
        "set_missing_policy",
        {
            "column_name": "label",
            "policy": {"empty": True, "whitespace": True, "tokens": ["—"]},
        },
    )
    assert second["active_version"]["number"] == "V02"
    root = f"{API}/datasets/{dataset_id}"
    params = {"version_id": version(second)}
    overview = profile(client, second)
    assert (
        overview["physical_missing_cells"],
        overview["policy_missing_cells"],
        overview["missing_cells"],
    ) == (2, 3, 5)
    quality = client.get(root + "/quality", params=params).json()
    assert quality["missing_cells"] == 5 and quality["policy_missing_cells"] == 3
    assert (
        next(item for item in quality["issues"] if item["subtype"] == "policy_missing")[
            "affected"
        ]
        == 3
    )
    categories = client.get(
        root + "/analytics/categories", params={**params, "column_id": label}
    ).json()
    assert categories["missing"] == 5 and categories["denominator"] == 1
    export = client.get(root + "/exports/data", params={**params, "format": "json"})
    assert export.json() == json.loads(source)
    undone = navigate(client, second, "undo").json()
    assert profile(client, undone)["missing_cells"] == 2
    redone = navigate(client, undone, "redo").json()
    assert profile(client, redone)["missing_cells"] == 5
