# Retail Intelligence

A historical BI dashboard for a category manager or regional lead who needs to see where sales turn into profit, which product groups warrant review, and how results change by reporting period, market and segment.

## Run locally

Tested with Python 3.12 and SQLite 3.45.3 on macOS. The dashboard needs an authorized local copy of the original day/month/year Superstore extract at `data/sampleSuperstore.csv`. The working copy already contains the extract. On a fresh clone, copy it from a location where you have permission to use it. The file is ignored by Git.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python analysis.py
python -m streamlit run app.py --server.address 127.0.0.1
```

Open [the local dashboard](http://localhost:8501). If the existing project virtual environment already has the pinned dependencies, use its Python in place of the new environment. Run the app from this project folder so Streamlit picks up the theme. Stop it with Control+C.

`python analysis.py --source /path/to/source.csv` builds the default snapshot using an alternate authorized input. When using `--database /path/to/snapshot.db`, set `RETAIL_DB_PATH` to that same file before starting Streamlit. The import expects the same schema and DD/MM/YYYY dates.

The original pipeline and dashboard remain in Git history. The checked-in CSV, database and PNG outputs are historical artifacts from the previous build. The live app uses `outputs/retail_analytics.db`. For refreshed offline summaries and charts, install `requirements-reports.txt` and run:

```bash
python analysis.py --report-dir outputs/current_reports
```

This writes five aggregate CSVs and three charts in a separate folder.

## How to use the dashboard

Choose **Light** or **Dark** in the top-right Streamlit menu under **Settings → Theme**.

| Page | Questions it answers |
| --- | --- |
| Executive Overview | How much did the business sell and earn? Where is profit concentrated? How does the current window compare with the preceding window? |
| Products & Profitability | Which products lead in revenue or profit? Which lose money? How does margin vary by discount band within the selected product mix? |
| Customers & Regions | How many customers returned within the selected period? Which states or segments performed best? What was the typical order-to-ship time? |
| Data Explorer | Which line items contributed to the results? What did the pipeline retain or exclude? Can I export the scoped category totals? |

Open Filters beside Reporting scope to choose dates and dimensions. The panel starts with the full source date range and all dimension values. Select a calendar year to use its covered dates, or choose Custom date range. Changes apply immediately and active selections appear beside the reporting dates. Dates are inclusive. Values within a field combine with OR, and fields combine with AND. Clearing any field yields no results. Use Category and Sub-category together to drill into product results. Reset restores the full-snapshot defaults. Explorer search limits the on-screen preview to at most 500 newest matching lines. The category CSV follows global filters, independently of that preview search.

## Source and cleaning

- **Source and provenance.** The input is the local `sampleSuperstore.csv` US sample extract. Original publisher, redistribution licence and currency are unverified. The app displays source units without a currency symbol. The data is historical and the build timestamp refers to the local import.
- **Grain and coverage.** One row represents an order line. The extract has **9,994 lines, 5,009 orders and 793 identified customers**, with order dates from **2014-01-03 through 2017-12-30**. The numeric source index is an export artifact. One pair matches on every business field. Both records are retained because the file has no verified business key for individual lines.
- **Date repair.** Values such as `16/6/2016` establish a day-first format. The old pipeline used automatic parsing, which left a 4,042-line snapshot and interpreted some accepted dates incorrectly. The new parser uses `%d/%m/%Y` explicitly. It yields zero unparsed order or ship dates and zero negative shipping durations on this extract.
- **Validation.** The pipeline audits blanks and failed numeric or date conversions. Rows require a usable order ID, order date, revenue and profit. Missing dimensions use Unknown. Invalid discounts leave the financial rows intact and appear in an Unknown band. Negative financial values are valid. All source lines were retained in this build.
- **Product names.** 32 product IDs appear with two names. The most frequent nonblank name wins across the snapshot, with an alphabetical tie-break. Product results group by stable ID and canonical name within their hierarchy.
- **Privacy.** The new database keeps order and customer IDs for distinct counts and omits customer names, city and postal codes. Explorer omits order and customer IDs. Export is limited to category aggregates. The old tracked CSV and database contain customer fields. Confirm rights and review existing Git history before any public distribution.

## Metric definitions

| Metric | Definition and interpretation |
| --- | --- |
| Revenue / profit / units | Sum of the corresponding source field on matching order lines. |
| Orders / customers | Count distinct order IDs or known customer IDs in scope. Group-level counts can overlap, so do not add them to derive a total. |
| Profit margin | Total profit divided by total revenue. Returns N/A at zero revenue. |
| AOV / sales per matching order | Revenue divided by distinct matching orders. Product filters can leave partial baskets, so the result is sales per matching order. Returns N/A at zero orders. |
| KPI period change | Immediately preceding inclusive window with the same number of days and the same dimension filters. Both windows must fall within the observed date bounds and all intersecting months must be present in the source. Margin uses percentage points. Relative changes require a positive baseline. |
| Monthly growth | Compares consecutive full calendar months in the selected window when the prior month has positive revenue. A source-observed month with zero matching lines shows zero. A month absent from the full extract is a gap. |
| Repeat customer rate | Known customers with at least two distinct matching orders divided by known customers in scope. It depends on date and product filters and is descriptive. |
| Discount band | Source fractions split into 0%, >0–20%, >20–40% and >40%, with invalid or missing discounts classed as Unknown. Orders can occur in multiple bands. |
| Order-to-ship time | Calendar days between order and ship date, counted once per matching order. Missing, negative or conflicting durations are excluded. Valid order counts accompany the mean and median. Delivery dates are unavailable. |

## Architecture

```mermaid
flowchart LR
    A["Local CSV"] --> B["pandas validation and cleaning"]
    B --> C["SQLite snapshot and audit metadata"]
    C --> D["Parameterized SQL metrics"]
    D --> E["Streamlit and Plotly"]
    D --> F["Optional CSV and PNG reports"]
