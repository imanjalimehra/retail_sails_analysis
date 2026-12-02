"""Shared Plotly styles and display formats for the historical dashboard."""
import math
import re

import pandas as pd
import plotly.express as px
import streamlit as st

# Trace colors retain contrast on both themed backgrounds.
TEAL = "#098174"
BLUE = "#5472E5"
LOSS = "#C95872"


def fmt(value, style="amount", compact=False):
    if value is None or pd.isna(value) or not math.isfinite(value):
        return "N/A"
    if style == "percent":
        return f"{value:,.2f}%"
    absolute = abs(value)
    if compact and absolute >= 1_000:
        divisor, suffix = (1_000_000, "M") if absolute >= 1_000_000 else (1_000, "K")
        return f"{value / divisor:,.2f}{suffix}"
    if style == "count":
        return f"{value:,.0f}"
    whole, decimal = f"{value:.2f}".split(".")
    # Keep three digits in the last group and pairs to its left.
    grouped = re.sub(r"(?<=\d)(?=(?:\d{2})*\d{3}$)", ",", whole)
    return f"{grouped}.{decimal}"


def draw(fig, height=300):
    fig.update_layout(
        height=height, margin=dict(l=4, r=8, t=16, b=8),
        legend_title_text="", hoverlabel=dict(namelength=-1),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    )
    fig.update_xaxes(automargin=True)
    fig.update_yaxes(automargin=True)
    st.plotly_chart(fig, width="stretch", theme="streamlit", config={"displayModeBar": False})


def bars(data, key, metric, height=300, *, style="amount", accent=BLUE):
    rows = data.dropna(subset=[metric]).copy()
    if rows.empty:
        st.info("No groups match this view.")
        return
    rows["Bar position"] = rows.reset_index(drop=True).index.astype(str)
    rows["Label"] = rows[key].map(lambda value: value if len(value) <= 38 else value[:35] + "…")
    rows["Formatted amount"] = rows[metric].map(lambda value: fmt(value, style))
    rows["Bar label"] = rows[metric].map(lambda value: fmt(value, style, compact=True))
    rows["Result"] = rows[metric].map(lambda value: "Loss" if value < 0 else "Non-negative")
    fig = px.bar(
        rows, x=metric, y="Bar position", orientation="h", color="Result",
        custom_data=[key, "Formatted amount"], text="Bar label",
        color_discrete_map={"Non-negative": accent, "Loss": LOSS},
    )
    fig.update_traces(hovertemplate=f"%{{customdata[0]}}<br>{metric} %{{customdata[1]}}<extra></extra>")
    fig.update_traces(textposition="outside", cliponaxis=False, width=0.58)
    fig.update_layout(showlegend=False, bargap=0.28)
    fig.update_xaxes(title=None, ticksuffix="%" if style == "percent" else None, nticks=5)
    low = min(rows[metric].min(), 0)
    high = max(rows[metric].max(), 0)
    padding = (high - low or 1) * 0.18
    fig.update_xaxes(range=[low - padding if low < 0 else 0, high + padding])
    fig.update_yaxes(
        title=None, type="category", categoryorder="array", categoryarray=rows["Bar position"].tolist(),
        autorange="reversed", tickmode="array", tickvals=rows["Bar position"].tolist(),
        ticktext=rows["Label"].tolist(),
    )
    draw(fig, height)


def trend(data, metric, height=270):
    rows = data.assign(**{"Formatted amount": data[metric].map(fmt)})
    fig = px.line(rows, x="Month", y=metric, custom_data=["Formatted amount", "Coverage"],
                  markers=True, color_discrete_sequence=[BLUE if metric == "Revenue" else TEAL])
    fig.update_traces(
        connectgaps=False, marker_size=4, line_width=2.5,
        hovertemplate=f"%{{x}}<br>{metric} %{{customdata[0]}}<br>%{{customdata[1]}}<extra></extra>",
    )
    fig.update_xaxes(title=None, nticks=8, showgrid=False)
    if metric == "Revenue":
        fig.update_traces(fill="tozeroy", fillcolor="rgba(84, 114, 229, 0.18)")
    draw(fig, height)


def table(data, columns=None, *, height="auto"):
    formats = {
        field: st.column_config.NumberColumn(format=pattern)
        for field, pattern in {
            "Margin": "%.2f%%",
            "Discount %": "%.2f%%", "Revenue share": "%.2f%%", "Revenue MoM %": "%.2f%%",
            "Avg days": "%.2f", "Median days": "%.1f",
            "Orders": "%d", "Lines": "%d", "Units": "%d",
            "Valid": "%d", "Excluded": "%d",
        }.items()
    }
    amount_formats = {field: fmt for field in ("Revenue", "Profit") if field in data}
    display = data.style.format(amount_formats) if amount_formats else data
    st.dataframe(display, hide_index=True, width="stretch", height=height, column_order=columns, column_config=formats)
