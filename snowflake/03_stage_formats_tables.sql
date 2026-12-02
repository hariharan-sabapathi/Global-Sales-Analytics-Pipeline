-- =====================================================================
-- 03 - FILE FORMATS, EXTERNAL STAGES AND TABLES
-- Purpose: Prepare everything raw_load.py needs to load the files:
--          named file formats, two S3 stages, the STAGING landing
--          tables (all text) and the RAW.LOAD_AUDIT table
-- Database: GLOBAL_SALES_DB
-- Execution role: GLOBAL_SALES_ROLE
-- Run once, by hand, in a Snowsight worksheet (Run All).
-- Safe to re-run: STAGING tables are emptied on every pipeline run
-- anyway, and LOAD_AUDIT is only created if it does not exist.
--
-- Before running, replace:
--   <BUCKET_NAME>  your S3 bucket name (2 places, step 3)
-- =====================================================================

-- 1. Set execution context
USE ROLE GLOBAL_SALES_ROLE;
USE WAREHOUSE GLOBAL_SALES_WH;
USE DATABASE GLOBAL_SALES_DB;
USE SCHEMA STAGING;

-- =====================================================================
-- 2. NAMED FILE FORMATS
-- One definition per file type, reused by every COPY INTO.
-- =====================================================================

-- CSV files in UTF-8 (India sales files and the reference files)
CREATE OR REPLACE FILE FORMAT CSV_STANDARD
    TYPE = CSV
    SKIP_HEADER = 1
    FIELD_OPTIONALLY_ENCLOSED_BY = '"'
    EMPTY_FIELD_AS_NULL = TRUE
    ENCODING = 'UTF8';

-- The UK file is Latin-1 encoded: gift-voucher descriptions contain
-- the pound sign as a single byte (0xA3), which is not valid UTF-8.
CREATE OR REPLACE FILE FORMAT CSV_LATIN1
    TYPE = CSV
    SKIP_HEADER = 1
    FIELD_OPTIONALLY_ENCLOSED_BY = '"'
    EMPTY_FIELD_AS_NULL = TRUE
    ENCODING = 'ISO-8859-1';

-- Parquet files (USA sales file)
CREATE OR REPLACE FILE FORMAT PARQUET_STANDARD
    TYPE = PARQUET;

SHOW FILE FORMATS IN SCHEMA GLOBAL_SALES_DB.STAGING;

-- =====================================================================
-- 3. EXTERNAL STAGES
-- One bucket, two prefixes. Both use the storage integration from 02.
-- =====================================================================

CREATE OR REPLACE STAGE SALES_STAGE
    URL = 's3://hari-global-sales-pipeline/data/'
    STORAGE_INTEGRATION = GLOBAL_SALES_S3_INT;

CREATE OR REPLACE STAGE REFERENCE_STAGE
    URL = 's3://hari-global-sales-pipeline/reference/'
    STORAGE_INTEGRATION = GLOBAL_SALES_S3_INT;

-- =====================================================================
-- 4. STAGING (LANDING) TABLES
-- Every column is text. Typing and cleaning happen in raw_load.py.
-- =====================================================================

-- ---------- INDIA ----------
CREATE OR REPLACE TABLE INDIA_ORDERS (
    ORDER_ID        STRING,
    ORDER_DATE      STRING,
    CUSTOMER_NAME   STRING,
    STATE           STRING,
    CITY            STRING
);

CREATE OR REPLACE TABLE INDIA_ORDER_DETAILS (
    ORDER_ID        STRING,
    AMOUNT          STRING,
    PROFIT          STRING,
    QUANTITY        STRING,
    CATEGORY        STRING,
    SUB_CATEGORY    STRING
);

CREATE OR REPLACE TABLE INDIA_SALES_TARGETS (
    ORDER_MONTH     STRING,
    CATEGORY        STRING,
    TARGET          STRING
);

-- ---------- USA ----------
-- Column names match the Parquet file, so COPY INTO can use
-- MATCH_BY_COLUMN_NAME.
CREATE OR REPLACE TABLE USA_SALES_ORDER_CP (
    "Row ID"        STRING,
    "Order ID"      STRING,
    "Order Date"    STRING,
    "Ship Date"     STRING,
    "Ship Mode"     STRING,
    "Customer ID"   STRING,
    "Country"       STRING,
    "City"          STRING,
    "State"         STRING,
    "Postal Code"   STRING,
    "Region"        STRING,
    "Product ID"    STRING,
    "Category"      STRING,
    "Sub-Category"  STRING,
    "Product Name"  STRING,
    "Sales"         STRING,
    "Quantity"      STRING,
    "Discount"      STRING,
    "Profit"        STRING
);

-- ---------- UK ----------
CREATE OR REPLACE TABLE UK_SALES_ORDER_CP (
    INVOICE_NO      STRING,
    STOCK_CODE      STRING,
    DESCRIPTION     STRING,
    QUANTITY        STRING,
    INVOICE_DATE    STRING,
    UNIT_PRICE      STRING,
    CUSTOMER_ID     STRING,
    COUNTRY         STRING
);

-- ---------- REFERENCE ----------
CREATE OR REPLACE TABLE FX_RATES_USD (
    RATE_DATE           STRING,
    CURRENCY            STRING,
    UNITS_PER_USD       STRING,
    IS_CARRIED_FORWARD  STRING
);

CREATE OR REPLACE TABLE CATEGORY_MAP (
    SOURCE_REGION       STRING,
    RAW_CATEGORY        STRING,
    STANDARD_CATEGORY   STRING
);

SHOW TABLES IN SCHEMA GLOBAL_SALES_DB.STAGING;

-- =====================================================================
-- 5. LOAD AUDIT TABLE
-- raw_load.py writes one row per file after every COPY INTO.
-- Kept across runs, so it is a history of every load.
-- =====================================================================

CREATE TABLE IF NOT EXISTS GLOBAL_SALES_DB.RAW.LOAD_AUDIT (
    FILE_NAME       STRING,
    STATUS          STRING,
    ROWS_PARSED     NUMBER,
    ROWS_LOADED     NUMBER,
    ERRORS_SEEN     NUMBER,
    FIRST_ERROR     STRING,
    LOADED_AT       TIMESTAMP_LTZ
);

DESC TABLE GLOBAL_SALES_DB.RAW.LOAD_AUDIT;

-- =====================================================================
-- 6. VERIFY S3 ACCESS
-- SALES_STAGE should list 5 files (india/ x3, usa/ x1, uk/ x1).
-- REFERENCE_STAGE should list 2 files once you have uploaded them.
-- An "access denied" error means the AWS trust policy is wrong
-- (SETUP_GUIDE.md, step 3.4).
-- =====================================================================

LIST @SALES_STAGE;

LIST @REFERENCE_STAGE;

-- =====================================================================
-- END OF 03 - FILE FORMATS, EXTERNAL STAGES AND TABLES
-- =====================================================================
