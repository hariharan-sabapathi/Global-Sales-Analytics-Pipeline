# Setup Guide (simple English)

This guide takes you from zero to a working pipeline:

```
data files → AWS S3 → Snowflake (COPY INTO) → Snowpark: STAGING → RAW → TRANSFORMED → checks → CURATED → Power BI
                          ↑ python run_pipeline.py runs this part, on demand
```

Do the steps **in order**. AWS and Snowflake need each other in step 3, so
you will go back and forth once. That is normal.

Placeholders you will replace (only in the Snowflake worksheet and the AWS
console, never in the files you commit):

| Placeholder | Example | Where you get it |
|---|---|---|
| `<BUCKET_NAME>` | `hari-global-sales-data` | You choose it in step 3.1 |
| `<AWS_ACCOUNT_ID>` | `123456789012` | AWS console, top-right menu |
| `<PUBLIC_KEY>` | `MIIBIjANBgkqh...` (one long line) | Step 2.2 |
| `<STORAGE_AWS_IAM_USER_ARN>` | `arn:aws:iam::999999999999:user/abc1-s-xyz` | Step 3.3 |
| `<EXTERNAL_ID>` | `AB12345_SFCRole=2_abcdef...=` | Step 3.3 |

---

## 0. What you need first

1. **Python 3.10, 3.11 or 3.12** on your computer. Check with `python --version`.
2. **VS Code** (or any editor with a terminal).
3. An **AWS account** (free tier is fine; this project costs cents).
4. A **Snowflake account**. A free trial works: https://signup.snowflake.com
   - When signing up choose **Enterprise** or **Standard**, cloud **AWS**, and a
     **region** (for example `US East (N. Virginia)` = `us-east-1`).
   - **Remember the region.** Your S3 bucket should be in the **same region**
     (faster, and no data transfer fees).
5. **Power BI Desktop** (Windows) for step 8.

Open the project folder in VS Code, then open a terminal (**Terminal → New Terminal**).

---

## 1. Install the Python packages

Create a virtual environment so the packages stay inside the project:

macOS / Linux:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Windows PowerShell:
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> If PowerShell says running scripts is disabled, run
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then activate again.
> In VS Code, also pick the interpreter: **Ctrl+Shift+P → Python: Select Interpreter → .venv**.

You know it worked when your terminal prompt starts with `(.venv)`.

Then copy the settings file:

```bash
cp .env.example .env
```

(Windows PowerShell: `copy .env.example .env`)

You will fill in `.env` in step 5. **Never commit `.env` or the `keys/` folder.** Both are in `.gitignore`.

---

## 2. Snowflake – part 1: warehouse, database, role, user

### 2.1 Find your account identifier

In Snowflake (Snowsight): click your name at the **bottom-left** → **Account** →
**View account details**. Copy **Account identifier**. It looks like
`ORGNAME-ACCOUNTNAME`. You will put it in `.env` in step 5 (lower case is fine; use a dash, not a dot).

### 2.2 Create a key pair for the service user

The pipeline logs in to Snowflake as a **service user** with a **key pair**
instead of a password. (Snowflake is phasing out password-only logins, and keys are safer anyway.)

```bash
python scripts/generate_snowflake_keypair.py
```

This creates `keys/rsa_key.p8` (private, stays on your computer) and prints a
long one-line **public key**. Copy that line.

### 2.3 Run the setup script

1. Snowsight → **Projects → Worksheets** → **+** → **SQL Worksheet**.
2. Open `snowflake/01_setup_account.sql` in VS Code and paste it into the worksheet.
3. In the worksheet, replace `<PUBLIC_KEY>` (2 places) with the public key from 2.2.
   Keep the single quotes around it.
4. Click the dropdown next to **Run** → **Run All**.

This creates:

| Object | Name | What for |
|---|---|---|
| Warehouse | `GLOBAL_SALES_WH` (X-Small, auto-suspends after 60 s) | The compute that runs queries |
| Resource monitor | `GLOBAL_SALES_MONITOR` (5 credits a month) | Suspends the warehouse if spending runs away |
| Database | `GLOBAL_SALES_DB` | Holds everything |
| Schemas | `STAGING`, `RAW`, `TRANSFORMED`, `CURATED` | The four layers |
| Role | `GLOBAL_SALES_ROLE` | The only permissions the pipeline has |
| User | `GLOBAL_SALES_SVC` (service user, key login) | The login the pipeline uses |

The script also grants `GLOBAL_SALES_ROLE` to **your own** login, so you can run
script 03, the validation queries and Power BI with it.

---

