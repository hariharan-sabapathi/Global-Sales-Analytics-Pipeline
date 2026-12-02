-- ============================================================
-- 01 - SNOWFLAKE ACCOUNT SETUP
-- Purpose: Create the warehouse, database, schemas, pipeline role,
--          service user and a resource monitor for the
--          Global Sales Analytics Pipeline
-- Execution role: ACCOUNTADMIN
-- Run once, by hand, in a Snowsight worksheet (Run All).
-- Safe to re-run: every statement uses IF NOT EXISTS or only
-- re-applies the same settings.
--
-- Before running, replace:
--   <PUBLIC_KEY>  the one-line public key printed by
--                 python scripts/generate_snowflake_keypair.py
--                 (2 places: steps 11 and 13)
-- ============================================================

USE ROLE ACCOUNTADMIN;

-- 1. Create warehouse (X-Small, suspends after 60 seconds idle)
CREATE WAREHOUSE IF NOT EXISTS GLOBAL_SALES_WH
    WAREHOUSE_SIZE = 'XSMALL'
    AUTO_SUSPEND = 60
    AUTO_RESUME = TRUE
    INITIALLY_SUSPENDED = TRUE;

-- 2. Create a resource monitor so the warehouse cannot overspend
--    (5 credits per month: notify at 80%, suspend at 100%)
CREATE RESOURCE MONITOR IF NOT EXISTS GLOBAL_SALES_MONITOR
    WITH CREDIT_QUOTA = 5
    FREQUENCY = MONTHLY
    START_TIMESTAMP = IMMEDIATELY
    TRIGGERS
        ON 80 PERCENT DO NOTIFY
        ON 100 PERCENT DO SUSPEND;

ALTER WAREHOUSE GLOBAL_SALES_WH
    SET RESOURCE_MONITOR = GLOBAL_SALES_MONITOR;

-- 3. Create database
CREATE DATABASE IF NOT EXISTS GLOBAL_SALES_DB;

-- 4. Create the four layer schemas
CREATE SCHEMA IF NOT EXISTS GLOBAL_SALES_DB.STAGING;
CREATE SCHEMA IF NOT EXISTS GLOBAL_SALES_DB.RAW;
CREATE SCHEMA IF NOT EXISTS GLOBAL_SALES_DB.TRANSFORMED;
CREATE SCHEMA IF NOT EXISTS GLOBAL_SALES_DB.CURATED;

-- 5. Create pipeline role
CREATE ROLE IF NOT EXISTS GLOBAL_SALES_ROLE;

-- 6. Grant pipeline role to SYSADMIN (keeps the role hierarchy tidy)
GRANT ROLE GLOBAL_SALES_ROLE TO ROLE SYSADMIN;

-- 7. Warehouse permissions
GRANT USAGE, OPERATE
    ON WAREHOUSE GLOBAL_SALES_WH
    TO ROLE GLOBAL_SALES_ROLE;

-- 8. Database permissions
GRANT USAGE
    ON DATABASE GLOBAL_SALES_DB
    TO ROLE GLOBAL_SALES_ROLE;

-- 9. Schema permissions
--    The role creates (and so owns) every table it writes.
--    STAGING also holds the file formats and the external stages.
GRANT USAGE, CREATE TABLE, CREATE FILE FORMAT, CREATE STAGE
    ON SCHEMA GLOBAL_SALES_DB.STAGING
    TO ROLE GLOBAL_SALES_ROLE;

GRANT USAGE, CREATE TABLE
    ON SCHEMA GLOBAL_SALES_DB.RAW
    TO ROLE GLOBAL_SALES_ROLE;

GRANT USAGE, CREATE TABLE
    ON SCHEMA GLOBAL_SALES_DB.TRANSFORMED
    TO ROLE GLOBAL_SALES_ROLE;

GRANT USAGE, CREATE TABLE
    ON SCHEMA GLOBAL_SALES_DB.CURATED
    TO ROLE GLOBAL_SALES_ROLE;

