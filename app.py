"""Retail Intelligence, a Streamlit dashboard backed by a local SQLite snapshot."""
import os
import sqlite3
from datetime import date
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

from src import database as sql
from src.charts import TEAL, bars, fmt, table, trend
from src.data import DATABASE, DIMENSIONS

LABELS = dict(zip(DIMENSIONS, ("Region", "Category", "Sub-category", "Segment")))
PAGES = ("Executive Overview", "Products & Profitability", "Customers & Regions", "Data Explorer")
NAV_LABELS = dict(zip(PAGES, ("Overview", "Products", "Customers & regions", "Data explorer")))
DB_PATH = Path(os.environ.get("RETAIL_DB_PATH", DATABASE))
ALL_VALUES = "\x00"
FILTER_KEYS = ("period", "reporting_year", *DIMENSIONS)


@st.cache_data(show_spinner=False, max_entries=4)
def load_snapshot(path, version):
    with sql.connect(path) as db:
        return (*sql.snapshot(db), sql.filter_options(db))


@st.cache_data(show_spinner=False, max_entries=64)
def load_view(path, version, scope, page, coverage, product_rank, top_n, search):
    with sql.connect(path) as db:
        totals = sql.kpis(db, scope)
        if not totals["Lines"]:
            return totals, {}
        if page == PAGES[0]:
            start, end, months = coverage
            prior = sql.previous_scope(scope, start, end, months)
            return totals, {
                "prior": prior, "baseline": sql.kpis(db, prior) if prior else {},
                "monthly": sql.monthly(db, scope, months),
                "category": sql.grouped(db, scope, "category"),
                "region": sql.grouped(db, scope, "region"),
                "losses": sql.products(db, scope, "Loss", 3),
            }
        if page == PAGES[1]:
            return totals, {
                "subcategories": sql.grouped(db, scope, "subcategory"),
                "ranking": sql.products(db, scope, product_rank, top_n),
                "products": sql.products(db, scope),
                "discounts": sql.discounts(db, scope),
            }
        if page == PAGES[2]:
            return totals, {
                "segments": sql.grouped(db, scope, "segment"),
                "regions": sql.grouped(db, scope, "region"),
                "states": sql.grouped(db, scope, "state"),
                "customers": sql.customers(db, scope),
                "contribution": sql.customer_contribution(db, scope),
                "shipping": sql.shipping(db, scope),
            }
        return totals, {
            "sample": sql.explore(db, scope, search),
            "category_csv": sql.grouped(db, scope, "category").rename(
                columns={"Grouping": "Category"}
            ).to_csv(index=False),
        }


def reset_filters():
    for key in FILTER_KEYS:
        st.session_state.pop(key, None)


def normalize_selection(field):
    values = st.session_state[field]
    if len(values) > 1 and ALL_VALUES in values:
        st.session_state[field] = [ALL_VALUES] if values[-1] == ALL_VALUES else [
            value for value in values if value != ALL_VALUES
        ]