## 3. Connect Snowflake to S3 (AWS ↔ Snowflake handshake)

Snowflake reads your bucket by **assuming an IAM role** in your AWS account.
No AWS keys are stored anywhere.

### 3.1 AWS: create the S3 bucket

1. AWS console → search **S3** → **Create bucket**.
2. **Bucket name**: something unique, e.g. `hari-global-sales-data`. This is `<BUCKET_NAME>`.
3. **Region**: the same region as your Snowflake account.
4. Leave **Block all public access** turned **ON**.
5. Click **Create bucket**.

(If you already have a bucket from an earlier setup, you can reuse it.)

### 3.2 AWS: create the read policy

1. AWS console → **IAM** → **Policies** → **Create policy** → tab **JSON**.
2. Paste the content of `aws/snowflake-read-policy.json` and replace
   `<BUCKET_NAME>` (4 places) in the editor.
3. Next → name it **`snowflake-global-sales-read-policy`** → **Create policy**.

The policy lets Snowflake **read and list** only the `data/` and `reference/` prefixes. Nothing else.

### 3.3 AWS: create the role (with a temporary trust), then the Snowflake integration

**AWS part:**

1. IAM → **Roles** → **Create role**.
2. Trusted entity type: **AWS account** → **This account**.
3. Tick **Require external ID** and type `0000` (temporary, we replace it in 3.4).
4. Next → attach **`snowflake-global-sales-read-policy`** → Next.
5. Role name: **`snowflake-global-sales-s3-role`** (exactly this, script 02 uses it) → **Create role**.

**Snowflake part:**

1. Open `snowflake/02_storage_integration.sql` in a worksheet.
2. Replace `<AWS_ACCOUNT_ID>` (2 places) and `<BUCKET_NAME>` (2 places).
3. **Run All**.
4. In the result of `DESC INTEGRATION GLOBAL_SALES_S3_INT`, copy two values:
   - `STORAGE_AWS_IAM_USER_ARN` (looks like `arn:aws:iam::999999999999:user/abc1-s-xyz`)
   - `STORAGE_AWS_EXTERNAL_ID` (looks like `AB12345_SFCRole=2_abcdef...=`)

### 3.4 AWS: fix the role's trust policy

1. IAM → Roles → **`snowflake-global-sales-s3-role`** → tab **Trust relationships** → **Edit trust policy**.
2. Replace everything with the content of `aws/snowflake-trust-policy.json`, and
   fill in the two values from 3.3 (`<STORAGE_AWS_IAM_USER_ARN>` and `<EXTERNAL_ID>`).
3. **Update policy**.

Now Snowflake (and only your Snowflake account) can read `s3://<BUCKET_NAME>/data/` and `s3://<BUCKET_NAME>/reference/`.

### 3.5 Snowflake: file formats, stages and tables

1. Open `snowflake/03_stage_formats_tables.sql`, replace `<BUCKET_NAME>` (2 places), **Run All**.
2. It creates (all in `GLOBAL_SALES_DB`):
   - file formats `STAGING.CSV_STANDARD`, `STAGING.CSV_LATIN1`, `STAGING.PARQUET_STANDARD`
   - stages `STAGING.SALES_STAGE` (`data/`) and `STAGING.REFERENCE_STAGE` (`reference/`)
   - 7 landing tables in `STAGING` (every column is text)
   - the audit table `RAW.LOAD_AUDIT`
3. The last two lines, `LIST @SALES_STAGE;` and `LIST @REFERENCE_STAGE;`, return **no rows**
   for now (the bucket is empty) and **no error**. If you get an *access denied* error,
   re-check step 3.4. After step 4 they list your files.

---

## 4. Upload the data and reference files to S3

### 4.1 Download the exchange rates (once)

```bash
python scripts/fetch_fx_rates.py
```

It calls the free Frankfurter API (European Central Bank rates) and writes
`data/reference/fx_rates_usd.csv`. You should see:

```
Wrote 9,129 rows to .../data/reference/fx_rates_usd.csv
  calendar days:        3,043 (2010-12-01 to 2019-03-31)
```

Every calendar day is in the file; weekends and holidays carry the last rate forward.
The category map, `data/reference/category_map.csv`, is already in the project.

### 4.2 Upload the files

In the S3 console, open your bucket and upload so that it looks exactly like this:

```
s3://<BUCKET_NAME>/
├── data/
│   ├── india/orders.csv
│   ├── india/order_details.csv
│   ├── india/sales_targets.csv
│   ├── usa/usa_orders.parquet
│   └── uk/uk_orders.csv
└── reference/
    ├── fx_rates_usd.csv
    └── category_map.csv
```

