"""
Downloads daily USD exchange rates for INR and GBP and writes
data/reference/fx_rates_usd.csv. Run once, then upload the file to S3.

    python scripts/fetch_fx_rates.py

Source: the Frankfurter API (free, no key), which publishes the European
Central Bank reference rates. ECB rates exist only for working days, so
the script writes a row for EVERY calendar day and carries the last known
rate forward over weekends and holidays. That lets the pipeline convert
amounts with a plain join on (order date, currency).

Output columns:
    RATE_DATE           YYYY-MM-DD, one row per day per currency
    CURRENCY            USD, INR or GBP
    UNITS_PER_USD       units of CURRENCY that 1 US dollar buys
    IS_CARRIED_FORWARD  true when the day had no published rate

Conversion used by the pipeline: AMOUNT_USD = AMOUNT_LOCAL / UNITS_PER_USD
"""

import csv
from datetime import date, timedelta
from pathlib import Path

import requests

API_URL = "https://api.frankfurter.dev/v1/{start}..{end}"
START_DATE = date(2010, 12, 1)   # first UK order month
END_DATE = date(2019, 3, 31)     # last India order month
CURRENCIES = ["INR", "GBP"]
# Days fetched before START_DATE so that START_DATE always has a rate
# to carry forward, even if it was a weekend or holiday.
LOOKBACK_DAYS = 10

OUTPUT_FILE = Path(__file__).resolve().parent.parent / "data" / "reference" / "fx_rates_usd.csv"


def fetch_rates(start: date, end: date) -> dict:
    """Return {date: {currency: rate}} for the working days between start and end."""
    response = requests.get(
        API_URL.format(start=start.isoformat(), end=end.isoformat()),
        params={"base": "USD", "symbols": ",".join(CURRENCIES)},
        timeout=60,
    )
    response.raise_for_status()
    payload = response.json()
    if "rates" not in payload:
        raise SystemExit(f"Unexpected API response: {payload}")
    return {date.fromisoformat(day): rates for day, rates in payload["rates"].items()}


def main():
    # One request per calendar year keeps every response small and daily.
    published = {}
    chunk_start = START_DATE - timedelta(days=LOOKBACK_DAYS)
    while chunk_start <= END_DATE:
        chunk_end = min(date(chunk_start.year, 12, 31), END_DATE)
        print(f"Fetching {chunk_start} to {chunk_end} ...")
        published.update(fetch_rates(chunk_start, chunk_end))
        chunk_start = chunk_end + timedelta(days=1)

    # Seed the carried-forward rates with the last working day before START_DATE.
    last_rates = None
    for day in sorted(d for d in published if d < START_DATE):
        last_rates = published[day]
    if last_rates is None:
        raise SystemExit("No rate found before the start date. Increase LOOKBACK_DAYS.")

    rows = []
    carried_days = 0
    day = START_DATE
    while day <= END_DATE:
        is_carried = day not in published
        if is_carried:
            carried_days += 1
        else:
            last_rates = published[day]

        rows.append([day.isoformat(), "USD", "1", "false"])
        for currency in CURRENCIES:
            if currency not in last_rates:
                raise SystemExit(f"{currency} missing from the API response for {day}.")
            rows.append([day.isoformat(), currency, str(last_rates[currency]), str(is_carried).lower()])
        day += timedelta(days=1)

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_FILE.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["RATE_DATE", "CURRENCY", "UNITS_PER_USD", "IS_CARRIED_FORWARD"])
        writer.writerows(rows)

    total_days = (END_DATE - START_DATE).days + 1
    print(f"\nWrote {len(rows):,} rows to {OUTPUT_FILE}")
    print(f"  calendar days:        {total_days:,} ({START_DATE} to {END_DATE})")
    print(f"  days with ECB rates:  {total_days - carried_days:,}")
    print(f"  days carried forward: {carried_days:,} (weekends and holidays)")
    print(f"  currencies:           USD, {', '.join(CURRENCIES)}")


if __name__ == "__main__":
    main()
