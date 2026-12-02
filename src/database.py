"""SQLite snapshot and reusable queries over an inclusive, parameterized reporting scope."""
import json
import os
import sqlite3
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from src.data import DIMENSIONS

MEASURES = """
    COUNT(*) AS Lines, SUM(revenue) AS Revenue, SUM(profit) AS Profit,
    SUM(units) AS Units, COUNT(DISTINCT order_id) AS Orders,
    100.0 * SUM(profit) / NULLIF(SUM(revenue), 0) AS Margin
"""
GROUPS = {"category", "subcategory", "region", "state", "segment"}
BANDS = ((0, "0%"), (0.2, ">0–20%"), (0.4, ">20–40%"), (1, ">40%"))


@dataclass(frozen=True)
class Scope:
    start: str
    end: str
    # Omitted dimensions are unrestricted. A supplied empty tuple matches no rows.
    filters: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def where(self):
        conditions = ["order_date BETWEEN ? AND ?"]
        params = [self.start, self.end]
        for field, values in self.filters:
            if field not in DIMENSIONS:
                raise ValueError(f"Unsupported filter: {field}")
            if values:
                conditions.append(f"{field} IN ({','.join('?' for _ in values)})")
                params.extend(values)
            else:
                conditions.append("0")
        return " AND ".join(conditions), params


@contextmanager
def connect(path: Path):
    """Use a context that really closes the SQLite handle."""
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        yield db
    finally:
        db.close()