def pick_scope(start, end, options, page):
    start_day, end_day = map(date.fromisoformat, (start, end))

    with st.container(key="report_scope", gap="xsmall"):
        details, controls = st.columns([5, 1], vertical_alignment="center", gap="small")
        with controls.popover("Filters", icon=":material/tune:", type="primary", width="content"):
            st.subheader("Report filters")
            year = st.selectbox(
                "Date selection", (None, *range(end_day.year, start_day.year - 1, -1)),
                format_func=lambda value: "Custom date range" if value is None else str(value),
                key="reporting_year",
            )
            if year is None:
                period = st.date_input(
                    "Order dates", (start_day, end_day), min_value=start_day, max_value=end_day,
                    format="YYYY-MM-DD", key="period",
                )
            else:
                period = (max(start_day, date(year, 1, 1)), min(end_day, date(year, 12, 31)))
                st.caption(f"Order dates · {period[0]:%d %b %Y} – {period[1]:%d %b %Y}")
            selected = []
            for field, label in LABELS.items():
                st.session_state.setdefault(field, [ALL_VALUES])
                values = st.multiselect(
                    label, (ALL_VALUES, *options[field]),
                    format_func=lambda value, label=label: f"All · {label}" if value == ALL_VALUES else value,
                    key=field, on_change=normalize_selection, args=(field,),
                    placeholder="Choose values", select_all=False,
                )
                selected.append((field, options[field] if ALL_VALUES in values else tuple(values)))
            st.caption("Changes apply immediately. An empty field matches no rows.")
            st.button("Reset filters", on_click=reset_filters, width="stretch")

        with details:
            dates = (
                f"{period[0]:%d %b %Y} – {period[1]:%d %b %Y}"
                if len(period) == 2 else "Choose both order dates"
            )
            st.html(f"""
                <section class="report-heading">
                    <h1>{escape(page)}</h1>
                    <p>{dates} <span aria-hidden="true">·</span> Amounts in source units</p>
                </section>
            """)
            if len(period) != 2:
                return None
            active = [(field, values) for field, values in selected if len(values) != len(options[field])]
            if active:
                with st.container(horizontal=True, gap="xsmall"):
                    for field, values in active:
                        label = ", ".join(values) if 0 < len(values) <= 2 else f"{len(values)} selected"
                        st.badge(f"{LABELS[field]} · {label}", color="primary" if values else "orange")
    return sql.Scope(*(day.isoformat() for day in period), filters=tuple(selected))


def kpi_row(totals, prior, specs, *, product_filtered=False, monthly=None):
    cards = st.columns(len(specs), gap="small")
    for column, (key, style) in zip(cards, specs):
        value, previous = totals[key], prior.get(key)
        delta = "N/A"
        if value is not None and previous is not None and pd.notna(value) and pd.notna(previous):
            if key == "Margin":
                delta = f"{value - previous:+.2f} pp"
            elif previous > 0:
                delta = f"{(value / previous - 1) * 100:+.1f}%"
        label = "Sales / order" if key == "AOV" and product_filtered else key
        display = fmt(value, style, compact=key not in ("Revenue", "Profit"))
        history = monthly[key] if monthly is not None else None
        sparkline = (
            history.tolist()
            if history is not None and len(history) > 1 and history.notna().all() else None
        )
        column.metric(label, display, delta=delta if delta != "N/A" else None,
                      chart_data=sparkline, border=monthly is not None,
                      delta_color="off" if delta == "N/A" or key in {"Orders", "Units", "Customers", "Revenue", "AOV"} else "normal",
                      help=(f"Exact value {fmt(value, style)}. " +
                                         ("Sales per matching order. Product filters may show partial baskets."
                                          if key == "AOV" else "Change relative to the preceding equal-length period.") +
                                         (" The sparkline shows monthly values." if sparkline else "")))


