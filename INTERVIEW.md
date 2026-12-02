# Recruiter walkthrough

## 45-second pitch

I built Retail Intelligence, a dashboard that helps category and regional managers see which sales are profitable. While checking the original pipeline, I found that automatic date parsing had dropped nearly 6,000 rows. I verified the day-first format and rebuilt the pipeline, recovering all 9,994 order lines across 5,009 orders. The dashboard queries SQLite for consistent metrics across product, customer and regional views. For example, Furniture generated roughly a third of sales but had only a 2.49% profit margin. I tested the totals independently and built a drill-down so a manager can see where that result comes from.

## Two-to-three-minute demo

1. **Start on Executive Overview.** Describe the audience and the business question. The user wants to know which categories sell well and where profitability is weak. Show the period, sales, profit, orders and margin. Open the KPI help to see the exact value behind a compact number.
2. **Read the data grain.** Each row is a product line on an order. A basket with a chair and a desk can create two rows with the same order ID. I sum the line amounts and count the order ID once. To measure overall margin, I divide summed profit by summed revenue.
3. **Filter to Furniture.** Show how the totals and trend react. Explain that sales per matching order measures the Furniture part of the basket. Move to Products & Profitability, select Tables and switch the ranking to largest losses. The full data shows that Tables lost 17,725.48 on 206,965.53 in sales. Review the discount bands as associations and compare similar products before proposing a pricing change.
4. **Show Customers & Regions.** A repeat customer has two unique matching orders in the selected period. Move to shipping and explain why each order gets one duration even if it contains several lines. The measure stops when an order is shipped.
5. **Close in Data Explorer.** Show the data quality audit and the filtered category CSV. Explain the date parsing fix, the read-only analytical queries, and the independent tests of totals, repeat counts, zero denominators and UI filters.

## Resume bullets

- Built a four-page retail BI dashboard with Streamlit, Plotly and SQLite, supporting date, product, region and segment filters across 9,994 order lines and 5,009 orders.
- Corrected a day-first date parsing issue that had excluded 5,952 order lines. Reconciled rebuilt aggregate revenue, profit and distinct order counts against the original extract.
- Implemented parameterized SQLite queries for filtered KPIs, product profitability, repeat customers and median order-to-ship time, with automated data and Streamlit interaction tests.

## Technical interview questions

| Question | Answer |
| --- | --- |
| Why did you build this? | Category managers need revenue and profitability in the same place. A high-selling category can contribute very little profit. The drill-down can identify products for review. |
| Walk me through ETL. | Extract the local CSV. Transform it with pandas by checking headers, parsing day-first dates, validating numerics, retaining legitimate repeated order lines and standardizing product names. Load the transformed lines and audit into a SQLite file. |
| How do you know the format is day-first? | Some dates have a first component greater than 12. Explicit day-first parsing accepted every order and ship date and produced zero negative order-to-ship durations. The previous implicit parser kept 4,042 rows and misread ambiguous dates. |
| Why keep the single duplicate-looking record? | All business fields match but the data has no verified line key. This could be a legitimate repeated line. I kept both and recorded the count so the choice can be revisited if a reliable key becomes available. |
| What makes SQL substantive here? | Dashboard aggregates are queried directly from SQLite. A CTE defines the filtered lines. SQL computes sums, distinct counts, rankings and shipping statistics. Pandas handles cleaning and prepares the month calendar for charts. |
| What happens if an order has a chair and a laptop? | With no product filter, it is one order. It can also count once under each matching category. Category order counts cannot be added to get the overall number. |
| Why divide totals for margin? | It weights each line by its revenue. A line with 100 sales and 30 profit plus a line with 25 sales and a 10 loss gives 20 divided by 125, or 16%. Averaging 30% and −40% would give −5%, which misstates the combined result. |
| Can you explain AOV under filters? | Revenue divided by distinct matching orders. With a product filter, a basket can be partially represented because other categories are excluded. The app labels the result sales per order and explains the scope. |
| How do you compare periods? | Same number of calendar days and same dimension filters, immediately before the selected dates. Coverage gaps or a known nonpositive baseline prevent misleading relative growth. Margin changes are differences in percentage points. |
| What makes the discount result actionable? | It identifies which orders or SKUs to investigate. I would compare the same products and markets over similar periods and request campaign intent and cost data before proposing a discount change. |
| How do you calculate median shipping time? | Collapse lines to one duration per order where all selected lines agree. Rank durations per mode and average the middle one or two values. A 5-day median is a measure of time to ship, and says nothing about time to deliver. |
| How do filters, caching and rebuilds work? | Dates and filter values are SQL parameters, with OR within a dimension and AND across dimensions. Caches key on the snapshot and the selected query inputs. A complete rebuild replaces the old file atomically and the next interaction uses fresh results. |
| How did you test it? | I compared SQL revenue, profit and order counts with independent pandas calculations. A synthetic fixture tested conflicting assumptions such as repeated order IDs, invalid dates, missing months and zero revenue. Streamlit AppTest exercised the pages and controls. |
| What would you add with a better dataset? | Verified currency, a business line key, cost components, delivery timestamps and a coverage calendar. Those would support more reliable discount, margin and fulfilment decisions. |

If asked about AI assistance, explain which parts you used it for and show how you verified them. Be ready to trace one metric from the source row through the SQL query to the visual and reproduce it on a small example.
