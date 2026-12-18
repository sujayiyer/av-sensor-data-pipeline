"""Split a DataFrame into rows that pass a pandera schema and rows that do not.

Row-level failures (a negative box size, a missing point count) quarantine just those rows, with
the reasons attached, so one bad annotation does not block 10,000 good ones.
Table-level failures (a missing column, a type that cannot be converted for the whole column)
mean the input itself is broken, so they raise and stop the run.

Every call also returns one result per check (`CheckResult`), which feeds the data quality report.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
import pandera.pandas as pa

REASON_COL = "_failed_checks"


class SchemaBreak(RuntimeError):
    """The table as a whole does not match its schema (not fixable by dropping rows)."""


@dataclass(frozen=True)
class CheckResult:
    table: str
    check: str
    rows_checked: int
    rows_failed: int

    @property
    def passed(self) -> bool:
        return self.rows_failed == 0


def check_names(schema: pa.DataFrameSchema) -> list[str]:
    """Every check a schema runs, named `<column>:<check>` like pandera's failure report."""
    names = []
    for col_name, col in schema.columns.items():
        if not col.nullable:
            names.append(f"{col_name}:not_nullable")
        if col.unique:
            names.append(f"{col_name}:field_uniqueness")
        names.extend(f"{col_name}:{c.error or c.name}" for c in col.checks)
    names.extend(f"<table>:{c.error or c.name}" for c in schema.checks)
    if schema.unique:
        names.append(f"<table>:multiple_fields_uniqueness({','.join(schema.unique)})")
    return names


def _label(row) -> str:
    column = row["column"] if isinstance(row["column"], str) else "<table>"
    check = str(row["check"])
    if check == "multiple_fields_uniqueness":
        check = f"multiple_fields_uniqueness({row['_unique']})"
    return f"{column}:{check}"


def apply_schema(
    df: pd.DataFrame, schema: pa.DataFrameSchema, table: str
) -> tuple[pd.DataFrame, pd.DataFrame, list[CheckResult]]:
    """Returns (valid rows, quarantined rows with a `_failed_checks` column, per-check results)."""
    df = df.reset_index(drop=True)
    names = check_names(schema)
    try:
        valid = schema.validate(df, lazy=True)
        return (
            valid,
            df.iloc[0:0].assign(**{REASON_COL: pd.Series(dtype=str)}),
            [CheckResult(table, n, len(df), 0) for n in names],
        )
    except pa.errors.SchemaErrors as err:
        cases = err.failure_cases.copy()

    table_level = cases[cases["index"].isna()]
    if not table_level.empty:
        problems = "; ".join(
            sorted(
                {
                    f"{c}: {k} ({f})"
                    for c, k, f in table_level[["column", "check", "failure_case"]].values
                }
            )
        )
        raise SchemaBreak(f"{table}: {problems}")

    cases["_unique"] = ",".join(schema.unique or [])
    cases["label"] = cases.apply(_label, axis=1)
    cases["index"] = cases["index"].astype(int)
    reasons = cases.groupby("index")["label"].agg(lambda s: ";".join(sorted(set(s))))

    bad = df.index.isin(reasons.index)
    quarantined = df[bad].assign(**{REASON_COL: reasons})
    valid = schema.validate(df[~bad].reset_index(drop=True), lazy=True)

    failed_per_check = cases.groupby("label")["index"].nunique()
    for label in failed_per_check.index:  # checks pandera reported that we did not list
        if label not in names:
            names.append(label)
    results = [CheckResult(table, n, len(df), int(failed_per_check.get(n, 0))) for n in names]
    return valid, quarantined, results


def quarantine_orphans(
    df: pd.DataFrame, column: str, valid_parents: pd.Series, reason: str, table: str
) -> tuple[pd.DataFrame, pd.DataFrame, CheckResult]:
    """Quarantine rows whose `column` points at a parent that is missing or was quarantined,
    so silver keeps referential integrity."""
    orphan = ~df[column].isin(set(valid_parents))
    quarantined = df[orphan].assign(**{REASON_COL: reason})
    return (
        df[~orphan].reset_index(drop=True),
        quarantined,
        CheckResult(table, reason, len(df), int(orphan.sum())),
    )
