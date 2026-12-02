"""
Step 1 of 4: S3 -> STAGING -> RAW

1. Empties the STAGING tables and loads every file from the S3 stages
   with COPY INTO (named file formats, ON_ERROR = 'ABORT_STATEMENT').
2. Writes one row per loaded file into RAW.LOAD_AUDIT
   (rows parsed, rows loaded, errors seen).
3. Builds the typed RAW tables from the text-only STAGING tables:
   dates parsed, amounts converted to numbers, blank India rows dropped.
   The two reference files (FX rates, category map) are typed too.

Run on its own:  python snowpark/raw_load.py
"""

import sys
from pathlib import Path

from snowflake.snowpark import Session

DB = "GLOBAL_SALES_DB"
SALES_STAGE = f"@{DB}.STAGING.SALES_STAGE"
REFERENCE_STAGE = f"@{DB}.STAGING.REFERENCE_STAGE"

STAGING_TABLES = [
    "INDIA_ORDERS",
    "INDIA_ORDER_DETAILS",
    "INDIA_SALES_TARGETS",
    "USA_SALES_ORDER_CP",
    "UK_SALES_ORDER_CP",
    "FX_RATES_USD",
    "CATEGORY_MAP",
]


def copy_into(session: Session, table: str, source: str, file_format: str,
              match_by_column_name: bool = False) -> int:
    """Load one file into a STAGING table and record the result in RAW.LOAD_AUDIT."""
    match_option = "MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE" if match_by_column_name else ""
    results = session.sql(f"""
        COPY INTO {DB}.STAGING.{table}
        FROM {source}
        FILE_FORMAT = (FORMAT_NAME = '{DB}.STAGING.{file_format}')
        {match_option}
        ON_ERROR = 'ABORT_STATEMENT'
    """).collect()

    rows_loaded = 0
    for result in results:
        info = {key.lower(): value for key, value in result.as_dict().items()}
        # When no file matches the path, COPY returns only a "status" column.
        file_name = info.get("file", source)
        loaded = info.get("rows_loaded") or 0
        rows_loaded += loaded
        session.sql(
            f"""
            INSERT INTO {DB}.RAW.LOAD_AUDIT
                (FILE_NAME, STATUS, ROWS_PARSED, ROWS_LOADED, ERRORS_SEEN, FIRST_ERROR, LOADED_AT)
            SELECT ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP()
            """,
            params=[
                file_name,
                info.get("status"),
                info.get("rows_parsed") or 0,
                loaded,
                info.get("errors_seen") or 0,
                info.get("first_error"),
            ],
        ).collect()

    if rows_loaded == 0:
        raise RuntimeError(f"No rows loaded from {source}. Is the file uploaded to S3?")
    print(f"  {table:<22} {rows_loaded:>9,} rows loaded")
    return rows_loaded


