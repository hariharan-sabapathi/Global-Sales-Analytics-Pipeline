"""
Step 4 of 4: TRANSFORMED -> CURATED (5 business tables for Power BI)

1. SALES_BY_COUNTRY         region + customer country, USD, returns split out
2. CATEGORY_PERFORMANCE     region + standard category, USD, profit margin
3. MONTHLY_SALES_TREND      year + month + region, USD
4. INDIA_SALES_VS_TARGET    India actuals vs monthly targets, INR
5. TOP_PRODUCTS_BY_REVENUE  USA + UK products ranked by revenue, USD
                            (UK postage and adjustment lines left out)

"Sales" means rows that are not returns and not zero-price rows.
Every table is rebuilt (overwrite) on each run.

Run on its own:  python snowpark/curated_load.py
"""

import sys
from pathlib import Path

from snowflake.snowpark import Session, Window
from snowflake.snowpark.functions import (
    coalesce,
    col,
    current_timestamp,
    date_trunc,
    lit,
    month,
    row_number,
    when,
    year,
)
from snowflake.snowpark.functions import round as round_
from snowflake.snowpark.functions import sum as sum_

DB = "GLOBAL_SALES_DB"

# A row counts as a sale when it is neither a return nor a zero-price row.
IS_SALE = ~col("IS_RETURN") & ~col("IS_ZERO_PRICE")

# UK stock codes that are charges or adjustments, not products
# (postage, carriage, manual entries, fees, samples, discounts).
# They stay in every sales total but are not ranked as products.
UK_NON_PRODUCT_CODES = ["POST", "DOT", "C2", "M", "S", "D", "AMAZONFEE",
                        "BANK CHARGES", "CRUK", "PADS", "B"]


def sales_only(column):
    """The column's value on sales rows, 0 on returns and zero-price rows."""
    return when(IS_SALE, col(column)).otherwise(lit(0))


def returns_only(column):
    """The column's value on return rows as a positive number, 0 otherwise."""
    return when(col("IS_RETURN"), -col(column)).otherwise(lit(0))