def overview(totals, payload, scope, options):
    prior = payload["prior"]
    baseline = payload["baseline"]
    with st.container(key="executive_kpis", gap="xsmall"):
        kpi_row(totals, baseline, (
            ("Revenue", "amount"), ("Profit", "amount"), ("Margin", "percent"), ("Orders", "count"),
        ), monthly=payload["monthly"])
        if prior:
            st.caption(f"Compared with {prior.start} to {prior.end} using the same filters.")

    category = payload["category"]
    leader = category.sort_values(["Revenue", "Grouping"], ascending=[False, True]).iloc[0]
    weakest = category.iloc[-1]
    with st.container(key="overview_signal", border=True):
        if len(category) > 1:
            st.markdown(
                f"**{leader['Grouping']}** leads sales at **{fmt(leader['Revenue'])}**. "
                f"**{weakest['Grouping']}** has the lowest category profit at **{fmt(weakest['Profit'])}**."
            )
        else:
            st.markdown(f"**{leader['Grouping']}** generated **{fmt(leader['Revenue'])}** in sales "
                        f"at a **{fmt(leader['Margin'], 'percent')}** profit margin.")

    left, right = st.columns([3, 2], gap="small")
    with left, st.container(key="trend_panel", border=True, gap="xsmall"):
        with st.container(key="monthly_chart_heading", horizontal=True, horizontal_alignment="distribute",
                          vertical_alignment="center", gap="xsmall"):
            st.html('<h2 class="chart-title">Monthly performance</h2>')
            metric = st.segmented_control(
                "Trend metric", ("Revenue", "Profit"), default="Revenue",
                label_visibility="collapsed",
            ) or "Revenue"
        trend(payload["monthly"], metric, height=226)
    with right, st.container(key="category_panel", border=True, gap="xsmall"):
        with st.container(key="category_chart_heading", horizontal=True, vertical_alignment="center"):
            st.html('<h2 class="chart-title">Profit by category</h2>')
        bars(category, "Grouping", "Profit", height=226, accent=TEAL)

    with st.expander("Monthly and category totals"):
        st.caption("Monthly growth compares complete months when prior revenue is positive. Gaps mark months absent from the source.")
        monthly = payload["monthly"]
        months = monthly["Month"]
        month_labels = months.where(monthly["Coverage"].eq("Observed month"), months + " · No coverage")
        table(monthly.assign(Month=month_labels).drop(columns="Coverage"),
              ["Month", "Revenue", "Profit", "Orders", "Revenue MoM %"])
        table(payload["category"].rename(columns={"Grouping": "Category"}), ["Category", "Revenue", "Profit", "Margin"])

    with st.expander("More metrics, regional performance and findings"):
        product_filtered = any(
            field in ("category", "subcategory") and len(values) < len(options[field])
            for field, values in scope.filters
        )
        with st.container(border=True, key="supporting_metrics"):
            kpi_row(totals, baseline, (("AOV", "amount"), ("Units", "count"), ("Customers", "count")),
                    product_filtered=product_filtered)

        left, right = st.columns(2, border=True)
        with left:
            st.subheader("Regional profitability")
            st.caption("Regional profit uses the current product and segment filters.")
            bars(payload["region"], "Grouping", "Profit", height=240)
            table(payload["region"].rename(columns={"Grouping": "Region"}), ["Region", "Revenue", "Profit", "Margin"])
        with right:
            st.subheader("Findings for this selection")
            category = payload["category"].sort_values(["Revenue", "Grouping"], ascending=[False, True]).iloc[0]
            region = payload["region"].iloc[-1]
            st.markdown(f"- **{category['Grouping']}** led category revenue at **{fmt(category['Revenue'])}**, with a **{fmt(category['Margin'], 'percent')}** margin.\n"
                        f"- **{region['Grouping']}** had the lowest regional profit at **{fmt(region['Profit'])}**, on **{fmt(region['Revenue'])}** in revenue.")
            if not payload["losses"].empty:
                worst = payload["losses"].iloc[0]
                st.write(f"The largest product loss was **{fmt(worst['Profit'])}** on **{fmt(worst['Revenue'])}** in sales. Review pricing and costs for the products below.")
                table(payload["losses"], ["Product", "Revenue", "Profit"])
            else:
                st.write("Every product group in this selection had zero or positive net profit.")
        st.caption(f"{totals['Lines']:,.0f} matching lines. See Data Explorer for source quality and metric definitions.")


def products(payload, rank):
    ranking = payload["ranking"]
    metric = "Profit" if rank == "Loss" else rank
    titles = {"Revenue": "Top products by revenue", "Profit": "Top products by profit", "Loss": "Largest product losses"}
    left, right = st.columns([3, 2], gap="small")

    with left, st.container(key="ranking_panel", border=True, gap="xsmall"):
        st.html(f'<h2 class="chart-title">{titles[rank]}</h2>')
        bars(ranking, "Product", metric, height=max(223, len(ranking) * 27 + 38))

    with right, st.container(key="discount_panel", border=True, gap="xsmall"):
        st.html('<h2 class="chart-title">Margin by discount band</h2>')
        st.caption("Profit as a percentage of sales within each band.")
        bars(payload["discounts"], "Band", "Margin", height=176, style="percent", accent=TEAL)
        if not ranking.empty:
            leader = ranking.iloc[0]
            st.markdown(f"**{escape(leader['Product'])}**")
            st.caption(f"{fmt(leader['Revenue'])} revenue · {fmt(leader['Profit'])} profit")

    with st.expander("Full product detail"):
        table(payload["products"], ["Product ID", "Product", "Category", "Sub-category",
                                    "Revenue", "Profit", "Margin", "Units", "Orders"], height=380)
    with st.expander("Sub-category and discount breakdown"):
        left, right = st.columns(2)
        with left:
            st.markdown("**Sub-category performance**")
            table(payload["subcategories"].rename(columns={"Grouping": "Sub-category"}),
                  ["Sub-category", "Revenue", "Profit", "Margin", "Units", "Orders"])
        with right:
            st.markdown("**Discount bands**")
            st.caption("Band comparisons are descriptive and reflect differences in product mix.")
            table(payload["discounts"], ["Band", "Lines", "Orders", "Revenue", "Profit", "Margin"])


