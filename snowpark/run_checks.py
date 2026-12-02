"""
Step 3 of 4: data quality checks on TRANSFORMED.GLOBAL_SALES_ORDER

Runs 7 checks and prints PASS / FAIL with the numbers behind each one.
If any check fails, the step fails: run_pipeline.py stops before the
curated step, so Power BI keeps showing the last good data.

Run on its own:  python snowpark/run_checks.py
(exit code 0 = all checks passed, 1 = at least one check failed)
"""

import sys
from pathlib import Path

from snowflake.snowpark import Session, Window
from snowflake.snowpark.functions import col, row_number, trim

DB = "GLOBAL_SALES_DB"
SALES_TABLE = f"{DB}.TRANSFORMED.GLOBAL_SALES_ORDER"
LOAD_AUDIT_TABLE = f"{DB}.RAW.LOAD_AUDIT"

# Check 7: the largest share of rejected rows allowed per file (0.1%).
MAX_LOAD_ERROR_RATE = 0.001

REGIONS = ["India", "USA", "UK"]


def main(session: Session) -> bool:
    df = session.table(SALES_TABLE)
    total_rows = df.count()
    results = []

    def check(number: int, name: str, passed: bool, detail: str):
        passed = bool(passed)
        results.append(passed)
        status = "PASS" if passed else "FAIL"
        print(f"  [{status}] {number}. {name:<42} {detail}")

    print(f"Running 7 data quality checks on {SALES_TABLE} ({total_rows:,} rows):")

    # 1. Every row has an ORDER_ID
    empty_ids = df.filter(col("ORDER_ID").is_null() | (trim(col("ORDER_ID")) == "")).count()
    check(1, "No empty ORDER_ID", empty_ids == 0,
          f"{empty_ids:,} rows with an empty ORDER_ID")

    # 2. No exact duplicate rows (every column except the load timestamp)
    distinct_rows = df.drop("INSERT_DTS").distinct().count()
    duplicates = total_rows - distinct_rows
    check(2, "No duplicate rows left", duplicates == 0,
          f"{duplicates:,} duplicate rows")

    # 3. Every row got a standard category from the category map
    unmapped = df.filter(col("CATEGORY").is_null())
    unmapped_rows = unmapped.count()
    detail = f"{unmapped_rows:,} rows without a category"
    if unmapped_rows:
        examples = unmapped.select("SOURCE_REGION", "RAW_CATEGORY").distinct().limit(5).collect()
        detail += " e.g. " + ", ".join(f"{r['SOURCE_REGION']}/{r['RAW_CATEGORY']}" for r in examples)
    check(3, "Every row has a mapped CATEGORY", unmapped_rows == 0, detail)

    # 4. Every row has a USD amount (no missing exchange rate)
    missing_usd = df.filter(col("SALES_AMOUNT_USD").is_null()).count()
    check(4, "Every row has SALES_AMOUNT_USD", missing_usd == 0,
          f"{missing_usd:,} rows without a USD amount")

    # 5. Only returns may have a negative amount
    negative_sales = df.filter((col("SALES_AMOUNT_USD") < 0) & ~col("IS_RETURN")).count()
    check(5, "SALES_AMOUNT_USD >= 0 unless IS_RETURN", negative_sales == 0,
          f"{negative_sales:,} negative non-return rows")

    # 6. Every row belongs to one of the three regions
    region_counts = {
        row["SOURCE_REGION"]: row["COUNT"]
        for row in df.group_by("SOURCE_REGION").count().collect()
    }
    region_total = sum(region_counts.get(region, 0) for region in REGIONS)
    check(6, "India + USA + UK rows = total rows", region_total == total_rows,
          " + ".join(f"{region_counts.get(r, 0):,}" for r in REGIONS)
          + f" = {region_total:,} of {total_rows:,}")

    # 7. Rejected rows during load stay under the limit (latest load of each file)
    latest_first = Window.partition_by("FILE_NAME").order_by(col("LOADED_AT").desc())
    latest_loads = (
        session.table(LOAD_AUDIT_TABLE)
        .with_column("RN", row_number().over(latest_first))
        .filter(col("RN") == 1)
        .collect()
    )
    worst_rate = 0.0
    for load in latest_loads:
        parsed = load["ROWS_PARSED"] or 0
        errors = load["ERRORS_SEEN"] or 0
        rate = errors / parsed if parsed else (1.0 if errors else 0.0)
        worst_rate = max(worst_rate, rate)
    check(7, "Load errors per file under the limit",
          bool(latest_loads) and worst_rate <= MAX_LOAD_ERROR_RATE,
          f"{len(latest_loads)} files, worst error rate {worst_rate:.4%} "
          f"(limit {MAX_LOAD_ERROR_RATE:.1%})")

    passed = sum(results)
    print(f"{passed} of {len(results)} checks passed")
    return all(results)


# Entry point for running this step on its own
if __name__ == "__main__":
    # Make the project folder importable, then log in with the shared session.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from utils.session import get_session

    session = get_session()
    try:
        all_passed = main(session)
    finally:
        session.close()
    sys.exit(0 if all_passed else 1)
