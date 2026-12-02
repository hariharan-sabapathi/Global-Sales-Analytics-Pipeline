"""
Step 2 of 4: RAW -> TRANSFORMED.GLOBAL_SALES_ORDER

Builds one global sales table, one row per sales line:
- India: orders joined to order details
- USA:   one row per Parquet row (keeps its Row ID)
- UK:    exact duplicate rows removed first
Then, for every row:
- SOURCE_REGION records which file the row came from (India / USA / UK)
- CUSTOMER_COUNTRY gets standard country names
- CATEGORY comes from the category map (RAW_CATEGORY keeps the original)
- amounts are kept in the local currency and converted to USD with the
  daily rate for the order date (a plain join on date + currency)
- UK returns and zero-price rows are flagged

Run on its own:  python snowpark/transformed_load.py
"""

import sys
from pathlib import Path

from snowflake.snowpark import Session
from snowflake.snowpark.functions import (
    coalesce,
    col,
    current_timestamp,
    lit,
    to_date,
    when,
)
from snowflake.snowpark.functions import round as round_
from snowflake.snowpark.types import DecimalType, LongType, StringType

DB = "GLOBAL_SALES_DB"
TARGET_TABLE = f"{DB}.TRANSFORMED.GLOBAL_SALES_ORDER"


def null_of(data_type):
    """A typed NULL, so the three regions union cleanly."""
    return lit(None).cast(data_type)


def standard_country(country):
    """Standard customer country names. Other names are already standard."""
    return (
        when(country == "USA", lit("United States"))
        .when(country == "EIRE", lit("Ireland"))
        .when(country == "Unspecified", lit("Unknown"))
        .when(country == "European Community", lit("Europe"))
        .otherwise(country)
    )


