# Global Sales Analytics Pipeline

![Snowflake](https://img.shields.io/badge/Snowflake-29B5E8?style=flat&logo=snowflake&logoColor=white)
![Snowpark](https://img.shields.io/badge/Snowpark-1F3A68?style=flat&logo=snowflake&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?style=flat&logo=python&logoColor=white)
![AWS
S3](https://img.shields.io/badge/AWS%20S3-569A31?style=flat&logo=amazons3&logoColor=white)
![Power
BI](https://img.shields.io/badge/Power%20BI-F2C811?style=flat&logo=powerbi&logoColor=black)

------------------------------------------------------------------------

## Project Overview

This project is a **batch pipeline that combines sales data from three
regions** into one model in Snowflake. India sends CSV files in Indian
rupees, the USA sends a Parquet file in US dollars, and the UK sends a
CSV file in British pounds. The files differ in format, currency,
category names, and country names, and they contain real data-quality
problems.

The pipeline loads the files from Amazon S3 into Snowflake, cleans and
standardizes them with **Snowpark (Python)**, converts every amount to
US dollars with daily exchange rates, and builds **5 business tables**
that a Power BI report reads.

The project follows an **ELT approach**: files are loaded first, then
all cleaning and modelling runs inside Snowflake. One command,
`python run_pipeline.py`, runs the four steps in order and stops if a
data quality check fails.

## Architecture

![Architecture](docs/architecture.png)

**Pipeline flow**

1.  **Source files** -- India (3 CSV files), USA (1 Parquet file) and UK
    (1 CSV file), plus two reference files: daily exchange rates and a
    category map.
2.  **Amazon S3** -- Stores the files in one bucket under two prefixes,
    `data/` and `reference/`.
3.  **Snowflake STAGING** -- `COPY INTO` loads each file into a text-only
    landing table through a storage integration and an external stage.
    Every load is recorded in `RAW.LOAD_AUDIT`.
4.  **RAW** -- Snowpark converts the text into dates and numbers and
    drops blank rows.
5.  **TRANSFORMED** -- Snowpark joins and unions the three regions into
    one table, maps categories and countries, converts amounts to USD,
    removes duplicates, and flags returns.
6.  **Quality checks** -- 7 checks run on the transformed table. If any
    check fails, the run stops before the curated layer is rebuilt.
7.  **CURATED** -- Snowpark builds 5 business tables in USD (India's
    target comparison stays in INR).
8.  **Power BI** -- Reads the curated tables.

See [`docs/architecture_detailed.png`](docs/architecture_detailed.png)
for a more detailed diagram.

## Tech Stack

  Technology          Purpose
  ------------------- ---------------------------------------------------------
  Amazon S3 and IAM   Stores the source and reference files; a read-only role lets Snowflake read them
  Snowflake           Loads the files and stores every layer
  Snowpark (Python)   Runs all transformations and quality checks inside Snowflake
  SQL                 One-time Snowflake setup, `COPY INTO`, and validation queries
  Python              The pipeline runner, key-pair setup, and exchange-rate download
  Power BI            Dashboard on the curated tables

## Key Features

-   **Multi-format ingestion:** Loads India CSV, USA Parquet, and UK CSV
    files from an external S3 stage into Snowflake using `COPY INTO`.
-   **Load audit:** Records rows parsed, loaded, and rejected for every
    file in `RAW.LOAD_AUDIT`, so skipped rows are never silent.
-   **Layered data models:** Organizes data into STAGING, RAW,
    TRANSFORMED, and CURATED layers.
-   **Currency conversion:** Converts Indian rupees and British pounds
    to US dollars using daily exchange rates, so all regions can be
    compared in one currency.
-   **Consistent categories and countries:** A category map merges
    inconsistent names (for example, `Tech` and `technologies`), and
    country names are standardized.
-   **Returns and duplicates:** Cancelled UK invoices are flagged as
    returns instead of being counted as sales, and 2,327 exact duplicate
    rows are removed.
-   **Credential separation:** Uses environment variables for
    connection settings and Snowflake key-pair authentication, and an
    AWS storage integration rather than embedding credentials in SQL
    files.
-   **Data quality:** Includes 7 checks that run before the curated
    layer is built. If any check fails, the run stops. All 7 passed
    during the validated project run.

## Why Snowpark and a Python Runner

The transformations are written in **Snowpark**, so the Python code is
translated to SQL and runs inside Snowflake's warehouse. No data is
pulled to the laptop, and the same DataFrame code would scale to much
larger files.

The source data is a fixed historical extract, so it doesn't need a
scheduler. A small Python runner executes the four Snowpark steps in
order and stops if a quality check fails. If the data arrived
regularly, it could be scheduled with Airflow, as in my
[Real-Time Subscription Data Platform](https://github.com/hariharan-sabapathi/Real-Time-Subscription-Data-Platform)
project.

## Data Issues Found and Fixed

The three source datasets are real public data. Profiling them showed
these problems, and the pipeline handles each one:

-   **3 currencies:** India is in INR, the USA in USD, and the UK in
    GBP. All amounts are converted to USD so regions can be compared.
-   **4 USA category names** (`OfficeSupply`, `Furni`, `Tech`,
    `technologies`) split one category into two. A category map gives
    every row one standard category.
-   **37 customer countries** are in the "UK" file. Each row records its
    source region separately from the customer's country.
-   **5,390 lines from cancelled UK invoices** (invoice numbers starting
    with `C`) and 901 other lines with a negative quantity are flagged
    as returns and reported separately from sales.
-   **1,697 UK rows with a price of zero** are flagged and left out of
    sales totals.
-   **2,327 exact duplicate rows** in the UK file are removed.
-   **60 blank rows** in the India orders file are dropped.
-   **Non-standard country names** in the UK file (`EIRE`,
    `Unspecified`, `European Community`, `USA`) are standardized.
-   **25 UK rows use Latin-1 encoding** (a `£` sign in gift-voucher
    descriptions). The UK file is read with a Latin-1 file format, so
    these rows load instead of being rejected.
-   **UK postage and adjustment lines** (stock codes such as `POST`,
    `DOT` and `M`) stay in sales totals but are not ranked as products.

Counts come from profiling the source files. The 7 quality checks
confirm that each fix holds on every run.

## Repository Structure

``` text
Global-Sales-Analytics-Pipeline/
├── run_pipeline.py              # Runs the 4 steps in order, stops on failure
├── .env.example                 # Safe environment-variable template
├── requirements.txt             # Python packages
├── SETUP_GUIDE.md               # AWS, Snowflake, and Power BI setup
├── RUNBOOK.md                   # Operations and troubleshooting
├── run_commands.txt             # Useful commands
├── snowflake/
│   ├── 01_setup_account.sql     # Warehouse, database, schemas, role, service user
│   ├── 02_storage_integration.sql   # S3 storage integration
│   ├── 03_stage_formats_tables.sql  # File formats, stages, landing and audit tables
│   └── 04_validation_queries.sql    # Read-only checks to run by hand
├── aws/                         # IAM read policy and trust policy
├── snowpark/
│   ├── raw_load.py              # S3 -> STAGING -> RAW, load audit
│   ├── transformed_load.py      # RAW -> TRANSFORMED.GLOBAL_SALES_ORDER
│   ├── run_checks.py            # 7 data quality checks
│   └── curated_load.py          # 5 CURATED business tables
├── utils/
│   └── session.py               # Shared Snowpark session (key-pair login)
├── scripts/
│   ├── generate_snowflake_keypair.py
│   └── fetch_fx_rates.py        # Downloads daily exchange rates once
├── keys/                        # Private key lives here (git-ignored)
├── data/
│   ├── india/                   # orders.csv, order_details.csv, sales_targets.csv
│   ├── usa/usa_orders.parquet
│   ├── uk/uk_orders.csv
│   └── reference/               # fx_rates_usd.csv, category_map.csv
├── docs/                        # Architecture diagrams and dashboard screenshots
└── powerbi/                     # Power BI report (.pbix) and PDF export
```

## Getting Started

The complete setup instructions are in
[`SETUP_GUIDE.md`](SETUP_GUIDE.md). The main steps are:

1.  **Install the Python packages:**

    ``` bash
    pip install -r requirements.txt
    ```

2.  **Configure Snowflake:** Generate the key pair with
    `scripts/generate_snowflake_keypair.py`, then run
    `snowflake/01_setup_account.sql`.

3.  **Connect Snowflake to S3:** Create the IAM policy and role from the
    files in `aws/`, then run `snowflake/02_storage_integration.sql` and
    `snowflake/03_stage_formats_tables.sql`.

4.  **Upload the files:** Run `scripts/fetch_fx_rates.py` once, then
    upload `data/` to the bucket's `data/` prefix and `data/reference/`
    to its `reference/` prefix.

5.  **Configure environment variables:** Copy `.env.example` to `.env`
    and enter your own Snowflake settings. Keep `.env` private and do
    not commit it.

6.  **Run the pipeline:**

    ``` bash
    python run_pipeline.py
    ```

The pipeline runs only when you start it. Every step rebuilds its
tables, so it is safe to run again.

## Pipeline Implementation

### 1. Load the files (`raw_load.py`)

The step empties the STAGING tables and runs one `COPY INTO` per file
from the external stages. Three named file formats describe the files:
`CSV_STANDARD` (UTF-8 CSV), `CSV_LATIN1` (the UK file), and
`PARQUET_STANDARD`. Every load uses `ON_ERROR = 'ABORT_STATEMENT'`, and
the result of each `COPY INTO` (rows parsed, rows loaded, errors seen,
first error) is written to `RAW.LOAD_AUDIT`.

The landing tables hold every column as text. The step then builds the
typed RAW tables: dates are parsed with each region's format, amounts
with thousands separators become numbers, and the 60 blank India order
rows are dropped. The exchange-rate and category-map files are loaded
into RAW the same way.

### 2. Build one global sales table (`transformed_load.py`)

The step builds `TRANSFORMED.GLOBAL_SALES_ORDER`, one row per sales
line:

-   **India:** orders joined to order details.
-   **USA:** one row per Parquet row. `SOURCE_ROW_ID` keeps the file's
    Row ID, because the file contains sales lines that are identical
    apart from it.
-   **UK:** exact duplicate rows are removed before anything else, and
    the number removed is printed.

The three regions are combined with `union_by_name`. Then every row
gets:

-   `SOURCE_REGION` (`India`, `USA`, `UK`) and a standardized
    `CUSTOMER_COUNTRY`.
-   `RAW_CATEGORY` (as delivered) and `CATEGORY` (from the category map,
    joined on region and raw category).
-   `CURRENCY`, `SALES_AMOUNT_LOCAL`, `SALES_AMOUNT_USD`,
    `PROFIT_LOCAL`, and `PROFIT_USD`. The exchange-rate file has a row
    for every calendar day, so conversion is a plain join on order date
    and currency: `AMOUNT_USD = AMOUNT_LOCAL / UNITS_PER_USD`.
-   `IS_RETURN` (UK invoice starting with `C`, or a negative quantity)
    and `IS_ZERO_PRICE` (UK unit price of 0).

### 3. Check the data (`run_checks.py`)

Seven checks run on the transformed table, and each prints `PASS` or
`FAIL` with its numbers:

1.  No empty `ORDER_ID`.
2.  No duplicate rows left.
3.  Every row has a `CATEGORY` from the map.
4.  Every row has `SALES_AMOUNT_USD` (no missing exchange rate).
5.  `SALES_AMOUNT_USD >= 0` unless the row is a return.
6.  India + USA + UK rows = total rows.
7.  In the latest load of each file, rejected rows stay under 0.1% of
    rows parsed.

If any check fails, the runner stops before the curated step, so Power
BI keeps showing the last good data. `RUNBOOK.md` explains how to
investigate each check.

### 4. Build the business tables (`curated_load.py`)

"Sales" means rows that are neither returns nor zero-price rows.

  Table                       Grain                          Currency
  --------------------------- ------------------------------ -------------------------
  `SALES_BY_COUNTRY`          region + customer country      USD, with `RETURNS_USD` and `NET_SALES_USD`
  `CATEGORY_PERFORMANCE`      region + standard category     USD, profit margin where profit exists
  `MONTHLY_SALES_TREND`       year + month + region          USD
  `INDIA_SALES_VS_TARGET`     month + category (India)       INR, because the targets are in INR
  `TOP_PRODUCTS_BY_REVENUE`   product, ranked within region  USD, USA and UK only

### 5. Run everything (`run_pipeline.py`)

The runner opens one Snowpark session with key-pair login and calls the
four steps in order. It prints a start line and a duration for each
step, stops at the first failure with a non-zero exit code, and ends
with the number of rows in each layer. Each step can also run on its
own, for example `python snowpark/run_checks.py`.

## Validation Results

The project was run end to end on the full source files. The validated
run included:

-   **5 sales files and 2 reference files** loaded, with **0 rejected
    rows** in `RAW.LOAD_AUDIT`.
-   **320,420 rows** in `TRANSFORMED.GLOBAL_SALES_ORDER`: India 1,500,
    USA 25,234, and UK 293,686.
-   **2,327 exact duplicate rows** removed from the UK file (296,013 ->
    293,686).
-   **60 blank rows** dropped from the India orders file (560 -> 500).
-   **6,268 rows flagged as returns**: 5,367 lines from 2,361 cancelled
    invoices and 901 lines with a negative quantity.
-   **1,692 zero-price rows** flagged and left out of sales totals.
-   **9,129 exchange-rate rows**: 3,043 calendar days x 3 currencies.
-   **All 7 quality checks passed.**

  Layer         Table                       Rows
  ------------- --------------------------- ---------
  RAW           `INDIA_ORDERS`              500
  RAW           `INDIA_ORDER_DETAILS`       1,500
  RAW           `USA_SALES_ORDER`           25,234
  RAW           `UK_SALES_ORDER`            296,013
  TRANSFORMED   `GLOBAL_SALES_ORDER`        320,420
  CURATED       `SALES_BY_COUNTRY`          39
  CURATED       `CATEGORY_PERFORMANCE`      7
  CURATED       `MONTHLY_SALES_TREND`       69
  CURATED       `INDIA_SALES_VS_TARGET`     36
  CURATED       `TOP_PRODUCTS_BY_REVENUE`   5,638

The return and zero-price counts are lower than in "Data Issues Found
and Fixed" because duplicates are removed first.
`snowflake/04_validation_queries.sql` reproduces these numbers.

## Limitations

-   **Regions cover different years:** UK Dec 2010 -- Aug 2011, USA
    2014 -- 2017, India Apr 2018 -- Mar 2019. Regions can be compared in
    one currency, but not for the same period.
-   **No UK profit:** the UK file has no profit column, so UK profit is
    empty and the profit margin covers India and the USA only.
-   **Missing USA profit values:** 1,762 USA rows have no profit. Profit
    margins use only rows that have a profit value.
-   **No India products:** the India file has categories but no
    products, so India is not in `TOP_PRODUCTS_BY_REVENUE`.
-   **USA outliers are kept as delivered:** 11 USA rows have unusually
    high sales for small quantities (for example 7 binders for
    $39,855), and 100 rows have a sales value of zero. They can affect
    the USA product ranking.
-   **Exchange rates:** daily European Central Bank reference rates.
    Weekends and holidays use the last published rate.
-   **Duplicates:** removing exact duplicates assumes they are errors.
    The UK file has no line number, so two identical genuine lines
    cannot be told apart.

## Final Deliverables

-   One-time Snowflake setup scripts and least-privilege AWS policies.
-   A Snowpark pipeline that loads three regions and two file formats
    into STAGING, RAW, TRANSFORMED, and CURATED layers.
-   A load audit table and 7 automated data quality checks.
-   Five curated business tables in USD for Power BI.
-   A Python runner that runs the whole pipeline with one command.
-   A Power BI report (`powerbi/`) with screenshots in
    `docs/screenshots/`.
-   Setup documentation and an operations runbook.

## Author

**Hariharan Nadanasabapathi**
