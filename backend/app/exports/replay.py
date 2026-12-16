"""Local replay entry point included in a downloaded workflow bundle."""

import argparse
import json
from hashlib import file_digest, sha256
from os import fsync, link
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.exploration.schemas import ExplorerColumn
from app.ingestion.parsers import parse
from app.ingestion.schemas import ImportOptions
from app.ingestion.validation import Limits
from app.storage.snapshots import (
    Snapshot,
    SnapshotColumn,
    SnapshotRow,
    decode_cell,
    encode_cell,
    encode_snapshot,
)
from app.transformations.catalog import OPERATIONS
from app.transformations.engine import execute
from app.transformations.restore import RESTORE
from app.transformations.schemas import PreviewRequest


def digest(snapshot: Snapshot) -> str:
    result = sha256()
    for block in encode_snapshot(snapshot.columns, snapshot.rows):
        result.update(block)
    return result.hexdigest()


def replay(source: Path, workflow: dict) -> tuple[Snapshot, list[ExplorerColumn]]:
    limits = Limits(**workflow["limits"])
    if source.stat().st_size != workflow["source_bytes"]:
        raise ValueError("Input differs from the original source.")
    with source.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != workflow["source_sha256"]:
            raise ValueError("Input differs from the original source.")
    parsed = parse(
        source,
        workflow["format"],
        ImportOptions.model_validate(workflow["import_options"]),
        limits,
    )
    frame = parsed.frame
    if frame is None or list(frame.columns) != [
        column["name"] for column in workflow["original_columns"]
    ]:
        raise ValueError("Input did not reproduce the original schema.")
    original_columns = [
        ExplorerColumn.model_validate(column) for column in workflow["original_columns"]
    ]
    original = Snapshot(
        tuple(SnapshotColumn(column.id, column.name) for column in original_columns),
        tuple(
            SnapshotRow(
                identity, tuple(decode_cell(encode_cell(value)) for value in row)
            )
            for identity, row in zip(
                workflow["row_ids"],
                frame.itertuples(index=False, name=None),
                strict=True,
            )
        ),
    )
    if digest(original) != workflow["original_snapshot_sha256"]:
        raise ValueError(
            "Replay could not reproduce the original snapshot with this environment."
        )
    snapshot, columns = original, original_columns
    for record in workflow["operations"]:
        metadata = record["transformation"]
        if (
            record["operation"] == RESTORE.id
            and metadata["schema_version"] == RESTORE.schema_version
        ):
            snapshot, columns = original, original_columns
            continue
        if record["operation"] == "pipeline" and metadata["schema_version"] == 1:
            from app.transformations.pipeline import run

            draft = run(
                PreviewRequest(
                    dataset_id=metadata["dataset_id"],
                    version_id=metadata["input_version_id"],
                    operation="pipeline",
                    parameters=record["parameters"],
                ),
                snapshot,
                columns,
                original,
                original_columns,
                limits,
            )
            snapshot, columns = draft.execution.snapshot, draft.execution.columns
            continue
        operation = OPERATIONS.get(record["operation"])
        if operation is None or not operation.info.supports_schema(
            metadata["schema_version"]
        ):
            raise ValueError("The workflow contains an unsupported operation schema.")
        parameters = dict(record["parameters"])
        if record["operation"] == "convert_type" and metadata["schema_version"] == 1:
            parameters.setdefault("numeric_locale", "plain")
        draft = execute(
            PreviewRequest(
                dataset_id=metadata["dataset_id"],
                version_id=metadata["input_version_id"],
                operation=record["operation"],
                parameters=parameters,
            ),
            snapshot,
            columns,
            limits,
        )
        candidate = draft.execution.snapshot
        columns = draft.execution.columns
        snapshot = Snapshot(
            candidate.columns,
            tuple(
                SnapshotRow(
                    row.id,
                    tuple(decode_cell(encode_cell(value)) for value in row.values),
                )
                for row in candidate.rows
            ),
        )
    expected = workflow["selected_columns"]

    # Legacy workflows lack provenance and policy. Only those new fields
    # may be absent. Suggestions are descriptive, not execution inputs.
    def matches(column: ExplorerColumn, wanted: dict) -> bool:
        actual = column.model_dump(mode="json", exclude={"type_evidence"})
        if "type_source" not in wanted:
            actual.pop("type_source")
        if "missing_policy" not in wanted and actual["missing_policy"] is None:
            actual.pop("missing_policy")
        return actual == {k: v for k, v in wanted.items() if k != "type_evidence"}

    schema_matches = len(expected) == len(columns) and all(
        matches(column, wanted)
        for column, wanted in zip(columns, expected, strict=True)
    )
    if digest(snapshot) != workflow["snapshot_sha256"] or not schema_matches:
        raise ValueError("Replay produced a different result. No output was written.")
    return snapshot, columns


def publish_snapshot(snapshot: Snapshot, output: Path) -> None:
    """Publish a complete file without replacing a competing destination."""
    temporary = None
    try:
        with NamedTemporaryFile(
            dir=output.parent, prefix=".refyn-replay-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            for block in encode_snapshot(snapshot.columns, snapshot.rows):
                stream.write(block)
            stream.flush()
            fsync(stream.fileno())
        # A same-directory hard link publishes atomically and fails if output exists.
        link(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Replay the selected Refyn version into lossless tagged JSON Lines."
    )
    parser.add_argument("input", type=Path, help="The exact original source file")
    parser.add_argument("output", type=Path, help="A new .jsonl output file")
    args = parser.parse_args()
    workflow = json.loads(
        Path(__file__).with_name("workflow.json").read_text(encoding="utf-8")
    )
    try:
        snapshot, _ = replay(args.input, workflow)
        publish_snapshot(snapshot, args.output)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(
        f"Reproduced {workflow['version']} with {len(snapshot.rows)} rows. Snapshot fingerprint matched."
    )


if __name__ == "__main__":
    main()