def build_database(path: Path, lines: pd.DataFrame, audit: dict):
    """Publish a complete snapshot atomically so a failed rebuild leaves the previous one intact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    os.close(fd)
    try:
        db = sqlite3.connect(temporary)
        try:
            lines.to_sql("order_lines", db, index=False)
            db.execute("CREATE INDEX order_lines_order_date ON order_lines(order_date)")
            db.execute("CREATE TABLE metadata (audit TEXT NOT NULL)")
            db.execute("INSERT INTO metadata VALUES (?)", (json.dumps(audit),))
            db.commit()
        finally:
            db.close()
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def snapshot(db):
    start, end = db.execute("SELECT MIN(order_date), MAX(order_date) FROM order_lines").fetchone()
    months = tuple(row[0] for row in db.execute(
        "SELECT DISTINCT SUBSTR(order_date, 1, 7) FROM order_lines ORDER BY 1"
    ))
    audit = json.loads(db.execute("SELECT audit FROM metadata").fetchone()[0])
    return start, end, months, audit


def filter_options(db):
    return {
        field: tuple(row[0] for row in db.execute(f"SELECT DISTINCT {field} FROM order_lines ORDER BY 1"))
        for field in DIMENSIONS
    }


def query(db, scope: Scope, sql: str, params=()):
    where, bindings = scope.where()
    return pd.read_sql_query(
        f"WITH scoped AS (SELECT * FROM order_lines WHERE {where}) {sql}",
        db, params=[*bindings, *params],
    )


def kpis(db, scope: Scope):
    return query(db, scope, f"""
        SELECT {MEASURES}, COUNT(DISTINCT customer_id) AS Customers,
               SUM(revenue) / NULLIF(COUNT(DISTINCT order_id), 0) AS AOV
        FROM scoped
    """).iloc[0].to_dict()


def grouped(db, scope: Scope, field: str):
    if field not in GROUPS:
        raise ValueError(f"Unsupported grouping: {field}")
    return query(db, scope, f"""
        SELECT {field} AS Grouping, {MEASURES},
               100.0 * SUM(revenue) / NULLIF(SUM(SUM(revenue)) OVER (), 0) AS "Revenue share"
        FROM scoped GROUP BY {field} ORDER BY Profit DESC, Grouping
    """)


def monthly(db, scope: Scope, covered_months):
    """Zero means no matching lines in an observed month. A gap means no source coverage."""
    result = query(db, scope, f"""
        SELECT SUBSTR(order_date, 1, 7) AS Month, {MEASURES}
        FROM scoped GROUP BY Month ORDER BY Month
    """).set_index("Month")
    months = pd.period_range(scope.start, scope.end, freq="M")
    result = result.reindex(months.astype(str))
    result["Revenue"] = pd.to_numeric(result["Revenue"])
    result["Profit"] = pd.to_numeric(result["Profit"])
    observed = result.index.isin(covered_months)
    result.loc[observed, ["Revenue", "Profit", "Orders", "Lines"]] = (
        result.loc[observed, ["Revenue", "Profit", "Orders", "Lines"]].fillna(0)
    )
    result["Coverage"] = "Observed month"
    result.loc[~observed, "Coverage"] = "No source coverage"
    complete = (months.start_time.date >= date.fromisoformat(scope.start)) & (
        months.end_time.date <= date.fromisoformat(scope.end)
    ) & observed
    previous = result["Revenue"].shift()
    comparable = complete & pd.Series(complete, index=result.index).shift(fill_value=False) & previous.gt(0)
    result["Revenue MoM %"] = ((result["Revenue"] / previous.where(previous.gt(0)) - 1) * 100).where(comparable)
    return result.reset_index(names="Month")


def previous_scope(scope: Scope, start: str, end: str, covered_months) -> Scope | None:
    current_start, current_end = map(date.fromisoformat, (scope.start, scope.end))
    last = current_start - timedelta(days=1)
    first = last - (current_end - current_start)
    if first.isoformat() < start or scope.end > end:
        return None
    months = pd.period_range(first, current_end, freq="M").astype(str)
    if not set(months).issubset(covered_months):
        return None
    return replace(scope, start=first.isoformat(), end=last.isoformat())


def products(db, scope: Scope, sort_by="Revenue", limit=None):
    ordering = {"Revenue": "Revenue DESC", "Profit": "Profit DESC", "Loss": "Profit ASC"}
    order_by = ordering[sort_by]
    predicate = "WHERE Profit < 0" if sort_by == "Loss" else ""
    row_limit = "LIMIT ?" if limit is not None else ""
    return query(db, scope, f"""
        , totals AS (
            SELECT product_id AS "Product ID", product AS Product, category AS Category,
                   subcategory AS "Sub-category", {MEASURES}
            FROM scoped GROUP BY product_id, product, category, subcategory
        )
        SELECT * FROM totals {predicate}
        ORDER BY {order_by}, "Product ID", Category, "Sub-category", Product {row_limit}
    """, (limit,) if limit is not None else ())


def discounts(db, scope: Scope):
    cases = " ".join(f"WHEN discount <= ? THEN {i}" for i, _ in enumerate(BANDS))
    result = query(db, scope, f"""
        SELECT CASE {cases} ELSE {len(BANDS)} END AS Band, {MEASURES}
        FROM scoped GROUP BY Band ORDER BY Band
    """, tuple(maximum for maximum, _ in BANDS))
    result["Band"] = result["Band"].map(dict(enumerate([label for _, label in BANDS] + ["Unknown"])))
    return result


def customers(db, scope: Scope):
    return query(db, scope, """
        , customer_orders AS (
            SELECT customer_id, COUNT(DISTINCT order_id) AS orders
            FROM scoped WHERE customer_id IS NOT NULL GROUP BY customer_id
        )
        SELECT COUNT(*) AS Customers,
               COUNT(CASE WHEN orders >= 2 THEN 1 END) AS Repeat,
               100.0 * COUNT(CASE WHEN orders >= 2 THEN 1 END) / NULLIF(COUNT(*), 0) AS Rate
        FROM customer_orders
    """).iloc[0].to_dict()


def customer_contribution(db, scope: Scope, limit=10):
    """Report ranked individual contributions without returning the source identifier."""
    return query(db, scope, """
        , totals AS (
            SELECT customer_id, SUM(revenue) AS Revenue, SUM(profit) AS Profit,
                   COUNT(DISTINCT order_id) AS Orders
            FROM scoped WHERE customer_id IS NOT NULL GROUP BY customer_id
        )
        SELECT ROW_NUMBER() OVER (ORDER BY Revenue DESC, customer_id) AS Rank,
               Revenue, Profit, Orders,
               100.0 * Revenue / NULLIF((SELECT SUM(revenue) FROM scoped), 0) AS "Revenue share"
        FROM totals ORDER BY Rank LIMIT ?
    """, (limit,))


def shipping(db, scope: Scope):
    return query(db, scope, """
        , orders AS (
            SELECT order_id, MIN(ship_mode) AS Mode,
                CASE WHEN COUNT(shipping_days) = COUNT(*)
                          AND MIN(shipping_days) = MAX(shipping_days)
                          AND COUNT(DISTINCT ship_mode) = 1 THEN MIN(shipping_days) END AS days
            FROM scoped GROUP BY order_id
        ), ranked AS (
            SELECT Mode, days, ROW_NUMBER() OVER (PARTITION BY Mode ORDER BY days) AS position,
                   COUNT(*) OVER (PARTITION BY Mode) AS valid_count
            FROM orders WHERE days IS NOT NULL
        ), medians AS (
            SELECT Mode, AVG(days) AS median
            FROM ranked WHERE position IN ((valid_count + 1) / 2, (valid_count + 2) / 2)
            GROUP BY Mode
        )
        SELECT orders.Mode, COUNT(*) AS Orders, COUNT(days) AS Valid,
               COUNT(*) - COUNT(days) AS Excluded,
               AVG(days) AS "Avg days", medians.median AS "Median days"
        FROM orders LEFT JOIN medians ON orders.Mode = medians.Mode
        GROUP BY orders.Mode ORDER BY Orders DESC, orders.Mode
    """)


def explore(db, scope: Scope, search: str, limit=500):
    """Return a bounded line-item sample without customer, order or address fields."""
    predicate = "WHERE INSTR(LOWER(product || ' ' || state || ' ' || subcategory), LOWER(?)) > 0"
    return query(db, scope, f"""
        SELECT order_date AS Date, product AS Product, category AS Category,
               subcategory AS "Sub-category", region AS Region, state AS State,
               segment AS Segment, revenue AS Revenue, profit AS Profit,
               units AS Units, 100 * discount AS "Discount %",
               COUNT(*) OVER () AS "Matching lines"
        FROM scoped {predicate}
        ORDER BY order_date DESC, product, state, revenue DESC, profit DESC
        LIMIT ?
    """.replace("", ""), (search, limit))
