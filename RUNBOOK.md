# RUNBOOK

How to detect and fix problems in the Global Sales Analytics Pipeline:
`S3 → COPY INTO STAGING → RAW (+ LOAD_AUDIT) → TRANSFORMED.GLOBAL_SALES_ORDER → 7 checks → CURATED → Power BI`.

Assumed setup:

- Database `GLOBAL_SALES_DB`, warehouse `GLOBAL_SALES_WH`, role `GLOBAL_SALES_ROLE`, service user `GLOBAL_SALES_SVC`.
- Stages `STAGING.SALES_STAGE` (`s3://<bucket>/data/`) and `STAGING.REFERENCE_STAGE` (`s3://<bucket>/reference/`).
- The runner `python run_pipeline.py` runs `raw_load → transformed_load → run_checks → curated_load`
  and stops at the first failure with exit code 1.
- Every step **overwrites** the tables it builds. Only `RAW.LOAD_AUDIT` keeps history.

Queries below assume this context in a Snowsight worksheet:

```sql
USE ROLE GLOBAL_SALES_ROLE; USE WAREHOUSE GLOBAL_SALES_WH; USE DATABASE GLOBAL_SALES_DB;
```

---

## 1. A quality check failed

### Detect

`run_checks.py` prints one line per check, for example:

```
  [FAIL] 3. Every row has a mapped CATEGORY            12 rows without a category e.g. USA/Techn
```

The runner then prints `Pipeline stopped before the curated step`. **The CURATED tables were not
touched**, so Power BI still shows the last good data. Fix the cause, then run the pipeline again.

### What each check means and how to investigate it