Easiest way: **Create folder** `data`, open it, then drag the `india`, `usa` and `uk`
folders from the project's `data/` folder into the browser. Then create folder
`reference` at the top level and drag the two files from `data/reference/` into it.

> If you use the AWS CLI instead:
> `aws s3 cp data/india s3://<BUCKET_NAME>/data/india --recursive` (same for `usa`, `uk`),
> and `aws s3 cp data/reference s3://<BUCKET_NAME>/reference --recursive`.

### 4.3 Check Snowflake can see them

In a worksheet:

```sql
USE ROLE GLOBAL_SALES_ROLE;
LIST @GLOBAL_SALES_DB.STAGING.SALES_STAGE;      -- 5 files
LIST @GLOBAL_SALES_DB.STAGING.REFERENCE_STAGE;  -- 2 files
```

---

## 5. Fill in `.env`

Open `.env` in VS Code. Only the first line normally needs changing:

```
SNOWFLAKE_ACCOUNT=orgname-accountname     # from step 2.1
SNOWFLAKE_USER=GLOBAL_SALES_SVC
SNOWFLAKE_ROLE=GLOBAL_SALES_ROLE
SNOWFLAKE_WAREHOUSE=GLOBAL_SALES_WH
SNOWFLAKE_DATABASE=GLOBAL_SALES_DB
SNOWFLAKE_PRIVATE_KEY_PATH=./keys/rsa_key.p8
```

Test the login:

```bash
python utils/session.py
```

You should see `Connected to Snowflake with key-pair login`, followed by the user,
role, warehouse and database.

---

## 6. Run the pipeline

```bash
python run_pipeline.py
```

It runs four steps in order and prints each one:

| Step | What happens |
|---|---|
| `raw_load` | `COPY INTO` loads the 7 files into STAGING, writes `RAW.LOAD_AUDIT`, builds the typed RAW tables |
| `transformed_load` | Builds `TRANSFORMED.GLOBAL_SALES_ORDER`: regions, countries, categories, USD, duplicates, returns |
| `run_checks` | 7 data quality checks. Any `FAIL` stops the run here |
| `curated_load` | Builds the 5 `CURATED` tables for Power BI |

A full run takes a few minutes and ends with `Pipeline finished successfully`.
The exit code is `0` on success and `1` if any step failed.

You can also run one step at a time (each script runs on its own):

```bash
python snowpark/raw_load.py
python snowpark/transformed_load.py
python snowpark/run_checks.py
python snowpark/curated_load.py
```

---

## 7. See the results in Snowflake

Open `snowflake/04_validation_queries.sql` in a worksheet and run it. It only reads data.
It shows rows per layer and per region, the latest `LOAD_AUDIT` rows, duplicates,
unmapped categories, missing USD amounts, and a sample from each curated table.

Quick look:

```sql
USE ROLE GLOBAL_SALES_ROLE; USE WAREHOUSE GLOBAL_SALES_WH; USE DATABASE GLOBAL_SALES_DB;

SELECT * FROM CURATED.SALES_BY_COUNTRY ORDER BY TOTAL_SALES_USD DESC;
SELECT * FROM CURATED.CATEGORY_PERFORMANCE;
SELECT * FROM CURATED.MONTHLY_SALES_TREND ORDER BY SOURCE_REGION, YEAR, MONTH;
SELECT * FROM CURATED.INDIA_SALES_VS_TARGET ORDER BY YEAR, MONTH, CATEGORY;
SELECT * FROM CURATED.TOP_PRODUCTS_BY_REVENUE WHERE PRODUCT_RANK <= 10;
```

---

## 8. Power BI

1. Open `powerbi/Global Sales Analytics Model.pbix` in Power BI Desktop.
2. **Home → Transform data → Data source settings** → select the Snowflake source →
   **Change Source**:
   - **Server**: `<orgname-accountname>.snowflakecomputing.com`
   - **Warehouse**: `GLOBAL_SALES_WH`
   - **Advanced → Role name**: `GLOBAL_SALES_ROLE`
3. **Edit Permissions → Credentials → Edit** → sign in with **your own** Snowflake
   login (the service user has no password).
4. In **Transform data**, point each query at `GLOBAL_SALES_DB` → `CURATED` → the
   matching table, then **Close & Apply**.
   (For a fresh report: **Get data → Snowflake**, same server and warehouse,
   choose the 5 tables in `GLOBAL_SALES_DB.CURATED`, **Import**.)
5. Use the USD columns in the visuals:

