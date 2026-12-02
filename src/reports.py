"""Optional offline aggregate exports for the same full snapshot used by the app."""
from pathlib import Path

from src import database as sql


def write_reports(db, scope: sql.Scope, months, destination: Path):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    category = sql.grouped(db, scope, "category").rename(columns={"Grouping": "Category"})
    region = sql.grouped(db, scope, "region").rename(columns={"Grouping": "Region"})
    monthly = sql.monthly(db, scope, months)
    reports = {
        "category": category,
        "regional": region,
        "monthly": monthly,
        "product": sql.products(db, scope),
        "segment": sql.grouped(db, scope, "segment").rename(columns={"Grouping": "Segment"}),
    }
    destination.mkdir(parents=True, exist_ok=True)
    for name, frame in reports.items():
        frame.to_csv(destination / f"{name}_analysis.csv", index=False)

    charts = (
        ("revenue_by_category", category, "Category", "Revenue", "Revenue by category"),
        ("profit_by_region", region, "Region", "Profit", "Profit by region"),
        ("monthly_revenue", monthly, "Month", "Revenue", "Monthly revenue"),
    )
    for filename, frame, dimension, metric, title in charts:
        figure = Figure(figsize=(8, 4), layout="constrained")
        FigureCanvasAgg(figure)
        axis = figure.subplots()
        if dimension == "Month":
            axis.plot(frame[dimension], frame[metric], color="#0B6768", marker=".", linewidth=1.5)
            axis.set_xticks(frame[dimension].iloc[::max(1, len(frame) // 8)])
            axis.tick_params(axis="x", labelrotation=30)
        else:
            colors = ["#AE3B42" if value < 0 else "#0B6768" for value in frame[metric]]
            axis.bar(frame[dimension], frame[metric], color=colors)
        axis.set(title=title, ylabel=f"{metric} (source units)")
        axis.ticklabel_format(axis="y", style="plain")
        axis.axhline(0, color="#91A3B4", linewidth=1)
        axis.grid(axis="y", alpha=0.2)
        figure.savefig(destination / f"{filename}.png", dpi=150)