| # | Check | What a failure means | Investigate |
|---|---|---|---|
| 1 | No empty `ORDER_ID` | A source file has rows without an order number (new blank lines, or a shifted column) | `SELECT SOURCE_REGION, COUNT(*) FROM TRANSFORMED.GLOBAL_SALES_ORDER WHERE NULLIF(TRIM(ORDER_ID), '') IS NULL GROUP BY 1;` then look at that region's STAGING table |
| 2 | No duplicate rows left | Rows repeat in TRANSFORMED: usually a reference file has a repeated key (two map rows for the same category, or two rates for the same day), which multiplies rows in the join | Query 4b in `04_validation_queries.sql`; check `SELECT SOURCE_REGION, RAW_CATEGORY, COUNT(*) FROM RAW.CATEGORY_MAP GROUP BY ALL HAVING COUNT(*) > 1;` and the same for `RAW.FX_RATES_USD` on `RATE_DATE, CURRENCY` |
| 3 | Every row has a mapped `CATEGORY` | A category value is not in `category_map.csv` | Query 5c in `04_validation_queries.sql`, then section 2 below |
| 4 | Every row has `SALES_AMOUNT_USD` | No exchange rate for that order date and currency, or the amount itself is NULL (a value that didn't parse) | Query 6a in `04_validation_queries.sql`, then section 3 below |
| 5 | `SALES_AMOUNT_USD >= 0` unless `IS_RETURN` | A negative amount on a row that isn't a return: a negative price or a sign error in the source | `SELECT * FROM TRANSFORMED.GLOBAL_SALES_ORDER WHERE SALES_AMOUNT_USD < 0 AND NOT IS_RETURN LIMIT 20;` |
| 6 | India + USA + UK rows = total rows | A row has no `SOURCE_REGION` or an unexpected one, which only a code change can cause | `SELECT SOURCE_REGION, COUNT(*) FROM TRANSFORMED.GLOBAL_SALES_ORDER GROUP BY 1;` |
| 7 | Load errors per file under the limit | A file had more rejected rows than `MAX_LOAD_ERROR_RATE` (0.1%) in its latest load | Query 3 in `04_validation_queries.sql`; read `FIRST_ERROR`, then section 4 below |

### Test that a check really stops the run

1. In `data/reference/category_map.csv`, delete the line `USA,technologies,Technology`.
2. Upload the file to `s3://<bucket>/reference/` again (replace it).
3. `python run_pipeline.py` → check 3 fails with about 2,540 rows `USA/technologies`, and the
   curated step does not run.
4. Put the line back, upload again, run again → 7 of 7 pass.

---

## 2. A new category value appears

### Detect

Check 3 fails and names the region and raw value, for example `USA/Techn`.

### Fix

1. Confirm the real values in Snowflake first:

   ```sql
   SELECT CATEGORY, COUNT(*) FROM RAW.USA_SALES_ORDER GROUP BY 1 ORDER BY 1;
   ```

2. Add one line per new value to `data/reference/category_map.csv`:

   ```
   SOURCE_REGION,RAW_CATEGORY,STANDARD_CATEGORY
   USA,Techn,Technology
   ```

   The match is exact and case-sensitive, so copy the value exactly as Snowflake shows it.
   Keep one line per `(SOURCE_REGION, RAW_CATEGORY)`; a repeated key makes check 2 fail.

3. Upload the file to `s3://<bucket>/reference/category_map.csv` and run the pipeline again.
4. Commit the updated map so the repo matches S3.

---

## 3. A missing exchange rate

### Detect

Check 4 fails. Find the dates:

```sql
SELECT SOURCE_REGION, CURRENCY, ORDER_DATE, COUNT(*)
FROM TRANSFORMED.GLOBAL_SALES_ORDER
WHERE SALES_AMOUNT_USD IS NULL
GROUP BY ALL ORDER BY ORDER_DATE;
```

Then check rate coverage (query 6b in `04_validation_queries.sql`). `DAYS` must equal
`EXPECTED_DAYS` for every currency.

### Fix

- **Order dates outside the rate file** (new data from another period): change `START_DATE` /
  `END_DATE` at the top of `scripts/fetch_fx_rates.py`, run it, upload
  `data/reference/fx_rates_usd.csv` again, and run the pipeline.
- **A gap inside the range** (the file was edited or cut short): run `fetch_fx_rates.py` again.
  It always writes every calendar day.
- **A new currency**: add it to `CURRENCIES` in `fetch_fx_rates.py` (see section 6).
- **`SALES_AMOUNT_LOCAL` is NULL** while a rate exists: the amount didn't parse in `raw_load.py`
  (`TRY_TO_NUMBER` returns NULL for text that isn't a number). Look at the STAGING value:

  ```sql
  SELECT "Sales" FROM STAGING.USA_SALES_ORDER_CP WHERE TRY_TO_NUMBER(REPLACE("Sales", ',', ''), 18, 4) IS NULL;
  ```

---

## 4. Rejected rows during load

### Detect

Every `COPY INTO` uses `ON_ERROR = 'ABORT_STATEMENT'`, so a bad row makes `raw_load` fail at once.
The runner prints `raw_load FAILED:` with Snowflake's error, for example
`Numeric value 'abc' is not recognized` or `Invalid UTF8 detected`. Nothing after it runs.

`RAW.LOAD_AUDIT` holds one row per successfully loaded file:

```sql
SELECT FILE_NAME, STATUS, ROWS_PARSED, ROWS_LOADED, ERRORS_SEEN, FIRST_ERROR, LOADED_AT
FROM RAW.LOAD_AUDIT
ORDER BY LOADED_AT DESC
LIMIT 20;
```

To see every bad row in a file without loading it:

```sql
COPY INTO STAGING.UK_SALES_ORDER_CP
FROM @STAGING.SALES_STAGE/uk/uk_orders.csv
FILE_FORMAT = (FORMAT_NAME = 'STAGING.CSV_LATIN1')
VALIDATION_MODE = 'RETURN_ERRORS';
```

### Fix

| Error | Likely cause | Fix |
|---|---|---|
| `Invalid UTF8 detected` | The file isn't UTF-8 (the UK file is Latin-1) | Use the `CSV_LATIN1` format for that file in `raw_load.py` |
| `Number of columns in file does not match` | Extra or missing commas, a new column | Fix the file, or add the column to the STAGING table in `03_stage_formats_tables.sql` |
| `Can't parse ... as date` | A new date format | Only happens in RAW (STAGING is all text): change the format in the `TO_DATE` call in `raw_load.py` |
| `No rows loaded from @...` | File missing in S3 or wrong path | `LIST @STAGING.SALES_STAGE;` and compare with SETUP_GUIDE step 4.2 |

If a file must load even with a few bad rows, change that one `COPY INTO` to
`ON_ERROR = 'CONTINUE'`. The skipped rows are then recorded in `LOAD_AUDIT`, and check 7
stops the run if they exceed `MAX_LOAD_ERROR_RATE` (set at the top of `run_checks.py`).

---

## 5. Re-running one step vs the whole pipeline

Every step rebuilds its tables with overwrite (`save_as_table(mode="overwrite")`), and
`raw_load.py` empties the STAGING tables before `COPY INTO`. `TRUNCATE` also clears Snowflake's
load history for the table, so the same files load again. **Re-runs are always safe and give the
same result.** Only `RAW.LOAD_AUDIT` grows (one row per file per run).

| Situation | Run |
|---|---|
| Files in S3 changed (new data, updated map or rates) | `python run_pipeline.py` |
| Only `transformed_load.py` changed | `python snowpark/transformed_load.py`, then `python snowpark/run_checks.py`, then `python snowpark/curated_load.py` |
| Only `curated_load.py` changed | `python snowpark/run_checks.py` then `python snowpark/curated_load.py` |
| Just want to re-check the data | `python snowpark/run_checks.py` (exit code 0 = all passed) |

Always run `run_checks.py` before `curated_load.py` when running steps by hand. That is the
order the runner enforces.

---

## 6. Adding a new region

Example: a Germany file in EUR, `data/germany/de_orders.csv`.

1. **Profile the file** (column names, date format, decimal separator, encoding, category values,
   duplicates, blank rows).
2. **Upload** it to `s3://<bucket>/data/germany/de_orders.csv`.
3. **Snowflake** (`03_stage_formats_tables.sql`): add a STAGING table with every column as `STRING`,
   then run that statement.
4. **`raw_load.py`**: add the table to `STAGING_TABLES`, add a `copy_into(...)` call with the right
   file format, and add a typed RAW `SELECT` (dates with the file's format, numbers with
   `TO_NUMBER(..., 18, 2)`).
5. **`transformed_load.py`**: build `df_germany` with exactly the same columns as the other regions
   (`SOURCE_REGION = 'Germany'`, `CURRENCY = 'EUR'`, `IS_RETURN`, `IS_ZERO_PRICE`, ...), and add it
   to the `union_by_name` chain.
6. **Reference data**:
   - add `EUR` to `CURRENCIES` in `scripts/fetch_fx_rates.py`, widen the dates if needed, run it,
     and upload the rate file;
   - add the region's categories to `category_map.csv` and upload it.
7. **`run_checks.py`**: add `"Germany"` to `REGIONS` (check 6).
8. **`curated_load.py`**: if Germany has products, add it to the region list of
   `TOP_PRODUCTS_BY_REVENUE`.
9. Run `python run_pipeline.py`, then `04_validation_queries.sql`, and update the README numbers.
