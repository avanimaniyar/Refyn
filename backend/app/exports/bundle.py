import json
from dataclasses import asdict
from hashlib import file_digest
from importlib.metadata import version as package_version
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from app.exploration.schemas import ExplorerColumn
from app.exploration.service import schema
from app.ingestion.store import ImportStore
from app.ingestion.validation import ImportErrorResponse
from app.storage.versions import Manifest, VersionRecord
from app.transformations.catalog import OPERATIONS
from app.transformations.pipeline import PIPELINE
from app.transformations.restore import RESTORE

from .serializers import BoundedBuffer

APP = Path(__file__).resolve().parents[1]
MODULES = (
    "value_parsing.py",
    "statistics_core.py",
    "profile.py",
    "ingestion/parsers.py",
    "ingestion/schemas.py",
    "ingestion/inference.py",
    "ingestion/type_evidence.py",
    "ingestion/validation.py",
    "storage/snapshots.py",
    "exploration/values.py",
    "exploration/schemas.py",
    "exploration/rows.py",
    "exploration/profiling.py",
    "quality/detectors.py",
    "quality/schemas.py",
    "quality/outliers.py",
    "transformations/catalog.py",
    "transformations/pipeline.py",
    "quality/checks.py",
    "transformations/registry.py",
    "transformations/selectors.py",
    "transformations/comparison.py",
    "transformations/engine.py",
    "transformations/preparation.py",
    "transformations/features.py",
    "transformations/patterns.py",
    "transformations/schemas.py",
    "transformations/restore.py",
    "transformations/cleaning/common.py",
    "transformations/cleaning/missing.py",
    "transformations/cleaning/policy.py",
    "transformations/cleaning/rows.py",
    "transformations/cleaning/text.py",
    "transformations/cleaning/conversion.py",
    "transformations/structural/columns.py",
    "transformations/structural/rows.py",
)
REPLAY_README = """Refyn workflow bundle

Extract the entire archive. In its directory, using Python 3.13 or 3.15, run:
    python -m pip install -r requirements.txt
    python replay.py INPUT_FILE OUTPUT.jsonl

Use the exact original source file. The script verifies SHA-256 fingerprints
for the input and both reconstructed snapshots. Output must be on a filesystem
that supports hard links (for example NTFS). It refuses to overwrite a file.
The output is Refyn tagged JSON Lines with exact values, row and column IDs,
and committed ordering. The selected logical metadata is in workflow.json.
Keep this bundle private when operation parameters contain sensitive values.
The app directory contains the Refyn parsing and transformation helpers used
during the original workspace session. A running server is unnecessary.
"""


def history_records(
    path: Path, manifest: Manifest, version_id: str
) -> list[VersionRecord]:
    chain = []
    version = manifest.version(version_id)
    while version.parent_version_id is not None:
        chain.append(
            VersionRecord.model_validate_json(
                (path / "versions" / version.id / "version.json").read_bytes()
            )
        )
        version = manifest.version(version.parent_version_id)
    return list(reversed(chain))


def unsupported(records: list[VersionRecord]) -> list[str]:
    result = []
    for record in records:
        operation = OPERATIONS.get(record.operation)
        info = (
            PIPELINE
            if record.operation == PIPELINE.id
            else RESTORE
            if record.operation == RESTORE.id
            else operation.info
            if operation
            else None
        )
        if (
            info is None
            or record.transformation is None
            or not info.supports_schema(record.transformation.schema_version)
        ):
            result.append(record.operation)
    return sorted(set(result))


def fingerprint(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def workflow(
    store: ImportStore, token: str | None, dataset_id: str, version_id: str
) -> dict:
    with store.lock:
        owner, active, manifest = store.owned_dataset(token, dataset_id)
        original_version = manifest.version(manifest.original_id)
        version = manifest.version(version_id)
        records = history_records(active.path, manifest, version_id)
        if manifest.summary.lineage or unsupported(records):
            raise ImportErrorResponse(
                422,
                "REPLAY_UNSUPPORTED",
                "Some operation schemas cannot be reproduced.",
            )
        original = store.versions.read(active.path, original_version)
        original_columns = [
            ExplorerColumn(id=identity.id, **column.model_dump()).model_dump(
                mode="json"
            )
            for identity, column in zip(
                original.columns, manifest.summary.columns, strict=True
            )
        ]
        selected_dataset = manifest.public(store.expires(owner)).model_copy(
            update={"active_version": version}
        )
        if version.id == original_version.id:
            selected_columns = original_columns
        else:
            selected = store.versions.read(active.path, version, limit=0)
            selected_columns = [
                column.model_dump(mode="json")
                for column in schema(selected_dataset, selected)
            ]
        paths = active.path / "versions"
        return {
            "schema_version": 1,
            "source": manifest.summary.filename,
            "source_bytes": manifest.summary.size_bytes,
            "format": manifest.summary.format,
            "import_options": manifest.summary.options.model_dump(mode="json"),
            "source_sha256": fingerprint(active.path / "source"),
            "original_snapshot_sha256": fingerprint(
                paths / original_version.id / "snapshot.jsonl"
            ),
            "snapshot_sha256": fingerprint(paths / version.id / "snapshot.jsonl"),
            "version": version.number,
            "version_id": version.id,
            "original_columns": original_columns,
            "selected_columns": selected_columns,
            "row_ids": [row.id for row in original.rows],
            "operations": [record.model_dump(mode="json") for record in records],
            "limits": asdict(store.limits),
        }


def make_bundle(payload: dict) -> bytes:
    with BoundedBuffer() as buffer:
        with ZipFile(buffer, "w", compression=ZIP_DEFLATED, compresslevel=5) as archive:
            for path in MODULES:
                archive.writestr(f"app/{path}", (APP / path).read_bytes())
            archive.writestr("replay.py", (APP / "exports" / "replay.py").read_bytes())
            archive.writestr(
                "workflow.json",
                json.dumps(
                    payload, ensure_ascii=False, indent=2, allow_nan=False
                ).encode(),
            )
            requirements = (
                "annotated-types",
                "defusedxml",
                "et-xmlfile",
                "numpy",
                "openpyxl",
                "pandas",
                "pydantic",
                "pydantic-core",
                "python-dateutil",
                "typing-extensions",
                "typing-inspection",
                "tzdata",
            )
            archive.writestr(
                "requirements.txt",
                "".join(f"{name}=={package_version(name)}\n" for name in requirements),
            )
            archive.writestr("README.txt", REPLAY_README)
            license_path = APP.parents[1] / "LICENSE"
            if license_path.is_file():
                archive.writestr("LICENSE", license_path.read_bytes())
        return buffer.getvalue()
