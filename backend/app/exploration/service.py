from collections import OrderedDict
from collections.abc import Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from threading import BoundedSemaphore

import pandas as pd

from app.ingestion.inference import infer
from app.ingestion.schemas import Dataset
from app.ingestion.store import ImportStore
from app.ingestion.validation import ImportErrorResponse
from app.quality.assessment import Quality, assess, matching_rows
from app.storage.snapshots import Snapshot

from .profiling import Profile, build_profile
from .rows import paginate
from .schemas import ColumnProfile, DisplayValue, ExplorerColumn, RowsPage, RowsQuery
from .values import display


def schema(dataset: Dataset, snapshot: Snapshot) -> list[ExplorerColumn]:
    stored = dataset.active_version.column_schema
    if stored is None and dataset.active_version.id == dataset.initial_version_id:
        stored = dataset.columns
    if stored is not None:
        return [
            ExplorerColumn(id=identity.id, **column.model_dump())
            for identity, column in zip(snapshot.columns, stored, strict=True)
        ]
    return [
        ExplorerColumn(
            id=column.id,
            **infer(
                pd.DataFrame(
                    {
                        column.name: [row.values[index] for row in snapshot.rows],
                    },
                    dtype=object,
                )
            )[0][0].model_dump(),
        )
        for index, column in enumerate(snapshot.columns)
    ]


