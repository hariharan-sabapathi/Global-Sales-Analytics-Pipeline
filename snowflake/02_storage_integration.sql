-- ============================================================
-- 02 - SNOWFLAKE S3 STORAGE INTEGRATION
-- Purpose: Allow Snowflake to read the sales files and reference
--          files from AWS S3 without storing AWS keys in Snowflake
-- Execution role: ACCOUNTADMIN
-- Run once, by hand, in a Snowsight worksheet (Run All).
--
-- Before running, replace:
--   <AWS_ACCOUNT_ID>  your 12-digit AWS account ID (2 places)
--   <BUCKET_NAME>     your S3 bucket name (2 places)
--
-- After running, copy STORAGE_AWS_IAM_USER_ARN and
-- STORAGE_AWS_EXTERNAL_ID from the DESC INTEGRATION result into
-- aws/snowflake-trust-policy.json (SETUP_GUIDE.md, step 3.4).
-- ============================================================

USE ROLE ACCOUNTADMIN;

-- 1. Create S3 storage integration (if it does not exist)
--    Snowflake may read only these two prefixes of the bucket.
CREATE STORAGE INTEGRATION IF NOT EXISTS GLOBAL_SALES_S3_INT
    TYPE = EXTERNAL_STAGE
    STORAGE_PROVIDER = 'S3'
    ENABLED = TRUE
    STORAGE_AWS_ROLE_ARN =
        'arn:aws:iam::<AWS_ACCOUNT_ID>:role/snowflake-global-sales-s3-role'
    STORAGE_ALLOWED_LOCATIONS = (
        's3://<BUCKET_NAME>/data/',
        's3://<BUCKET_NAME>/reference/'
    );

-- 2. Re-apply the role ARN
--    Useful if the integration already exists. ALTER keeps the
--    external ID, so the AWS trust policy stays valid.
ALTER STORAGE INTEGRATION GLOBAL_SALES_S3_INT
SET STORAGE_AWS_ROLE_ARN =
    'arn:aws:iam::<AWS_ACCOUNT_ID>:role/snowflake-global-sales-s3-role';

-- 3. Let the pipeline role create stages that use the integration
GRANT USAGE
    ON INTEGRATION GLOBAL_SALES_S3_INT
    TO ROLE GLOBAL_SALES_ROLE;

-- 4. Display the values AWS needs for the role's trust policy
--    Copy: STORAGE_AWS_IAM_USER_ARN and STORAGE_AWS_EXTERNAL_ID
DESC INTEGRATION GLOBAL_SALES_S3_INT;

-- ============================================================
-- END OF 02 - SNOWFLAKE S3 STORAGE INTEGRATION
-- ============================================================
