"""
Runs the Global Sales pipeline on demand, one step after another:

    1. raw_load          S3 -> STAGING -> RAW (+ load audit)
    2. transformed_load  RAW -> TRANSFORMED.GLOBAL_SALES_ORDER
    3. run_checks        7 data quality checks
    4. curated_load      TRANSFORMED -> 5 CURATED tables for Power BI

Stops at the first step that fails and exits with code 1. If a quality
check fails, the curated step does not run, so Power BI keeps the last
good data.

    python run_pipeline.py
"""

import sys
import time
from datetime import datetime

from snowflake.snowpark.exceptions import SnowparkSQLException

from snowpark import curated_load, raw_load, run_checks, transformed_load
from utils.session import get_session

DB = "GLOBAL_SALES_DB"

STEPS = [
    ("raw_load", raw_load.main),
    ("transformed_load", transformed_load.main),
    ("run_checks", run_checks.main),
    ("curated_load", curated_load.main),
]

SUMMARY_TABLES = {
    "STAGING": ["INDIA_ORDERS", "INDIA_ORDER_DETAILS", "USA_SALES_ORDER_CP", "UK_SALES_ORDER_CP"],
    "RAW": ["INDIA_ORDERS", "INDIA_ORDER_DETAILS", "USA_SALES_ORDER", "UK_SALES_ORDER"],
    "TRANSFORMED": ["GLOBAL_SALES_ORDER"],
    "CURATED": ["SALES_BY_COUNTRY", "CATEGORY_PERFORMANCE", "MONTHLY_SALES_TREND",
                "INDIA_SALES_VS_TARGET", "TOP_PRODUCTS_BY_REVENUE"],
}


def print_summary(session) -> None:
    print("\nRows per layer:")
    for schema, tables in SUMMARY_TABLES.items():
        for table in tables:
            rows = session.table(f"{DB}.{schema}.{table}").count()
            print(f"  {schema + '.' + table:<38} {rows:>9,}")


def main() -> int:
    run_start = time.perf_counter()
    print(f"Global Sales pipeline started at {datetime.now():%Y-%m-%d %H:%M:%S}")
    session = get_session()

    try:
        for number, (name, step) in enumerate(STEPS, start=1):
            print(f"\n[{number}/{len(STEPS)}] {name} started at {datetime.now():%H:%M:%S}")
            step_start = time.perf_counter()

            # SQL errors from Snowflake and missing files stop the run with a
            # short message. Any other error stops it with a full traceback.
            try:
                result = step(session)
            except (SnowparkSQLException, RuntimeError) as error:
                print(f"[{number}/{len(STEPS)}] {name} FAILED: {error}")
                print("Pipeline stopped. Fix the problem and run it again (see RUNBOOK.md).")
                return 1

            seconds = time.perf_counter() - step_start
            if result is False:  # run_checks returns False when a check fails
                print(f"[{number}/{len(STEPS)}] {name} FAILED after {seconds:.1f}s")
                print("Pipeline stopped before the curated step. "
                      "Power BI keeps the last good data (see RUNBOOK.md, section 1).")
                return 1
            print(f"[{number}/{len(STEPS)}] {name} finished in {seconds:.1f}s")

        print_summary(session)
        print("\nAll 7 quality checks passed.")
        print(f"Pipeline finished successfully in {time.perf_counter() - run_start:.1f}s")
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