-- 10. Let the person running this script use the pipeline role
--     (needed for script 03, the validation queries and Power BI)
SET MY_LOGIN = CURRENT_USER();
GRANT ROLE GLOBAL_SALES_ROLE TO USER "hari.sabgee";

-- 11. Create service user (key-pair login only, no password)
CREATE USER IF NOT EXISTS GLOBAL_SALES_SVC
    TYPE = SERVICE,
    DEFAULT_ROLE = GLOBAL_SALES_ROLE,
    DEFAULT_WAREHOUSE = GLOBAL_SALES_WH,
    DEFAULT_NAMESPACE = GLOBAL_SALES_DB.RAW,
    RSA_PUBLIC_KEY = 'MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAnX/rpeThqVTYQWKs5BAbRNMZPopCRoyLdsPejYRSu9CUwFGL8h2IC+DrVz22IJ8yZvIwJCd7lB9x/6AqYesyKbWBPwUyfFaMPkRk1u/SHp952xjfh09/LqOhAgiHWutD0xODgRk1TCDoRnzRguHrboxGGRoPZw/hckccZgq9RVEOU7+cHtJo4WvtKB+0KZb/9HJa4kFlYYCCLTe3KZ/Q0QN+bzutQjl80cj1X1hUK/QVuyxYKsKdCTdterzp75t4Pxk9nM5o7GCuWxRWEA6rjdE6ohD+2GED9KLUtSRrSgF7I7PIaECMdL8zhLglB57vY9A+32LsKnGE73dCAjpu/QIDAQAB';

-- 12. Assign pipeline role to service user
GRANT ROLE GLOBAL_SALES_ROLE TO USER GLOBAL_SALES_SVC;

-- 13. Re-apply service user settings
--     (also used to rotate the key: paste the new public key and re-run)
ALTER USER GLOBAL_SALES_SVC SET
    DEFAULT_ROLE = GLOBAL_SALES_ROLE,
    DEFAULT_WAREHOUSE = GLOBAL_SALES_WH,
    DEFAULT_NAMESPACE = GLOBAL_SALES_DB.RAW,
    RSA_PUBLIC_KEY = 'MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAnX/rpeThqVTYQWKs5BAbRNMZPopCRoyLdsPejYRSu9CUwFGL8h2IC+DrVz22IJ8yZvIwJCd7lB9x/6AqYesyKbWBPwUyfFaMPkRk1u/SHp952xjfh09/LqOhAgiHWutD0xODgRk1TCDoRnzRguHrboxGGRoPZw/hckccZgq9RVEOU7+cHtJo4WvtKB+0KZb/9HJa4kFlYYCCLTe3KZ/Q0QN+bzutQjl80cj1X1hUK/QVuyxYKsKdCTdterzp75t4Pxk9nM5o7GCuWxRWEA6rjdE6ohD+2GED9KLUtSRrSgF7I7PIaECMdL8zhLglB57vY9A+32LsKnGE73dCAjpu/QIDAQAB';

-- ============================================================
-- VERIFICATION
-- Run these statements to verify the created resources.
-- ============================================================

SHOW WAREHOUSES LIKE 'GLOBAL_SALES_WH';

SHOW RESOURCE MONITORS LIKE 'GLOBAL_SALES_MONITOR';

SHOW DATABASES LIKE 'GLOBAL_SALES_DB';

SHOW SCHEMAS IN DATABASE GLOBAL_SALES_DB;

SHOW ROLES LIKE 'GLOBAL_SALES_ROLE';

SHOW USERS LIKE 'GLOBAL_SALES_SVC';

SHOW GRANTS TO ROLE GLOBAL_SALES_ROLE;

SHOW GRANTS TO USER GLOBAL_SALES_SVC;

-- ============================================================
-- END OF 01 - SNOWFLAKE ACCOUNT SETUP
-- ============================================================