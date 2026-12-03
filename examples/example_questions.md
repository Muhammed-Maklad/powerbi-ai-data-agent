# Example Questions — verified against the sample data (local mode)

Every answer below was produced by the agent executing DAX against the
local test model, and is asserted by the pytest suite.

## English

| # | Question | Executed DAX (essence) | Result |
|---|---|---|---|
| 1 | What was the total revenue in 2026? | `ROW("Total Revenue", CALCULATE([Total Revenue], YEAR('Date'[Date]) = 2026))` | **11,644,000 EGP** |
| 2 | What was the total revenue in 2025? | same, year 2025 | 9,741,850 EGP |
| 3 | What was the total revenue in 2024? | same, year 2024 | 7,823,950 EGP |
| 4 | What is the total profit in 2026? | `[Total Profit]`, year 2026 | 2,990,320 EGP |
| 5 | What is the total cost in 2026? | `[Total Cost]`, year 2026 | 8,653,680 EGP |
| 6 | How many orders were there in 2026? | `[Order Count]`, year 2026 | 640 |
| 7 | Show revenue by category in 2026 | `SUMMARIZECOLUMNS('Products'[Category], FILTER('Date', ...2026), "Total Revenue", [Total Revenue])` | Laptops 4,193,000; Desktops 3,729,000; Networking 1,625,400; Monitors 1,258,000; Accessories 497,600; Storage 341,000 |
| 8 | What are the top 5 products by revenue? | `TOPN(5, SUMMARIZECOLUMNS('Products'[ProductName], ...), [Total Revenue])` | Desktop Workstation 6,688,000; Laptop Pro 14 5,975,500; Laptop Air 13 4,365,700; Desktop Office 3,287,500; Network Switch 24p 2,322,900 |
| 9 | Compare total revenue 2026 vs 2025 (YoY) | `ROW("Total Revenue 2026", CALCULATE(..., 2026), "Total Revenue 2025", CALCULATE(..., 2025))` | +19.53% |
| 10 | Show revenue by region | `SUMMARIZECOLUMNS('Customers'[Region], "Total Revenue", [Total Revenue])` | Delta 6,316,600; Giza 5,944,350; Alexandria 5,715,400; Cairo 5,670,500; Upper Egypt 5,562,950 (all time) |
| 11 | Show revenue by month in 2026 | `SUMMARIZECOLUMNS('Date'[MonthKey], FILTER('Date', ...2026), ...)` | 12 rows, Mar 2026 highest at 1,329,650 |
| 12 | (follow-up) And what about the profit? | reuses previous year + metric switch | 2,990,320 EGP (after Q1) |

## العربية

| # | السؤال | النتيجة |
|---|---|---|
| 1 | ما هو إجمالي الإيرادات في 2026؟ | **11,644,000 EGP** — نفس الرقم المنفَّذ في السؤال الإنجليزي |
| 2 | ما هو إجمالي الربح في 2025؟ | 2,489,110 EGP |