def main(session: Session) -> str:

    # EMPTY STAGING TABLES
    # TRUNCATE also clears Snowflake's load history for the table,
    # so COPY INTO loads the same files again on every run.
    for table in STAGING_TABLES:
        session.sql(f"TRUNCATE TABLE {DB}.STAGING.{table}").collect()

    print("Loading files from S3 into STAGING:")

    # LOAD INDIA CSV FILES
    copy_into(session, "INDIA_ORDERS", f"{SALES_STAGE}/india/orders.csv", "CSV_STANDARD")
    copy_into(session, "INDIA_ORDER_DETAILS", f"{SALES_STAGE}/india/order_details.csv", "CSV_STANDARD")
    copy_into(session, "INDIA_SALES_TARGETS", f"{SALES_STAGE}/india/sales_targets.csv", "CSV_STANDARD")

    # LOAD USA PARQUET FILE
    copy_into(session, "USA_SALES_ORDER_CP", f"{SALES_STAGE}/usa/usa_orders.parquet",
              "PARQUET_STANDARD", match_by_column_name=True)

    # LOAD UK CSV FILE (Latin-1 encoded)
    copy_into(session, "UK_SALES_ORDER_CP", f"{SALES_STAGE}/uk/uk_orders.csv", "CSV_LATIN1")

    # LOAD REFERENCE FILES
    copy_into(session, "FX_RATES_USD", f"{REFERENCE_STAGE}/fx_rates_usd.csv", "CSV_STANDARD")
    copy_into(session, "CATEGORY_MAP", f"{REFERENCE_STAGE}/category_map.csv", "CSV_STANDARD")

    print("Building typed RAW tables:")

    # INDIA RAW TABLES
    # The orders file ends with blank rows (no ORDER_ID): they are dropped here.
    df_india_orders = session.sql(f"""
        SELECT
            ORDER_ID,
            TO_DATE(ORDER_DATE, 'DD-MM-YYYY') AS ORDER_DATE,
            CUSTOMER_NAME,
            STATE,
            CITY,
            CURRENT_TIMESTAMP() AS INSERT_DTS
        FROM {DB}.STAGING.INDIA_ORDERS
        WHERE NULLIF(TRIM(ORDER_ID), '') IS NOT NULL
    """)

    df_india_orders.write.mode("overwrite") \
        .save_as_table(f"{DB}.RAW.INDIA_ORDERS")

    staged_orders = session.table(f"{DB}.STAGING.INDIA_ORDERS").count()
    kept_orders = session.table(f"{DB}.RAW.INDIA_ORDERS").count()
    print(f"  INDIA_ORDERS           {kept_orders:>9,} rows ({staged_orders - kept_orders} blank rows dropped)")

    df_india_order_details = session.sql(f"""
        SELECT
            ORDER_ID,
            TO_NUMBER(REPLACE(AMOUNT, ',', ''), 18, 2) AS AMOUNT,
            TO_NUMBER(REPLACE(PROFIT, ',', ''), 18, 2) AS PROFIT,
            TO_NUMBER(QUANTITY) AS QUANTITY,
            CATEGORY,
            SUB_CATEGORY,
            CURRENT_TIMESTAMP() AS INSERT_DTS
        FROM {DB}.STAGING.INDIA_ORDER_DETAILS
    """)

    df_india_order_details.write.mode("overwrite") \
        .save_as_table(f"{DB}.RAW.INDIA_ORDER_DETAILS")

    # Targets are monthly, written like "Apr-18".
    df_india_sales_targets = session.sql(f"""
        SELECT
            ORDER_MONTH,
            TO_DATE(ORDER_MONTH, 'MON-YY') AS TARGET_MONTH,
            CATEGORY,
            TO_NUMBER(REPLACE(TARGET, ',', ''), 18, 2) AS TARGET_AMOUNT,
            CURRENT_TIMESTAMP() AS INSERT_DTS
        FROM {DB}.STAGING.INDIA_SALES_TARGETS
    """)

    df_india_sales_targets.write.mode("overwrite") \
        .save_as_table(f"{DB}.RAW.INDIA_SALES_TARGETS")

    # USA RAW TABLE
    df_usa_sales = session.sql(f"""
        SELECT
            TO_NUMBER("Row ID")                    AS ROW_ID,
            "Order ID"                             AS ORDER_ID,
            TO_DATE("Order Date", 'MM/DD/YYYY')    AS ORDER_DATE,
            TO_DATE("Ship Date", 'MM/DD/YYYY')     AS SHIP_DATE,
            "Ship Mode"                            AS SHIP_MODE,
            "Customer ID"                          AS CUSTOMER_ID,
            "Country"                              AS COUNTRY,
            "City"                                 AS CITY,
            "State"                                AS STATE,
            "Postal Code"                          AS POSTAL_CODE,
            "Region"                               AS REGION,
            "Product ID"                           AS PRODUCT_ID,
            "Category"                             AS CATEGORY,
            "Sub-Category"                         AS SUB_CATEGORY,
            "Product Name"                         AS PRODUCT_NAME,
            TRY_TO_NUMBER(REPLACE("Sales", ',', ''), 18, 4)    AS SALES,
            TRY_TO_NUMBER(REPLACE("Quantity", ',', ''))        AS QUANTITY,
            TRY_TO_NUMBER(REPLACE("Discount", ',', ''), 18, 4) AS DISCOUNT,
            TRY_TO_NUMBER(REPLACE("Profit", ',', ''), 18, 4)   AS PROFIT,
            CURRENT_TIMESTAMP() AS INSERT_DTS
        FROM {DB}.STAGING.USA_SALES_ORDER_CP
    """)

    df_usa_sales.write.mode("overwrite") \
        .save_as_table(f"{DB}.RAW.USA_SALES_ORDER")

    # UK RAW TABLE
    # Invoice dates look like "12/1/2010 8:26".
    df_uk_sales = session.sql(f"""
        SELECT
            INVOICE_NO AS ORDER_ID,
            STOCK_CODE AS PRODUCT_ID,
            DESCRIPTION AS PRODUCT_DESCRIPTION,
            TRY_TO_NUMBER(QUANTITY) AS QUANTITY,
            TO_TIMESTAMP_NTZ(INVOICE_DATE, 'MM/DD/YYYY HH24:MI') AS ORDER_DATE,
            TRY_TO_NUMBER(REPLACE(UNIT_PRICE, ',', ''), 18, 4) AS UNIT_PRICE,
            CUSTOMER_ID,
            COUNTRY,
            CURRENT_TIMESTAMP() AS INSERT_DTS
        FROM {DB}.STAGING.UK_SALES_ORDER_CP
    """)

    df_uk_sales.write.mode("overwrite") \
        .save_as_table(f"{DB}.RAW.UK_SALES_ORDER")

    # REFERENCE: DAILY EXCHANGE RATES (one row per day per currency)
    df_fx_rates = session.sql(f"""
        SELECT
            TO_DATE(RATE_DATE, 'YYYY-MM-DD') AS RATE_DATE,
            TRIM(CURRENCY) AS CURRENCY,
            TO_NUMBER(UNITS_PER_USD, 18, 8) AS UNITS_PER_USD,
            TO_BOOLEAN(IS_CARRIED_FORWARD) AS IS_CARRIED_FORWARD,
            CURRENT_TIMESTAMP() AS INSERT_DTS
        FROM {DB}.STAGING.FX_RATES_USD
    """)

    df_fx_rates.write.mode("overwrite") \
        .save_as_table(f"{DB}.RAW.FX_RATES_USD")

    # REFERENCE: CATEGORY MAP (an empty RAW_CATEGORY means "no category in the file")
    df_category_map = session.sql(f"""
        SELECT
            TRIM(SOURCE_REGION) AS SOURCE_REGION,
            TRIM(RAW_CATEGORY) AS RAW_CATEGORY,
            TRIM(STANDARD_CATEGORY) AS STANDARD_CATEGORY,
            CURRENT_TIMESTAMP() AS INSERT_DTS
        FROM {DB}.STAGING.CATEGORY_MAP
    """)

    df_category_map.write.mode("overwrite") \
        .save_as_table(f"{DB}.RAW.CATEGORY_MAP")

    for table in ["INDIA_ORDER_DETAILS", "INDIA_SALES_TARGETS", "USA_SALES_ORDER",
                  "UK_SALES_ORDER", "FX_RATES_USD", "CATEGORY_MAP"]:
        print(f"  {table:<22} {session.table(f'{DB}.RAW.{table}').count():>9,} rows")

    return "S3 -> STAGING -> RAW load completed successfully"


# Entry point for running this step on its own
if __name__ == "__main__":
    # Make the project folder importable, then log in with the shared session.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from utils.session import get_session

    session = get_session()
    try:
        print(main(session))
    finally:
        session.close()
