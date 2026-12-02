"""Regression tests for data cleaning, SQL definitions and Streamlit page behavior."""
import io
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from src import database as sql
from src.data import FIELDS, ROOT, SOURCE, clean, read_source


def fixture():
    base = {
        "Order ID": "A", "Order Date": "05/02/2024", "Ship Date": "07/02/2024",
        "Ship Mode": "Standard", "Customer ID": "C1", "Segment": "Consumer",
        "Region": "East", "State": "New York", "Product ID": "P1",
        "Category": "Furniture", "Sub-Category": "Chairs", "Product Name": "Chair",
        "Sales": "100", "Profit": "30", "Quantity": "1", "Discount": "0",
        "Customer Name": "Private Name", "Postal Code": "12345",
    }
    return pd.DataFrame([
        base,
        base | {"Product ID": "P2", "Product Name": "Table", "Sub-Category": "Tables",
                "Sales": "25", "Profit": "-10", "Discount": "0.4"},
        base | {"Order ID": "B", "Order Date": "08/02/2024", "Ship Date": "07/02/2024",
                "Category": "Technology", "Sub-Category": "Phones", "Product ID": "P3",
                "Product Name": "Phone", "Sales": "75", "Profit": "0", "Discount": "0.2"},
        base | {"Order ID": "C", "Customer ID": None, "Order Date": "01/04/2024", "Ship Date": None,
                "Region": "West", "Sales": "0", "Profit": "-2", "Discount": "invalid"},
        base | {"Order ID": "D", "Order Date": "31/02/2024", "Sales": "bad", "Quantity": "bad"},
        base | {"Order ID": "E", "Order Date": "03/01/2024", "Ship Date": "08/01/2024",
                "Customer ID": "C2", "Product Name": "Chair alternate", "Sales": "10", "Profit": "1"},
    ])


class DashboardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.db = Path(cls.tmp.name) / "test.db"
        cls.data, cls.audit = clean(fixture())
        cls.audit.update(source_file="fixture.csv", built_utc="2024-04-02 00:00 UTC")
        sql.build_database(cls.db, cls.data, cls.audit)
        cls.scope = sql.Scope("2024-01-03", "2024-04-01")

    def test_cleaning_and_line_grain(self):
        self.assertEqual(len(self.data), 5)
        self.assertEqual(self.audit["excluded_rows"], 1)
        self.assertEqual(self.audit["invalid_fields"]["order_date"], 1)
        self.assertEqual(self.audit["invalid_fields"]["revenue"], 1)
        self.assertEqual(self.audit["invalid_fields"]["units"], 1)
        self.assertEqual(self.audit["invalid_fields"]["discount"], 1)
        self.assertEqual(self.audit["negative_shipping_lines"], 1)
        self.assertEqual(self.audit["missing_shipping_lines"], 1)
        self.assertEqual(self.audit["missing_fields"]["Customer ID"], 1)
        self.assertEqual(self.audit["products_with_name_variants"], 1)
        self.assertEqual(self.data.loc[0, "order_date"], "2024-02-05")
        self.assertEqual(set(self.data.loc[self.data.product_id == "P1", "product"]), {"Chair"})
        doubled, audit = clean(pd.concat([fixture(), fixture().iloc[[0]]], ignore_index=True))
        self.assertEqual(len(doubled), 6)
        self.assertEqual(audit["identical_lines"], 1)
        with self.assertRaises(ValueError):
            clean(fixture().drop(columns=next(iter(FIELDS))))

    def test_default_and_filtered_parity(self):
        cases = (
            self.scope,
            sql.Scope("2024-02-05", "2024-02-05", (("category", ("Furniture",)),)),
            sql.Scope("2024-02-01", "2024-02-29", (("category", ("Furniture",)), ("region", ("East",)))),
        )
        with sql.connect(self.db) as db:
            for scope in cases:
                with self.subTest(scope=scope):
                    expected = self.data[self.data.order_date.between(scope.start, scope.end)]
                    for field, values in scope.filters:
                        expected = expected[expected[field].isin(values)]
                    actual = sql.kpis(db, scope)
                    self.assertEqual(actual["Lines"], len(expected))
                    self.assertEqual(actual["Orders"], expected.order_id.nunique())
                    self.assertEqual(actual["Customers"], expected.customer_id.nunique())
                    self.assertAlmostEqual(actual["Revenue"], expected.revenue.sum())
                    self.assertAlmostEqual(actual["Profit"], expected.profit.sum())
                    self.assertAlmostEqual(actual["Margin"], 100 * expected.profit.sum() / expected.revenue.sum())
                    self.assertAlmostEqual(actual["AOV"], expected.revenue.sum() / expected.order_id.nunique())
                    self.assertEqual(actual["Units"], expected.units.sum())

    def test_empty_zero_and_parameter_binding(self):
        with sql.connect(self.db) as db:
            for values in ((), ("East') OR 1=1 --",)):
                empty = sql.kpis(db, sql.Scope(self.scope.start, self.scope.end, (("region", values),)))
                self.assertEqual(empty["Lines"], 0)
                self.assertTrue(pd.isna(empty["AOV"]))
            zero = sql.kpis(db, sql.Scope("2024-04-01", "2024-04-01"))
            self.assertEqual(zero["Revenue"], 0)
            self.assertEqual(zero["AOV"], 0)
            self.assertTrue(pd.isna(zero["Margin"]))
            self.assertEqual(zero["Profit"], -2)

    def test_months_and_comparison(self):
        coverage = ("2024-01", "2024-02", "2024-04")
        with sql.connect(self.db) as db:
            months = sql.monthly(db, self.scope, coverage).set_index("Month")
            self.assertEqual(months.index.tolist(), ["2024-01", "2024-02", "2024-03", "2024-04"])
            self.assertEqual(months.loc["2024-02", "Revenue"], 200)
            self.assertTrue(pd.isna(months.loc["2024-03", "Revenue"]))
            self.assertTrue(months["Revenue MoM %"].isna().all())
            only_west = sql.Scope(self.scope.start, self.scope.end, (("region", ("West",)),))
            months = sql.monthly(db, only_west, coverage)
            self.assertEqual(months.iloc[1]["Revenue"], 0)
            complete = sql.monthly(db, sql.Scope("2024-01-01", "2024-02-29"), coverage)
            self.assertAlmostEqual(complete.iloc[1]["Revenue MoM %"], 1900)
        self.assertIsNone(sql.previous_scope(self.scope, self.scope.start, self.scope.end, coverage))
        self.assertIsNone(sql.previous_scope(sql.Scope("2024-04-01", "2024-04-01"), self.scope.start, self.scope.end, coverage))
        comparable = sql.Scope("2024-02-05", "2024-02-08", (("region", ("East",)),))
        self.assertEqual(sql.previous_scope(comparable, self.scope.start, self.scope.end, coverage),
                         sql.Scope("2024-02-01", "2024-02-04", comparable.filters))

    def test_repeat_shipping_products_and_discounts(self):
        with sql.connect(self.db) as db:
            repeat = sql.customers(db, self.scope)
            self.assertEqual(repeat, {"Customers": 2, "Repeat": 1, "Rate": 50.0})
            contributions = sql.customer_contribution(db, self.scope)
            self.assertEqual(contributions["Revenue"].tolist(), [200, 10])
            self.assertAlmostEqual(contributions.iloc[0]["Revenue share"], 100 * 200 / 210)
            self.assertNotIn("customer_id", contributions.columns)
            ship = sql.shipping(db, self.scope).iloc[0]
            self.assertEqual((ship["Orders"], ship["Valid"], ship["Excluded"]), (4, 2, 2))
            self.assertEqual(ship["Median days"], 3.5)
            self.assertEqual(ship["Avg days"], 3.5)
            self.assertEqual(sql.products(db, self.scope, "Loss")["Product ID"].tolist(), ["P2"])
            self.assertEqual(sql.discounts(db, self.scope)["Band"].tolist(), ["0%", ">0–20%", ">20–40%", "Unknown"])

    def test_filtered_export_and_search(self):
        from app import load_view, PAGES

        scope = sql.Scope("2024-02-01", "2024-02-29", (("category", ("Furniture",)),))
        with sql.connect(self.db) as db:
            start, end, months, _ = sql.snapshot(db)
        with patch.dict(os.environ, {"RETAIL_DB_PATH": str(self.db)}):
            _, payload = load_view(self.db, self.db.stat().st_mtime_ns, scope, PAGES[3],
                                   (start, end, months), "Revenue", 10, "table")
        export = pd.read_csv(io.StringIO(payload["category_csv"]))
        self.assertEqual(export.iloc[0]["Category"], "Furniture")
        self.assertEqual(export.iloc[0]["Revenue"], 125)
        self.assertEqual(export.iloc[0]["Orders"], 1)
        self.assertEqual(payload["sample"]["Product"].tolist(), ["Table"])
        for frame in (export, payload["sample"]):
            self.assertTrue({"Customer Name", "Customer ID", "Order ID", "Postal Code"}.isdisjoint(frame.columns))
            self.assertNotIn("Private Name", frame.to_csv(index=False))

    def test_app_pages_filters_reset_and_empty_states(self):
        with patch.dict(os.environ, {"RETAIL_DB_PATH": str(self.db)}):
            app = AppTest.from_file(str(ROOT / "app.py")).run()
            for page in ("Executive Overview", "Products & Profitability", "Customers & Regions", "Data Explorer"):
                app.button_group(key="report_page").set_value(page).run()
                self.assertFalse(app.exception, page)
            self.assertEqual(len(app.get("download_button")), 1)
            app.text_input[0].set_value("never matches").run()
            self.assertIn("No matching products", app.info[0].value)
            app.button_group(key="report_page").set_value("Executive Overview").run()
            app.multiselect(key="category").set_value(["Furniture"]).run()
            self.assertEqual(app.metric[0].value, "135.00")
            self.assertIn("Sales / order", [metric.label for metric in app.metric])
            for page in ("Products & Profitability", "Customers & Regions", "Data Explorer"):
                app.button_group(key="report_page").set_value(page).run()
                self.assertFalse(app.exception, page)
            app.button_group(key="report_page").set_value("Executive Overview").run()
            app.multiselect(key="category").set_value([]).run()
            self.assertIn("No line items", app.warning[0].value)
            app.button[0].click().run()
            self.assertEqual(app.metric[0].value, "210.00")
            app.date_input[0].set_value((date(2024, 4, 1), date(2024, 4, 1))).run()
            self.assertEqual(app.metric[2].value, "N/A")
            self.assertFalse(app.exception)

    def test_missing_database_has_build_instructions(self):
        with patch.dict(os.environ, {"RETAIL_DB_PATH": str(self.db.with_name("missing.db"))}):
            app = AppTest.from_file(str(ROOT / "app.py")).run()
            self.assertIn("python analysis.py", app.error[0].value)
            self.assertFalse(app.exception)

    def test_actual_source_totals_when_available(self):
        if not SOURCE.exists():
            self.skipTest("Local sample extract is unavailable")
        raw = pd.read_csv(SOURCE, encoding="utf-8-sig")
        lines, audit = read_source(SOURCE)
        self.assertEqual(audit["retained_rows"], len(raw))
        database = Path(self.tmp.name) / "real.db"
        sql.build_database(database, lines, audit)
        with sql.connect(database) as db:
            start, end, _, _ = sql.snapshot(db)
            totals = sql.kpis(db, sql.Scope(start, end))
            self.assertEqual(totals["Orders"], raw["Order ID"].nunique())
            self.assertAlmostEqual(totals["Revenue"], raw["Sales"].sum(), places=6)
            self.assertAlmostEqual(totals["Profit"], raw["Profit"].sum(), places=6)
            eastern_furniture = raw[raw["Region"].eq("East") & raw["Category"].eq("Furniture")]
            subset = sql.kpis(db, sql.Scope(start, end, (("region", ("East",)), ("category", ("Furniture",)))))
            self.assertAlmostEqual(subset["Revenue"], eastern_furniture["Sales"].sum(), places=6)
            self.assertEqual(subset["Orders"], eastern_furniture["Order ID"].nunique())


if __name__ == "__main__":
    unittest.main()