class DatasetReads:
    def __init__(self, store: ImportStore):
        self.store = store
        self.cache: OrderedDict[tuple[str, str], Profile] = OrderedDict()
        self.quality_cache: OrderedDict[tuple[str, str], Quality] = OrderedDict()
        self.inflight: dict[tuple[str, str], Future[Profile]] = {}
        self.quality_inflight: dict[tuple[str, str], Future[Quality]] = {}
        self.slots = BoundedSemaphore(2)
        self.profiling = BoundedSemaphore(1)
        self.store.on_dataset_removed = self.evict

    def evict(self, dataset_id: str) -> None:
        # Store mutation and cache access use the same lock and lock order.
        with self.store.lock:
            for key in tuple(self.cache):
                if key[0] == dataset_id:
                    del self.cache[key]
            for key in tuple(self.quality_cache):
                if key[0] == dataset_id:
                    del self.quality_cache[key]

    @contextmanager
    def expensive(self, *, profile: bool = False) -> Iterator[None]:
        if not self.slots.acquire(blocking=False):
            raise ImportErrorResponse(
                429,
                "READ_BUSY",
                "Refyn is processing other dataset reads. Try again shortly.",
            )
        try:
            if profile and not self.profiling.acquire(blocking=False):
                raise ImportErrorResponse(
                    429,
                    "READ_BUSY",
                    "A profile is being calculated. Try again shortly.",
                )
            try:
                yield
            finally:
                if profile:
                    self.profiling.release()
        finally:
            self.slots.release()

    def profile(self, token: str | None, dataset_id: str, version_id: str) -> Profile:
        key = (dataset_id, version_id)
        with self.store.lock:
            self.store.active_metadata(token, dataset_id, version_id)
            if result := self.cache.get(key):
                self.cache.move_to_end(key)
                return result
            ongoing = self.inflight.get(key)
            if ongoing is None:
                future: Future[Profile] = Future()
                self.inflight[key] = future
        if ongoing is not None:
            try:
                result = ongoing.result(timeout=30)
            except TimeoutError as exc:
                raise ImportErrorResponse(
                    429,
                    "READ_BUSY",
                    "The profile is still being calculated. Try again shortly.",
                ) from exc
            self.store.active_metadata(token, dataset_id, version_id)
            return result
        try:
            with self.expensive(profile=True):
                dataset, snapshot, size = self.store.read_active(
                    token, dataset_id, version_id
                )
                result = build_profile(
                    dataset, snapshot, schema(dataset, snapshot), size
                )
                with self.store.lock:
                    self.store.active_metadata(token, dataset_id, version_id)
                    self.cache_profile(key, result)
                    future.set_result(result)
                return result
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with self.store.lock:
                del self.inflight[key]

    def cache_profile(self, key: tuple[str, str], profile: Profile) -> None:
        self.cache[key] = profile
        self.cache.move_to_end(key)
        if len(self.cache) > 8:
            self.cache.popitem(last=False)

    def quality(
        self,
        token: str | None,
        dataset_id: str,
        version_id: str,
        *,
        historical: bool = False,
    ) -> Quality:
        metadata = (
            self.store.retained_metadata if historical else self.store.active_metadata
        )
        key = (dataset_id, version_id)
        with self.store.lock:
            metadata(token, dataset_id, version_id)
            if cached := self.quality_cache.get(key):
                self.quality_cache.move_to_end(key)
                return cached
            ongoing = self.quality_inflight.get(key)
            if ongoing is None:
                future: Future[Quality] = Future()
                self.quality_inflight[key] = future
        if ongoing is not None:
            try:
                result = ongoing.result(timeout=30)
            except TimeoutError as exc:
                raise ImportErrorResponse(
                    429,
                    "READ_BUSY",
                    "The quality assessment is still running. Try again shortly.",
                ) from exc
            metadata(token, dataset_id, version_id)
            return result
        try:
            result = self.calculate_quality(
                token, dataset_id, version_id, historical=historical
            )
            future.set_result(result)
            return result
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with self.store.lock:
                del self.quality_inflight[key]

    def calculate_quality(
        self,
        token: str | None,
        dataset_id: str,
        version_id: str,
        *,
        historical: bool = False,
    ) -> Quality:
        metadata = (
            self.store.retained_metadata if historical else self.store.active_metadata
        )
        key = (dataset_id, version_id)
        with self.expensive(profile=True):
            with self.store.lock:
                profile = self.cache.get(key)
            dataset, snapshot, size = self.store.read_active(
                token, dataset_id, version_id, historical=historical
            )
            if profile is None:
                columns = schema(dataset, snapshot)
                profile = build_profile(dataset, snapshot, columns, size)
            else:
                columns = [
                    ExplorerColumn.model_validate(column.model_dump())
                    for column in profile.summary.column_summaries
                ]
            result = assess(profile.summary, snapshot, columns)
            with self.store.lock:
                metadata(token, dataset_id, version_id)
                self.cache_profile(key, profile)
                self.quality_cache[key] = result
                if len(self.quality_cache) > 2:
                    self.quality_cache.popitem(last=False)
            return result

    def column(
        self, token: str | None, dataset_id: str, version_id: str, column_id: str
    ) -> ColumnProfile:
        profile = self.profile(token, dataset_id, version_id)
        if column_id not in profile.columns:
            raise ImportErrorResponse(
                404,
                "COLUMN_NOT_FOUND",
                "This column is unavailable in the active version.",
            )
        return profile.columns[column_id]

    def rows(
        self,
        token: str | None,
        dataset_id: str,
        query: RowsQuery,
        *,
        historical: bool = False,
    ) -> RowsPage:
        metadata = (
            self.store.retained_metadata if historical else self.store.active_metadata
        )
        active = metadata(token, dataset_id, query.version_id)
        with self.store.lock:
            cached = self.cache.get((dataset_id, query.version_id))
        quality = (
            self.quality(token, dataset_id, query.version_id)
            if query.issue_id or (query.highlight and not historical)
            else None
        )
        mask = None
        if query.issue_id:
            mask = quality.matches.get(query.issue_id)
            if mask is None:
                raise ImportErrorResponse(
                    404,
                    "ISSUE_NOT_FOUND",
                    "This issue is unavailable in the active version.",
                )
        plain_page = (
            mask is None
            and not query.search.strip()
            and query.filter_column is None
            and query.sort_column is None
            and (
                cached is not None
                or active.initial_version_id == query.version_id
                or active.active_version.column_schema is not None
            )
        )
        start = (query.page - 1) * query.page_size if plain_page else 0
        with self.expensive():
            dataset, snapshot, _ = self.store.read_active(
                token,
                dataset_id,
                query.version_id,
                start=start,
                limit=query.page_size if plain_page else None,
                historical=historical,
            )
            columns = (
                [
                    ExplorerColumn.model_validate(column.model_dump())
                    for column in cached.summary.column_summaries
                ]
                if cached
                else schema(dataset, snapshot)
            )
            result = paginate(
                dataset_id,
                snapshot,
                columns,
                query,
                issue_rows=matching_rows(snapshot.rows, mask)
                if mask is not None
                else None,
                presliced_total=dataset.active_version.row_count
                if plain_page
                else None,
            )
            if query.highlight and not historical:
                from app.exploration.values import missing

                visible = {r.id: r for r in result.rows}
                indices = {c.id: j for j, c in enumerate(columns)}
                visible_ids = {c.id for c in result.columns}
                checks = (
                    [
                        (item.column_ids[0], item.title, quality.matches[item.id])
                        for item in quality.assessment.issues
                        if len(item.column_ids) == 1
                        and item.column_ids[0] in visible_ids
                        and item.subtype != "duplicates"
                    ]
                    if quality
                    else []
                )
                for pos, row in enumerate(snapshot.rows, start):
                    item = visible.get(row.id)
                    if item is None:
                        continue
                    for c in result.columns:
                        value = row.values[indices[c.id]]
                        if missing(value):
                            item.flags[c.id] = ["Null or absent"]
                        elif c.missing_policy and c.missing_policy.matches(value):
                            item.flags[c.id] = ["Policy exclusion"]
                    for key, title, bits in checks:
                        if bits[pos // 8] & (1 << (pos % 8)) and key not in item.flags:
                            item.flags[key] = [title]
            metadata(token, dataset_id, query.version_id)
            return result

    def cell(
        self,
        token: str | None,
        dataset_id: str,
        version_id: str,
        row_id: str,
        column_id: str,
    ) -> DisplayValue:
        self.store.active_metadata(token, dataset_id, version_id)
        with self.expensive():
            value = self.store.read_active_cell(
                token, dataset_id, version_id, row_id, column_id
            )
            return display(value, limit=None)