| Page | Table | Main fields |
|---|---|---|
| Sales by country | `SALES_BY_COUNTRY` | `CUSTOMER_COUNTRY`, `TOTAL_SALES_USD`, `RETURNS_USD`, `NET_SALES_USD`, slicer on `SOURCE_REGION` |
| Category performance | `CATEGORY_PERFORMANCE` | `CATEGORY`, `TOTAL_SALES_USD`, `PROFIT_MARGIN` |
| Monthly trend | `MONTHLY_SALES_TREND` | `MONTH_START` (axis), `TOTAL_SALES_USD`, legend `SOURCE_REGION` |
| India vs target | `INDIA_SALES_VS_TARGET` | `MONTH_START`, `ACTUAL_SALES_INR`, `TARGET_INR`, `PCT_OF_TARGET` |
| Top products | `TOP_PRODUCTS_BY_REVENUE` | filter `PRODUCT_RANK <= 10`, `PRODUCT_NAME`, `TOTAL_SALES_USD`, slicer on `SOURCE_REGION` |

6. **Refresh**, save, then **File → Export → Export to PDF** over
   `powerbi/Global Sales Analytics Model.pdf`.
7. Take 2–3 screenshots of the report pages and save them in `docs/screenshots/`
   (for example `sales_by_country.png`, `monthly_trend.png`, `india_vs_target.png`).

> **If sign-in fails** (for example your login uses single sign-on or MFA that the
> connector can't handle): in Snowsight run `SELECT * FROM CURATED.<TABLE>;`, click
> **Download results → CSV** for each of the 5 tables, and in Power BI use
> **Get data → Text/CSV** instead.

---

## 9. Troubleshooting

| Problem | Likely cause | Fix |
|---|---|---|
| `Missing settings in .env` | `.env` missing or empty | Copy `.env.example` to `.env` in the project root and fill it in (step 5) |
| `Private key not found` | Key not generated, or wrong path | Run step 2.2; keep `SNOWFLAKE_PRIVATE_KEY_PATH=./keys/rsa_key.p8` |
| *JWT token is invalid* | Public key in Snowflake doesn't match `keys/rsa_key.p8` | Paste the key from `keys/rsa_key.pub` (without the BEGIN/END lines) into step 13 of `01_setup_account.sql` and run that statement again |
| *Account … not found* / can't connect | Wrong `SNOWFLAKE_ACCOUNT` format | Use `orgname-accountname` from step 2.1 (dash, no `.snowflakecomputing.com`) |
| `LIST @SALES_STAGE` → *Access Denied* / *not authorized to perform sts:AssumeRole* | Trust policy (3.4) wrong | Re-copy both values from `DESC INTEGRATION GLOBAL_SALES_S3_INT` exactly |
| *Insufficient privileges* / *object does not exist* | Script 03 not run, or run with another role | Run `03_stage_formats_tables.sql` again as written (it uses `GLOBAL_SALES_ROLE`) |
| `USE ROLE GLOBAL_SALES_ROLE` fails in a worksheet | Role not granted to your login | As ACCOUNTADMIN: `GRANT ROLE GLOBAL_SALES_ROLE TO USER <your_login>;` |
| `No rows loaded from @...` | File missing or in the wrong S3 folder | Compare the bucket with the tree in step 4.2; `LIST @SALES_STAGE;` |
| `fetch_fx_rates.py` fails with a connection or HTTP error | No internet, or the API address changed | Check https://frankfurter.dev for the current address and update `API_URL` at the top of the script |
| A quality check says `FAIL` | A data problem the pipeline caught | See `RUNBOOK.md`, section 1 |
| `ModuleNotFoundError: snowflake` | Virtual environment not active | Activate `.venv` (step 1) and select it as the VS Code interpreter |

---

## 10. Costs and cleanup

- **Snowflake**: the X-Small warehouse uses about 1 credit per hour **while running**.
  It auto-suspends after 60 seconds idle, and a full pipeline run keeps it awake for
  only a few minutes. The resource monitor suspends it at 5 credits a month.
  The pipeline only runs when you start it.
- **AWS**: storing about 30 MB in S3 costs fractions of a cent.

To delete everything: empty and delete the S3 bucket; delete the IAM role and the
policy; in Snowflake (as ACCOUNTADMIN) run:

```sql
DROP DATABASE GLOBAL_SALES_DB;
DROP WAREHOUSE GLOBAL_SALES_WH;
DROP RESOURCE MONITOR GLOBAL_SALES_MONITOR;
DROP USER GLOBAL_SALES_SVC;
DROP ROLE GLOBAL_SALES_ROLE;
DROP INTEGRATION GLOBAL_SALES_S3_INT;
```
