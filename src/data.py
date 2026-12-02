"""Normalize the local Superstore extract and record the decisions made during ETL."""
import hashlib
import math
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "sampleSuperstore.csv"
DATABASE = ROOT / "outputs" / "retail_analytics.db"
FIELDS = {
    "Order ID": "order_id", "Order Date": "order_date", "Ship Date": "ship_date",
    "Ship Mode": "ship_mode", "Customer ID": "customer_id", "Segment": "segment",
    "Region": "region", "State": "state", "Product ID": "product_id",
    "Category": "category", "Sub-Category": "subcategory", "Product Name": "product",
    "Sales": "revenue", "Profit": "profit", "Quantity": "units", "Discount": "discount",
}
DIMENSIONS = ("region", "category", "subcategory", "segment")


def clean(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Keep one record per source line. The file has no verified business line key."""
    raw = raw.copy()
    raw.columns = raw.columns.str.strip()
    missing = set(FIELDS) - set(raw.columns)
    if missing or not raw.columns.is_unique:
        raise ValueError(f"Missing columns or duplicate headers. Missing: {', '.join(sorted(missing))}")
    raw = raw.replace(r"^\s*$", pd.NA, regex=True)
    audit = {
        "raw_rows": len(raw),
        "source_columns": len(raw.columns),
        "missing_fields": {
            column: int(count) for column, count in raw.isna().sum().items() if count
        },
        "identical_lines": int(raw.loc[:, ~raw.columns.str.startswith("Unnamed:")].duplicated().sum()),
    }
    lines = raw[list(FIELDS)].rename(columns=FIELDS)
    audit["invalid_fields"] = {}
    for field in ("order_date", "ship_date", "revenue", "profit", "units", "discount"):
        original = lines[field]
        if field.endswith("_date"):
            parsed = pd.to_datetime(original.astype("string").str.strip(), format="%d/%m/%Y", errors="coerce")
        else:
            parsed = pd.to_numeric(original, errors="coerce")
            parsed = parsed.where(parsed.map(lambda value: pd.notna(value) and math.isfinite(value)))
            if field == "discount":
                parsed = parsed.where(parsed.between(0, 1))
        audit["invalid_fields"][field] = int((original.notna() & parsed.isna()).sum())
        lines[field] = parsed
    for field in ("order_id", "customer_id", "product_id", "product", *DIMENSIONS, "state", "ship_mode"):
        lines[field] = lines[field].astype("string").str.strip()
    required = ["order_id", "order_date", "revenue", "profit"]
    audit["missing_essential"] = lines[required].isna().sum().astype(int).to_dict()
    lines = lines.dropna(subset=required).copy()
    if lines.empty:
        raise ValueError("No usable rows. Check the required fields and DD/MM/YYYY order dates.")
    for field in (*DIMENSIONS, "state", "ship_mode", "product"):
        lines[field] = lines[field].fillna("Unknown")
    lines["shipping_days"] = (lines["ship_date"] - lines["order_date"]).dt.days
    audit["negative_shipping_lines"] = int(lines["shipping_days"].lt(0).sum())
    audit["missing_shipping_lines"] = int(lines["shipping_days"].isna().sum())
    lines["shipping_days"] = lines["shipping_days"].where(lines["shipping_days"].ge(0))
    audit["retained_rows"] = len(lines)
    audit["excluded_rows"] = len(raw) - len(lines)
    audit["negative_revenue_lines"] = int(lines["revenue"].lt(0).sum())

    # Use one stable label per ID. Most frequent nonblank name wins, with lexical tie-break.
    names = lines.dropna(subset=["product_id"])
    names = names.loc[names["product"].ne("Unknown")]
    counts = names.groupby(["product_id", "product"]).size().reset_index(name="lines")
    audit["products_with_name_variants"] = int(
        counts.groupby("product_id").size().gt(1).sum()
    )
    canonical = counts.sort_values(["lines", "product"], ascending=[False, True]).drop_duplicates("product_id")
    lines["product"] = lines["product_id"].map(canonical.set_index("product_id")["product"]).fillna(lines["product"])
    lines["order_date"] = lines["order_date"].dt.strftime("%Y-%m-%d")
    lines = lines.drop(columns="ship_date")
    return lines, audit


def read_source(path: Path) -> tuple[pd.DataFrame, dict]:
    """Read local bytes once so the audit fingerprint describes the imported snapshot."""
    from io import BytesIO

    content = path.read_bytes()
    raw = pd.read_csv(BytesIO(content), encoding="utf-8-sig", dtype="string")
    lines, audit = clean(raw)
    audit["source_file"] = path.name
    audit["source_sha256"] = hashlib.sha256(content).hexdigest()
    return lines, audit