def customers_regions(payload):
    repeat = payload["customers"]
    with st.container(key="customer_kpis", gap="xsmall"):
        for column, (label, value, style) in zip(st.columns(3), (
            ("Known customers", repeat["Customers"], "count"),
            ("Repeat customers", repeat["Repeat"], "count"),
            ("Repeat customer rate", repeat["Rate"], "percent"),
        )):
            column.metric(label, fmt(value, style), border=True, help=(
                "A repeat customer placed at least two distinct matching orders in the selected dates."
                if label != "Known customers" else "Distinct customers with a known identifier."
            ))

    left, right = st.columns(2, gap="small")
    with left, st.container(key="segment_panel", border=True, gap="xsmall"):
        st.html('<h2 class="chart-title">Revenue by customer segment</h2>')
        segments = payload["segments"]
        bars(segments.sort_values("Revenue", ascending=False), "Grouping", "Revenue", height=220)
    with right, st.container(key="region_panel", border=True, gap="xsmall"):
        st.html('<h2 class="chart-title">Profit by region</h2>')
        bars(payload["regions"], "Grouping", "Profit", height=220, accent=TEAL)

    with st.expander("Segment, region and customer breakdown"):
        left, right = st.columns(2)
        with left:
            table(segments.rename(columns={"Grouping": "Segment"}), ["Segment", "Revenue", "Profit", "Margin", "Orders"])
        with right:
            table(payload["regions"].rename(columns={"Grouping": "Region"}),
                  ["Region", "Revenue", "Revenue share", "Profit", "Margin", "Orders"])
        st.caption("Top ten customers by matching sales. Source identifiers are omitted.")
        table(payload["contribution"])

    with st.expander("State profitability and shipping"):
        left, right = st.columns(2)
        with left:
            st.markdown("**Highest- and lowest-profit states**")
            states = payload["states"]
            bars(pd.concat([states.head(5), states.tail(5)]).drop_duplicates("Grouping"), "Grouping", "Profit", height=340)
            table(states.rename(columns={"Grouping": "State"}),
                  ["State", "Revenue", "Revenue share", "Profit", "Margin", "Orders"])
        with right:
            st.markdown("**Order-to-ship time**")
            st.caption("Calendar days from order to shipment. Missing, negative or conflicting durations are excluded.")
            table(payload["shipping"])


def methodology(audit, coverage):
    with st.expander("Source quality and methodology"):
        st.caption(f"Full dataset coverage · {coverage[0]} to {coverage[1]}")
        st.write(f"Local sample extract: **{audit['source_file']}**. Original publisher, licence and currency are unverified. Amounts use source units. Historical snapshot built {audit['built_utc']}.")
        st.write(f"**{audit['retained_rows']:,} of {audit['raw_rows']:,}** source lines retained. "
                 f"**{audit['excluded_rows']:,}** lines excluded for missing or invalid order ID, order date, revenue or profit. "
                 f"**{audit['identical_lines']:,}** exact business-field duplicates flagged and kept.")
        st.write(f"Dates were read as day/month/year. {audit['missing_shipping_lines']:,} retained lines lack a valid date pair and "
                 f"{audit['negative_shipping_lines']:,} have negative shipping durations. "
                 f"{audit['products_with_name_variants']:,} product IDs have multiple names. The most frequent name wins, with alphabetical tie-breaking.")
        field_audit = pd.DataFrame([
            {"Field": name, "Issue": issue, "Rows": count}
            for issue, fields in (
                ("Missing in source", audit["missing_fields"]),
                ("Failed validation", audit["invalid_fields"]),
                ("Unusable required field", audit["missing_essential"]),
            )
            for name, count in fields.items()
        ])
        table(field_audit)
        st.markdown(
            "- **Revenue, profit and units** are sums of matching lines. Negative financial values are retained.\n"
            "- **Orders and customers** count distinct IDs. Orders spanning multiple categories can appear in each group.\n"
            "- **Margin** is total profit divided by total revenue. **AOV** is revenue divided by distinct matching orders. A zero denominator produces N/A.\n"
            "- **KPI changes** use the immediately preceding period of equal length and the same filters. Margin changes use percentage points. Other changes require a positive baseline.\n"
            "- **Coverage** is inferred from first/last source order dates and observed months. It does not establish that the extract contains every transaction."
        )


