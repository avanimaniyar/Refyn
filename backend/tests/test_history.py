from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from fastapi.testclient import TestClient
from test_exploration import API, MUTATION, install
from test_storage_sessions import token
from test_transformations import (
    ENDPOINT,
    action,
    current,
    error,
    options,
    preview,
    target,
)

from app.main import create_app


def history_path(dataset):
    return f"{API}/datasets/{dataset['id']}/history"


def navigate(client, dataset, direction, **extra):
    return client.post(
        f"{history_path(dataset)}/{direction}",
        headers=MUTATION,
        json={
            **target(dataset),
            "history_revision": dataset["history_revision"],
            **extra,
        },
    )


def commit(client, dataset, reviewed, approve=False):
    response = client.post(
        f"{ENDPOINT}/apply",
        headers=MUTATION,
        json={
            **target(dataset),
            "preview_id": reviewed["preview_id"],
            "approve_redo_discard": approve,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["dataset"]


def review(client, dataset, operation, parameters):
    response = client.post(
        f"{ENDPOINT}/preview",
        headers=MUTATION,
        json={
            **target(dataset),
            "operation": operation,
            "parameters": parameters,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_navigation_boundaries_concurrency_and_atomic_preview_discard(
    tmp_path, monkeypatch
):
    with TestClient(create_app(tmp_path / "workspace")) as client:
        client.post(f"{API}/sessions", headers=MUTATION)
        original = install(client, "sample.csv", b"amount,label\n2,A\n")
        error(navigate(client, original, "undo"), 409, "HISTORY_BOUNDARY")
        error(navigate(client, original, "redo"), 409, "HISTORY_BOUNDARY")
        two = commit(client, original, preview(client, original, "Price"))
        three = commit(client, two, preview(client, two, "Cost"))
        waiting = preview(client, three, "Total")
        error(navigate(client, three, "undo"), 409, "PENDING_PREVIEW")
        error(
            navigate(client, three, "undo", discard_preview_id="a" * 32),
            409,
            "PENDING_PREVIEW",
        )
        store = client.app.state.import_store
        path = store.owners[token(client)].active.path
        saved = (path / "dataset.json").read_bytes()

        def fail(*args):
            raise OSError("injected publication failure")

        with monkeypatch.context() as patch:
            patch.setattr(store.versions, "publish", fail)
            error(
                navigate(
                    client, three, "undo", discard_preview_id=waiting["preview_id"]
                ),
                500,
                "STORAGE_UNAVAILABLE",
            )
        assert current(client, three) == waiting
        assert (path / "dataset.json").read_bytes() == saved
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda _: navigate(
                        client, three, "undo", discard_preview_id=waiting["preview_id"]
                    ),
                    range(2),
                )
            )
        assert sorted(result.status_code for result in results) == [200, 409]
        moved = next(result.json() for result in results if result.status_code == 200)
        assert moved["active_version"] == two["active_version"]
        assert current(client, moved) is None
        back = navigate(client, moved, "undo").json()
        assert back["active_version"] == original["active_version"] and back["can_redo"]
        forward = navigate(client, back, "redo").json()
        latest = navigate(client, forward, "redo").json()
        assert (
            latest["active_version"] == three["active_version"]
            and not latest["can_redo"]
        )
        error(navigate(client, three, "undo"), 409, "STALE_HISTORY")
        error(action(client, latest, waiting), 409, "PREVIEW_DISCARDED")
        assert len(list((path / "versions").iterdir())) == 3


def test_branch_approval_quota_failure_monotonicity_and_restore(tmp_path, monkeypatch):
    with TestClient(create_app(tmp_path / "workspace")) as client:
        client.post(f"{API}/sessions", headers=MUTATION)
        raw = b'[{"amount":2.500,"label":null},{"amount":1},{"amount":"2.500","label":""}]'
        original = install(client, "sample.json", raw)
        store = client.app.state.import_store
        path = store.owners[token(client)].active.path
        initial = path / "versions" / target(original)["version_id"] / "snapshot.jsonl"
        original_bytes = initial.read_bytes()
        assert not review(client, original, "restore_original", {})["has_changes"]
        two = commit(client, original, preview(client, original, "Price"))
        three = commit(client, two, preview(client, two, "Cost"))
        back = navigate(client, three, "undo").json()
        discarded = preview(client, back, "Discarded")
        assert discarded["redo_versions"] == 1
        assert action(client, back, discarded, "discard").status_code == 204
        assert client.get(history_path(back)).json()["dataset"]["can_redo"]
        fresh = preview(client, back, "New branch")
        error(action(client, back, fresh), 409, "REDO_APPROVAL_REQUIRED")
        body = {
            **target(back),
            "preview_id": fresh["preview_id"],
            "approve_redo_discard": True,
        }
        with monkeypatch.context() as patch:
            patch.setattr(store.files, "limits", replace(store.limits, versions=2))
            error(
                client.post(f"{ENDPOINT}/apply", headers=MUTATION, json=body),
                413,
                "VERSION_LIMIT",
            )

        def fail(*args):
            raise OSError("injected branch publication failure")

        with monkeypatch.context() as patch:
            patch.setattr(store.versions, "publish", fail)
            error(
                client.post(f"{ENDPOINT}/apply", headers=MUTATION, json=body),
                500,
                "STORAGE_UNAVAILABLE",
            )
        old_id = target(three)["version_id"]
        assert (path / "versions" / old_id / "snapshot.jsonl").is_file()
        assert current(client, back) == fresh
        with monkeypatch.context() as patch:
            patch.setattr(store.files, "limits", replace(store.limits, versions=3))
            branch = commit(client, back, fresh, approve=True)
        assert branch["active_version"]["number"] == "V04"
        assert target(branch)["version_id"] != old_id
        assert not (path / "versions" / old_id).exists()
        error(
            client.get(f"{history_path(branch)}/versions/{old_id}"),
            404,
            "VERSION_NOT_FOUND",
        )
        restored = commit(
            client, branch, review(client, branch, "restore_original", {})
        )
        assert restored["active_version"]["number"] == "V05"
        restored_path = (
            path / "versions" / target(restored)["version_id"] / "snapshot.jsonl"
        )
        assert restored_path.read_bytes() == initial.read_bytes() == original_bytes
        assert (path / "source").read_bytes() == raw
        assert restored["active_version"]["column_schema"] == original["columns"]
        assert not review(client, restored, "restore_original", {})["has_changes"]
        pending = current(client, restored)
        previous = navigate(
            client, restored, "undo", discard_preview_id=pending["preview_id"]
        ).json()
        assert (
            previous["active_version"] == branch["active_version"]
            and previous["can_redo"]
        )


def test_inspection_and_quality_comparison_with_zero_rows_and_session_ownership(
    tmp_path,
):
    with TestClient(create_app(tmp_path / "workspace")) as client:
        client.post(f"{API}/sessions", headers=MUTATION)
        original = install(
            client,
            "sample.json",
            b'[{"rank":2,"value":null},{"rank":1},{"rank":3,"value":"NA"}]',
        )
        old_id = target(original)["version_id"]
        rank, value = [col["id"] for col in options(client, original)["columns"]]
        renamed = commit(client, original, preview(client, original, "New rank"))
        zero = commit(
            client,
            renamed,
            review(
                client,
                renamed,
                "filter_rows",
                {
                    "action": "keep",
                    "combine": "and",
                    "conditions": [
                        {"column_id": rank, "operator": "greater_than", "value": "9"},
                    ],
                },
            ),
        )
        url = history_path(zero)
        history = client.get(url).json()
        assert [item["number"] for item in history["versions"]] == ["V01", "V02", "V03"]
        assert history["dataset"]["active_version"]["id"] == target(zero)["version_id"]
        old_rows = client.get(f"{url}/versions/{old_id}/rows").json()
        assert [column["name"] for column in old_rows["columns"]] == ["rank", "value"]
        assert [row["cells"][1]["kind"] for row in old_rows["rows"]] == [
            "null",
            "absent",
            "text",
        ]
        detail = client.get(f"{url}/versions/{target(renamed)['version_id']}").json()
        assert detail["parameters"] == {"column_id": rank, "new_name": "New rank"}
        assert detail["transformation"]["targets"][0]["before_name"] == "rank"
        response = client.get(f"{url}/comparison")
        assert response.status_code == 200, response.text
        compared = response.json()
        assert (
            compared["before"]["missing_cells"] == 2
            and compared["before"]["missing_like"] == 1
        )
        assert (
            compared["after"]["score"] is None and compared["score_difference"] is None
        )
        assert compared["coverage_changed"]
        assert compared["changes"]["removed_rows"] == 3
        assert (
            compared["changes"]["renamed_columns"] == 1
            and compared["changes"]["modified_cells"] == 0
        )
        assert compared["examples"][-1]["before_position"] == 3
        assert client.get(url).json() == history
        assert (
            client.get(
                f"{url}/comparison", params={"before": old_id, "after": old_id}
            ).json()["score_difference"]
            == 0
        )
        assert value == old_rows["columns"][1]["id"]
        saved_cookie = token(client)
        client.cookies.clear()
        client.post(f"{API}/sessions", headers=MUTATION)
        for endpoint in (
            url,
            f"{url}/comparison",
            f"{url}/versions/{old_id}",
            f"{url}/versions/{old_id}/rows",
        ):
            error(client.get(endpoint), 404, "DATASET_NOT_FOUND")
        error(navigate(client, zero, "undo"), 404, "DATASET_NOT_FOUND")
        assert saved_cookie != token(client)
