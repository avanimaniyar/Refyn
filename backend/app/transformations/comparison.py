from app.exploration.schemas import DisplayValue, ExplorerColumn
from app.exploration.values import display, exact_key
from app.storage.snapshots import Snapshot

from .schemas import ChangeExample, ChangeKind, Changes, Shape

EXAMPLES = 12


def compare(
    before: Snapshot,
    after: Snapshot,
    before_schema: list[ExplorerColumn],
    after_schema: list[ExplorerColumn],
) -> tuple[Changes, list[ChangeExample]]:
    old_rows = {row.id: (index, row) for index, row in enumerate(before.rows)}
    new_rows = (
        old_rows
        if before.rows is after.rows
        else {row.id: (index, row) for index, row in enumerate(after.rows)}
    )
    old_columns = {
        column.id: (index, column) for index, column in enumerate(before_schema)
    }
    new_columns = {
        column.id: (index, column) for index, column in enumerate(after_schema)
    }
    removed_rows, added_rows = (
        old_rows.keys() - new_rows.keys(),
        new_rows.keys() - old_rows.keys(),
    )
    removed_columns = old_columns.keys() - new_columns.keys()
    added_columns = new_columns.keys() - old_columns.keys()
    examples: list[ChangeExample] = []

    def example(
        kind: ChangeKind,
        *,
        row_id: str | None = None,
        column_id: str | None = None,
        old: DisplayValue | None = None,
        new: DisplayValue | None = None,
    ) -> None:
        if len(examples) < EXAMPLES:
            examples.append(
                ChangeExample(
                    kind=kind,
                    row_id=row_id,
                    column_id=column_id,
                    before=old,
                    after=new,
                    position=(
                        old_rows.get(row_id, new_rows.get(row_id))[0] + 1
                        if row_id
                        else None
                    ),
                )
            )

    shared_old_rows = [key for key in old_rows if key in new_rows]
    shared_new_rows = [key for key in new_rows if key in old_rows]
    shared_old_columns = [key for key in old_columns if key in new_columns]
    shared_new_columns = [key for key in new_columns if key in old_columns]
    moved_rows = {
        old
        for old, new in zip(shared_old_rows, shared_new_rows, strict=True)
        if old != new
    }
    moved_columns = {
        old
        for old, new in zip(shared_old_columns, shared_new_columns, strict=True)
        if old != new
    }
    affected_rows = removed_rows | added_rows | moved_rows
    affected_columns = removed_columns | added_columns | moved_columns

    for key, (_, column) in old_columns.items():
        if key in removed_columns:
            example("column_removed", column_id=key, old=display(column.name))
    for key, (_, column) in new_columns.items():
        if key in added_columns:
            example("column_added", column_id=key, new=display(column.name))
    renamed = changed_types = 0
    for key in shared_old_columns:
        old_column = old_columns[key][1]
        new_column = new_columns[key][1]
        if old_column.name != new_column.name:
            renamed += 1
            affected_columns.add(key)
            example(
                "column_renamed",
                column_id=key,
                old=display(old_column.name),
                new=display(new_column.name),
            )
        if old_column.logical_type != new_column.logical_type:
            changed_types += 1
            affected_columns.add(key)
            example(
                "type",
                column_id=key,
                old=display(old_column.logical_type),
                new=display(new_column.logical_type),
            )

    if len(examples) < EXAMPLES:
        for key, (index, _) in old_rows.items():
            if key in removed_rows:
                example("row_removed", row_id=key, old=display(index + 1))
                if len(examples) == EXAMPLES:
                    break
    if len(examples) < EXAMPLES:
        for key, (index, _) in new_rows.items():
            if key in added_rows:
                example("row_added", row_id=key, new=display(index + 1))
                if len(examples) == EXAMPLES:
                    break

    if moved_columns:
        for key in shared_old_columns:
            if key in moved_columns:
                example(
                    "column_order",
                    column_id=key,
                    old=display(old_columns[key][0] + 1),
                    new=display(new_columns[key][0] + 1),
                )
                if len(examples) == EXAMPLES:
                    break
    if moved_rows and len(examples) < EXAMPLES:
        for key in shared_old_rows:
            if key in moved_rows:
                example(
                    "row_order",
                    row_id=key,
                    old=display(old_rows[key][0] + 1),
                    new=display(new_rows[key][0] + 1),
                )
                if len(examples) == EXAMPLES:
                    break

    pairs = [
        (key, old_columns[key][0], new_columns[key][0]) for key in shared_old_columns
    ]
    aligned = all(old == new for _, old, new in pairs)
    modified = 0
    for key in shared_old_rows:
        old_row, new_row = old_rows[key][1], new_rows[key][1]
        if aligned and old_row is new_row:
            continue
        for column, old_index, new_index in pairs:
            old, new = old_row.values[old_index], new_row.values[new_index]
            if old is not new and exact_key(old) != exact_key(new):
                modified += 1
                affected_rows.add(key)
                affected_columns.add(column)
                if len(examples) < EXAMPLES:
                    example(
                        "cell",
                        row_id=key,
                        column_id=column,
                        old=display(old),
                        new=display(new),
                    )
    return Changes(
        before=Shape(rows=len(old_rows), columns=len(old_columns)),
        after=Shape(rows=len(new_rows), columns=len(new_columns)),
        added_rows=len(added_rows),
        removed_rows=len(removed_rows),
        added_columns=len(added_columns),
        removed_columns=len(removed_columns),
        renamed_columns=renamed,
        modified_cells=modified,
        changed_types=changed_types,
        affected_rows=len(affected_rows),
        affected_columns=len(affected_columns),
        row_order_changed=bool(moved_rows),
        column_order_changed=bool(moved_columns),
    ), examples