def explorer(payload, audit, coverage):
    if payload:
        sample = payload["sample"]
        with st.container(key="explorer_panel", border=True, gap="xsmall"):
            with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
                st.html('<h2 class="chart-title">Matching line items</h2>', width="content")
                st.download_button("Category summary CSV", payload["category_csv"],
                                   "category-summary.csv", "text/csv", icon=":material/download:",
                                   help="Uses global filters. Search limits the line-item preview.")
            if sample.empty:
                st.info("No matching products, states or sub-categories. Clear or change the search.")
            else:
                st.caption(f"{len(sample):,} shown · {sample['Matching lines'].iloc[0]:,} matches · Newest first")
                table(sample.drop(columns="Matching lines"), height=380)
    methodology(audit, coverage)


def main():
    st.set_page_config(page_title="Retail Intelligence", layout="wide")
    try:
        stat = DB_PATH.stat()
        version = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        start, end, months, audit, options = load_snapshot(DB_PATH, version)
    except (OSError, sqlite3.Error):
        st.title("Retail Intelligence")
        st.error("The reporting snapshot is missing or unreadable. Run `python analysis.py` from the project folder. If using RETAIL_DB_PATH, build that database with `--database`.")
        st.stop()
    st.html(Path(__file__).with_name("dashboard.css"))
    if st.session_state.get("snapshot_version") != version:
        reset_filters()
        st.session_state["snapshot_version"] = version
    with st.container(key="report_nav", horizontal=True, vertical_alignment="center", gap="medium"):
        st.html('<div class="retail-brand"><span aria-hidden="true">RI</span>Retail Intelligence</div>', width="content")
        page = st.pills(
            "Dashboard pages", PAGES, default=PAGES[0], key="report_page",
            format_func=NAV_LABELS.__getitem__, label_visibility="collapsed", required=True,
        )

    scope = pick_scope(start, end, options, page)
    if scope is None:
        st.stop()
    rank, top_n, search = "Revenue", 10, ""
    if page == PAGES[1]:
        with st.container(key="ranking_controls", horizontal=True, vertical_alignment="bottom"):
            rank = st.pills("Rank products by", ("Revenue", "Profit", "Loss"), default="Revenue", required=True)
            top_n = st.selectbox("Products to display", (5, 10, 15), index=1, width=140)
    if page == PAGES[3]:
        search = st.text_input("Search line items", placeholder="Search by product, state or sub-category", icon=":material/search:", width=460).strip()
    totals, payload = load_view(DB_PATH, version, scope, page, (start, end, months), rank, top_n, search)
    if not totals["Lines"]:
        st.warning("No line items match these filters. Adjust the selections or reset filters in the Filters panel.")
        if page == PAGES[3]:
            methodology(audit, (start, end))
    elif page == PAGES[0]:
        with st.container(key="compact_overview", gap="xsmall"):
            overview(totals, payload, scope, options)
    elif page == PAGES[1]:
        products(payload, rank)
    elif page == PAGES[2]:
        customers_regions(payload)
    else:
        explorer(payload, audit, (start, end))


if __name__ == "__main__":
    main()
