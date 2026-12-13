import io
import json

import numpy as np
import pandas as pd
import pytest
import test_exploration
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy import stats
from scipy.stats import mstats
from test_analytics import snapshot
from test_exploration import API, column, install, profile, version
from test_history import commit, review

from app.analytics.advanced import association, flags, pair, robust, sensitivity
from app.ingestion.samples import sample_bytes

browser = test_exploration.client


@given(
    st.lists(st.tuples(st.integers(-4, 4), st.integers(-4, 4)), min_size=2, max_size=65)
)
@settings(max_examples=80, derandomize=True, deadline=None)
def test_tie_reference(pairs):
    x, y = np.array(pairs, dtype=float).T
    for method, reference in [
        ("spearman", stats.spearmanr),
        ("kendall", stats.kendalltau),
    ]:
        result = pair(x, y, method)
        if np.ptp(x) and np.ptp(y):
            assert result.coefficient == pytest.approx(reference(x, y).statistic)
        else:
            assert result.coefficient is None


def test_reference_and_limits():
    x = np.array([1.0, 2, 4, 8, 8, 9, 10, 15, 20, 21, 23, 200, np.nan])
    y = np.arange(len(x), dtype=float)
    y[1] = np.inf
    ok = np.isfinite(x) & np.isfinite(y)
    result = pair(x, y)
    assert result.excluded == 2
    assert result.interval == pytest.approx(
        stats.pearsonr(x[ok], y[ok]).confidence_interval()
    )
    assert pair(x, y, "covariance").coefficient == pytest.approx(
        np.cov(x[ok], y[ok])[0, 1]
    )
    r = robust(x)
    x = x[:-1]
    assert r["skewness"] == pytest.approx(stats.skew(x, bias=False))
    assert r["excess kurtosis"] == pytest.approx(stats.kurtosis(x, bias=False))
    assert r["MAD"] == stats.median_abs_deviation(x)
    assert r["trimmed mean"] == pytest.approx(stats.trim_mean(x, 0.1))
    assert r["winsorized mean"] == pytest.approx(mstats.winsorize(x, limits=0.1).mean())
    assert flags(np.ones(16), "Modified Z") is None
    assert pair(x, x).interval is None
    assert pair(x[:3], x[:3][::-1]).interval is None
    assert robust(x[:2])["skewness"] is None
    huge = np.array([-1e308, 0, 1e308])
    assert pair(huge, -huge).coefficient == pytest.approx(-1)
    assert pair(huge, huge, "covariance").coefficient is None
    assert pair(huge, huge * 1e-308, "covariance").coefficient == pytest.approx(1e308)
    assert pair(np.arange(20001.0), np.arange(20001.0), "kendall").coefficient is None


def test_categorical():
    table = np.array([[12, 2, 8], [3, 12, 1]])
    rows = snapshot(
        *[
            (str(i), str(j))
            for (i, j), count in np.ndenumerate(table)
            for _ in range(count)
        ]
    )
    n = table.sum()
    phi = stats.chi2_contingency(table, correction=False).statistic / n
    assert association(rows.rows, 0, 1, False)["value"] == pytest.approx(
        np.sqrt((phi - 2 / (n - 1)) / (1 - 1 / (n - 1)))
    )
    assert association(
        snapshot(("a", 1), ("a", 2), ("b", 3), ("b", 4), ("b", None)).rows, 0, 1, True
    )["value"] == pytest.approx(0.8)


def test_housing_reference():
    frame = pd.read_csv(io.BytesIO(sample_bytes("housing-prices")))
    x, y = frame.floor_area_m2.to_numpy(float), frame.sale_price.to_numpy(float)
    keep = y != y.max()
    results = sensitivity(x, y, np.isnan(y))["scenarios"]
    print("Housing", results[:4])
    assert results[0]["pearson"] == pytest.approx(stats.pearsonr(x, y).statistic)
    assert results[0]["spearman"] == pytest.approx(stats.spearmanr(x, y).statistic)
    assert results[1]["changed"] == 1
    assert results[1]["pearson"] == pytest.approx(
        stats.pearsonr(x[keep], y[keep]).statistic
    )
    assert results[1]["pearson"] - results[0]["pearson"] > 0.15


def test_candidate_and_workbench(browser):
    data = install(
        browser,
        "synthetic.json",
        json.dumps(
            [
                {
                    "x": i,
                    "y": None if i == 1 else i * 2,
                    "group": "NA" if i < 3 else "other",
                }
                for i in range(1, 12)
            ]
        ).encode(),
    )
    x, y, g = [c["id"] for c in profile(browser, data)["column_summaries"]]
    preview = review(browser, data, "fill_missing", {"column_id": y, "method": "mean"})
    actual = commit(browser, data, preview)
    stats_after = column(browser, actual, y)["numeric"]
    for key in [
        "mean",
        "median",
        "sample_variance",
        "sample_standard_deviation",
        "q1",
        "q3",
    ]:
        metric = next(
            row
            for row in preview["impact"]
            if row["metric"] == "y / " + key.replace("_", " ")
        )
        assert metric["after"] == stats_after[key]
    policy = review(
        browser,
        actual,
        "set_missing_policy",
        {"column_id": g, "policy": {"tokens": ["NA"]}},
    )
    active = commit(browser, actual, policy)
    root = f"{API}/datasets/{active['id']}/analytics/"

    def get(route, **params):
        response = browser.get(
            root + route, params={"version_id": version(active), **params}
        )
        assert response.status_code == 200, response.text
        return response.json()

    before = profile(browser, active)
    assert get("missingness", column=g, measure=x)["rates"][2]["policy"] == 2
    assert get("sensitivity", x=x, y=y)["scenarios"][0]["pairs"] == 11
    assert get("association", method="eta", x=g, y=y)["pairs"] == 9
    assert (
        get("correlation", column_ids=[x, y], method="kendall")["method"] == "kendall"
    )
    assert profile(browser, active) == before