def main(session: Session) -> str:

    # INDIA (orders + order_details), amounts in INR
    df_orders = session.table(f"{DB}.RAW.INDIA_ORDERS")
    df_details = session.table(f"{DB}.RAW.INDIA_ORDER_DETAILS")

    df_india = df_orders.join(
        df_details, df_orders["ORDER_ID"] == df_details["ORDER_ID"]
    ).select(
        lit("India").alias("SOURCE_REGION"),
        null_of(LongType()).alias("SOURCE_ROW_ID"),
        df_orders["ORDER_ID"].alias("ORDER_ID"),
        df_orders["ORDER_DATE"].alias("ORDER_DATE"),
        lit("India").alias("COUNTRY"),
        df_orders["STATE"].alias("STATE"),
        df_orders["CITY"].alias("CITY"),
        df_details["CATEGORY"].alias("RAW_CATEGORY"),
        df_details["SUB_CATEGORY"].alias("SUB_CATEGORY"),
        null_of(StringType()).alias("PRODUCT_ID"),
        null_of(StringType()).alias("PRODUCT_NAME"),
        df_details["QUANTITY"].alias("QUANTITY"),
        lit("INR").alias("CURRENCY"),
        df_details["AMOUNT"].alias("SALES_AMOUNT_LOCAL"),
        df_details["PROFIT"].alias("PROFIT_LOCAL"),
        lit(False).alias("IS_RETURN"),
        lit(False).alias("IS_ZERO_PRICE"),
    )

    # USA, amounts in USD
    # ROW_ID is kept: the file has sales lines that are identical apart from it.
    df_usa = session.table(f"{DB}.RAW.USA_SALES_ORDER").select(
        lit("USA").alias("SOURCE_REGION"),
        col("ROW_ID").alias("SOURCE_ROW_ID"),
        col("ORDER_ID"),
        col("ORDER_DATE"),
        col("COUNTRY"),
        col("STATE"),
        col("CITY"),
        col("CATEGORY").alias("RAW_CATEGORY"),
        col("SUB_CATEGORY"),
        col("PRODUCT_ID"),
        col("PRODUCT_NAME"),
        col("QUANTITY"),
        lit("USD").alias("CURRENCY"),
        col("SALES").alias("SALES_AMOUNT_LOCAL"),
        col("PROFIT").alias("PROFIT_LOCAL"),
        lit(False).alias("IS_RETURN"),
        lit(False).alias("IS_ZERO_PRICE"),
    )

    # UK, amounts in GBP
    # Remove exact duplicate rows (same value in every source column).
    df_uk_raw = session.table(f"{DB}.RAW.UK_SALES_ORDER").drop("INSERT_DTS")
    df_uk_unique = df_uk_raw.distinct()
    uk_rows = df_uk_raw.count()
    uk_unique_rows = df_uk_unique.count()
    print(f"UK exact duplicate rows removed: {uk_rows - uk_unique_rows:,} "
          f"({uk_rows:,} -> {uk_unique_rows:,})")

    df_uk = df_uk_unique.select(
        lit("UK").alias("SOURCE_REGION"),
        null_of(LongType()).alias("SOURCE_ROW_ID"),
        col("ORDER_ID"),
        to_date(col("ORDER_DATE")).alias("ORDER_DATE"),
        col("COUNTRY"),
        null_of(StringType()).alias("STATE"),
        null_of(StringType()).alias("CITY"),
        null_of(StringType()).alias("RAW_CATEGORY"),
        null_of(StringType()).alias("SUB_CATEGORY"),
        col("PRODUCT_ID"),
        col("PRODUCT_DESCRIPTION").alias("PRODUCT_NAME"),
        col("QUANTITY"),
        lit("GBP").alias("CURRENCY"),
        (col("QUANTITY") * col("UNIT_PRICE")).alias("SALES_AMOUNT_LOCAL"),
        null_of(DecimalType(18, 4)).alias("PROFIT_LOCAL"),
        # Cancelled invoices start with "C"; a negative quantity is also a return.
        (col("ORDER_ID").startswith("C") | (col("QUANTITY") < 0)).alias("IS_RETURN"),
        (col("UNIT_PRICE") == 0).alias("IS_ZERO_PRICE"),
    )

    # UNION ALL REGIONS (schema-safe)
    df_sales = df_india.union_by_name(df_usa).union_by_name(df_uk)

    # CATEGORY MAP: (region, raw category) -> standard category
    # An empty raw category (UK) is matched as an empty string.
    df_category_map = session.table(f"{DB}.RAW.CATEGORY_MAP").select(
        col("SOURCE_REGION").alias("MAP_SOURCE_REGION"),
        coalesce(col("RAW_CATEGORY"), lit("")).alias("MAP_RAW_CATEGORY"),
        col("STANDARD_CATEGORY").alias("CATEGORY"),
    )

    # DAILY EXCHANGE RATES: one row per calendar day per currency
    df_fx_rates = session.table(f"{DB}.RAW.FX_RATES_USD").select(
        col("RATE_DATE"),
        col("CURRENCY").alias("FX_CURRENCY"),
        col("UNITS_PER_USD"),
    )

    # Left joins: a missing category or rate shows up as NULL,
    # which run_checks.py catches before the curated step.
    df_joined = (
        df_sales
        .join(
            df_category_map,
            (df_sales["SOURCE_REGION"] == df_category_map["MAP_SOURCE_REGION"])
            & (coalesce(df_sales["RAW_CATEGORY"], lit("")) == df_category_map["MAP_RAW_CATEGORY"]),
            how="left",
        )
        .join(
            df_fx_rates,
            (df_sales["ORDER_DATE"] == df_fx_rates["RATE_DATE"])
            & (df_sales["CURRENCY"] == df_fx_rates["FX_CURRENCY"]),
            how="left",
        )
    )

    df_global_sales = df_joined.select(
        col("SOURCE_REGION"),
        col("SOURCE_ROW_ID"),
        col("ORDER_ID"),
        col("ORDER_DATE"),
        standard_country(col("COUNTRY")).alias("CUSTOMER_COUNTRY"),
        col("STATE"),
        col("CITY"),
        col("RAW_CATEGORY"),
        col("CATEGORY"),
        col("SUB_CATEGORY"),
        col("PRODUCT_ID"),
        col("PRODUCT_NAME"),
        col("QUANTITY"),
        col("CURRENCY"),
        col("UNITS_PER_USD"),
        col("SALES_AMOUNT_LOCAL"),
        round_(col("SALES_AMOUNT_LOCAL") / col("UNITS_PER_USD"), 2).alias("SALES_AMOUNT_USD"),
        col("PROFIT_LOCAL"),
        round_(col("PROFIT_LOCAL") / col("UNITS_PER_USD"), 2).alias("PROFIT_USD"),
        col("IS_RETURN"),
        col("IS_ZERO_PRICE"),
        current_timestamp().alias("INSERT_DTS"),
    )

    # Write TRANSFORMED table
    df_global_sales.write.mode("overwrite").save_as_table(TARGET_TABLE)

    # Short summary of what was built
    df_result = session.table(TARGET_TABLE)
    print("TRANSFORMED.GLOBAL_SALES_ORDER rows by region:")
    for row in df_result.group_by("SOURCE_REGION").count().sort("SOURCE_REGION").collect():
        print(f"  {row['SOURCE_REGION']:<6} {row['COUNT']:>9,}")
    print(f"  total  {df_result.count():>9,}")
    print(f"UK rows flagged as returns:    {df_result.filter(col('IS_RETURN')).count():,}")
    print(f"UK rows flagged as zero price: {df_result.filter(col('IS_ZERO_PRICE')).count():,}")

    return "RAW -> TRANSFORMED load completed successfully"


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