```

`analysis.py` is the local build entry point. `src/data.py` validates and cleans with pandas. `src/database.py` writes a complete replacement snapshot, then serves read-only SQL queries for metrics, groupings, repeat customers, shipping and ranking. The date index is used by SQLite for a selective date range, as verified with `EXPLAIN QUERY PLAN`. `src/charts.py` owns display formatting and Plotly styling. Pandas fills the month calendar before plotting. `app.py` manages filters, pages and capped Streamlit caches keyed by snapshot file identity and query inputs. Rebuilding replaces the snapshot atomically and resets date and dimension selections on the next app interaction.

The core query pattern keeps aggregation at the correct grain and uses bound inputs:

```sql
WITH scoped AS (
    SELECT * FROM order_lines
    WHERE order_date BETWEEN ? AND ? AND region IN (?, ?)
)
SELECT SUM(revenue) AS revenue,
       SUM(profit) AS profit,
       COUNT(DISTINCT order_id) AS orders,
       100.0 * SUM(profit) / NULLIF(SUM(revenue), 0) AS margin_pct
FROM scoped;
```

The shipping query groups matching lines by order first. It then uses `ROW_NUMBER()` and `COUNT() OVER (PARTITION BY Mode)` to locate each ship mode's middle order durations and calculate the median. This prevents large baskets from receiving extra weight.

## Findings from the full extract

All figures below cover **2014-01-03 through 2017-12-30**, with all filters included. Totals are **2,297,200.86 revenue**, **286,397.02 profit** and **12.47% margin**.

| Observation | Business follow-up |
| --- | --- |
| Furniture contributed **741,999.80 of 2,297,200.86** in revenue (32.30%), at a **2.49% margin** compared with **17.40%** for Technology. | Review Furniture pricing and category-level costs to understand which products suppress margin. |
| Furniture Tables lost **17,725.48** on **206,965.53** in revenue across **319 lines**, a **−8.56% margin**. | Start the Furniture drill-down with Tables and review price, discounts and cost data at SKU level. |
| Lines discounted above 40% lost **99,558.59** on **128,632.25** revenue across **933 lines** (−77.40%). Undiscounted lines returned **29.51% margin** on **4,798 lines**. | Compare like-for-like SKUs and regions before changing promotions. Product mix, timing and campaign objectives may explain part of the difference. |
| Central had **501,239.89** revenue and **39,706.36** profit (**7.92% margin**). West had **725,457.82** revenue and **108,418.45** profit (**14.94% margin**). | Break Central down by state, product and discount band to test whether mix or pricing explains the gap. |
| Standard Class had a median **5 days** to ship across **2,994 valid orders**. Same Day had a median **0 days** across **264 valid orders**. | Use these distributions as handling-time baselines. Obtain promised and actual delivery timestamps before evaluating service compliance. |

## Validation and limitations

```bash
python -m unittest discover -s tests -v
```

Tests cover the synthetic edge cases and reconcile SQLite totals against independent raw-file pandas sums and distinct counts. Streamlit AppTest exercises all four pages, the filter interactions, empty results and the export entry point. The optional report pipeline was run on the full extract. Live browser rendering, narrow-width layout and screenshots require an environment that permits local socket binding. This workspace returned a permission error on the local Streamlit port.

The extract has no independently verified transaction completeness, cost breakdown, promised delivery dates or causal treatment flags. The dashboard describes the extract and identifies questions for investigation. Potential extensions include validating the source provenance, adding cost and delivery fields and reconciling new extracts to documented control totals.

For a walkthrough, resume bullets and technical interview answers, see [INTERVIEW.md](INTERVIEW.md).