def main(session: Session) -> str:

    df_sales = session.table(f"{DB}.TRANSFORMED.GLOBAL_SALES_ORDER")

    # CURATED TABLE 1: SALES_BY_COUNTRY
    df_sales_by_country = (
        df_sales
        .group_by("SOURCE_REGION", "CUSTOMER_COUNTRY")
        .agg(
            sum_(sales_only("SALES_AMOUNT_USD")).alias("TOTAL_SALES_USD"),
            sum_(returns_only("SALES_AMOUNT_USD")).alias("RETURNS_USD"),
            sum_(sales_only("QUANTITY")).alias("TOTAL_QUANTITY"),
            sum_(when(IS_SALE, col("PROFIT_USD"))).alias("TOTAL_PROFIT_USD"),
        )
        .with_column("NET_SALES_USD", col("TOTAL_SALES_USD") - col("RETURNS_USD"))
        .with_column("INSERT_DTS", current_timestamp())
    )

    df_sales_by_country.write.mode("overwrite") \
        .save_as_table(f"{DB}.CURATED.SALES_BY_COUNTRY")

    # CURATED TABLE 2: CATEGORY_PERFORMANCE
    # Profit margin uses only rows that have a profit value, so rows with a
    # missing profit (all UK rows, some USA rows) don't lower the margin.
    df_category_performance = (
        df_sales
        .filter(IS_SALE)
        .group_by("SOURCE_REGION", "CATEGORY")
        .agg(
            sum_("SALES_AMOUNT_USD").alias("TOTAL_SALES_USD"),
            sum_("QUANTITY").alias("TOTAL_QUANTITY"),
            sum_("PROFIT_USD").alias("TOTAL_PROFIT_USD"),
            sum_(when(col("PROFIT_USD").is_not_null(), col("SALES_AMOUNT_USD")))
            .alias("SALES_WITH_PROFIT_USD"),
        )
        .with_column(
            "PROFIT_MARGIN",
            when(
                col("SALES_WITH_PROFIT_USD") != 0,
                round_(col("TOTAL_PROFIT_USD") / col("SALES_WITH_PROFIT_USD"), 4),
            ),
        )
        .drop("SALES_WITH_PROFIT_USD")
        .with_column("INSERT_DTS", current_timestamp())
    )

    df_category_performance.write.mode("overwrite") \
        .save_as_table(f"{DB}.CURATED.CATEGORY_PERFORMANCE")

    # CURATED TABLE 3: MONTHLY_SALES_TREND
    df_monthly_sales = (
        df_sales
        .with_column("YEAR", year(col("ORDER_DATE")))
        .with_column("MONTH", month(col("ORDER_DATE")))
        .with_column("MONTH_START", date_trunc("month", col("ORDER_DATE")))
        .group_by("YEAR", "MONTH", "MONTH_START", "SOURCE_REGION")
        .agg(
            sum_(sales_only("SALES_AMOUNT_USD")).alias("TOTAL_SALES_USD"),
            sum_(returns_only("SALES_AMOUNT_USD")).alias("RETURNS_USD"),
            sum_(sales_only("QUANTITY")).alias("TOTAL_QUANTITY"),
            sum_(when(IS_SALE, col("PROFIT_USD"))).alias("TOTAL_PROFIT_USD"),
        )
        .with_column("INSERT_DTS", current_timestamp())
    )

    df_monthly_sales.write.mode("overwrite") \
        .save_as_table(f"{DB}.CURATED.MONTHLY_SALES_TREND")

    # CURATED TABLE 4: INDIA_SALES_VS_TARGET (stays in INR: the targets are INR)
    # Every target month is kept, even if it had no sales.
    df_india_targets = (
        session.table(f"{DB}.RAW.INDIA_SALES_TARGETS")
        .with_column("YEAR", year(col("TARGET_MONTH")))
        .with_column("MONTH", month(col("TARGET_MONTH")))
    )

    df_india_actuals = (
        df_sales
        .filter(col("SOURCE_REGION") == "India")
        .with_column("YEAR", year(col("ORDER_DATE")))
        .with_column("MONTH", month(col("ORDER_DATE")))
        .group_by("YEAR", "MONTH", "CATEGORY")
        .agg(sum_("SALES_AMOUNT_LOCAL").alias("ACTUAL_SALES_INR"))
    )

    df_india_vs_target = (
        df_india_targets.join(
            df_india_actuals,
            (df_india_targets["YEAR"] == df_india_actuals["YEAR"])
            & (df_india_targets["MONTH"] == df_india_actuals["MONTH"])
            & (df_india_targets["CATEGORY"] == df_india_actuals["CATEGORY"]),
            how="left",
        )
        .select(
            df_india_targets["YEAR"].alias("YEAR"),
            df_india_targets["MONTH"].alias("MONTH"),
            df_india_targets["TARGET_MONTH"].alias("MONTH_START"),
            df_india_targets["CATEGORY"].alias("CATEGORY"),
            lit("INR").alias("CURRENCY"),
            coalesce(df_india_actuals["ACTUAL_SALES_INR"], lit(0)).alias("ACTUAL_SALES_INR"),
            df_india_targets["TARGET_AMOUNT"].alias("TARGET_INR"),
        )
        .with_column("VARIANCE_INR", col("ACTUAL_SALES_INR") - col("TARGET_INR"))
        .with_column(
            "PCT_OF_TARGET",
            when(col("TARGET_INR") != 0,
                 round_(col("ACTUAL_SALES_INR") / col("TARGET_INR"), 4)),
        )
        .with_column("INSERT_DTS", current_timestamp())
    )

    df_india_vs_target.write.mode("overwrite") \
        .save_as_table(f"{DB}.CURATED.INDIA_SALES_VS_TARGET")

    # CURATED TABLE 5: TOP_PRODUCTS_BY_REVENUE (USA and UK only:
    # the India file has categories but no products)
    is_uk_non_product = (col("SOURCE_REGION") == "UK") & col("PRODUCT_ID").isin(UK_NON_PRODUCT_CODES)
    df_product_sales = (
        df_sales
        .filter(IS_SALE & col("SOURCE_REGION").isin("USA", "UK") & ~is_uk_non_product)
        .group_by("SOURCE_REGION", "PRODUCT_ID", "PRODUCT_NAME")
        .agg(
            sum_("SALES_AMOUNT_USD").alias("TOTAL_SALES_USD"),
            sum_("QUANTITY").alias("TOTAL_QUANTITY"),
            sum_("PROFIT_USD").alias("TOTAL_PROFIT_USD"),
        )
    )

    window_spec = Window.partition_by("SOURCE_REGION") \
        .order_by(col("TOTAL_SALES_USD").desc(), col("PRODUCT_ID"), col("PRODUCT_NAME"))

    df_top_products = (
        df_product_sales
        .with_column("PRODUCT_RANK", row_number().over(window_spec))
        .with_column("INSERT_DTS", current_timestamp())
    )

    df_top_products.write.mode("overwrite") \
        .save_as_table(f"{DB}.CURATED.TOP_PRODUCTS_BY_REVENUE")

    print("CURATED tables built:")
    for table in ["SALES_BY_COUNTRY", "CATEGORY_PERFORMANCE", "MONTHLY_SALES_TREND",
                  "INDIA_SALES_VS_TARGET", "TOP_PRODUCTS_BY_REVENUE"]:
        print(f"  {table:<24} {session.table(f'{DB}.CURATED.{table}').count():>7,} rows")

    return "TRANSFORMED -> CURATED load completed successfully"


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
