"""Generate the deterministic sample dataset (seeded, reproducible).

Run: python data/sample/generate_sample_data.py
Produces: Date.csv, Products.csv, Customers.csv, Sales.csv
Ground truth is NOT stored here on purpose — tests recompute it from the
CSV files themselves with pandas, so the agent's numbers are checked
against an independent calculation.
"""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).parent
rng = random.Random(42)

PRODUCTS = [
    # (id, name, category, unit_price, unit_cost)
    ("P01", "Laptop Pro 14", "Laptops", 18500, 14200),
    ("P02", "Laptop Air 13", "Laptops", 14900, 11300),
    ("P03", "Desktop Workstation", "Desktops", 22000, 16900),
    ("P04", "Desktop Office", "Desktops", 12500, 9400),
    ("P05", "Monitor 27in 4K", "Monitors", 6800, 4900),
    ("P06", "Monitor 24in FHD", "Monitors", 3200, 2300),
    ("P07", "Mechanical Keyboard", "Accessories", 1450, 900),
    ("P08", "Wireless Mouse", "Accessories", 650, 380),
    ("P09", "USB-C Dock", "Accessories", 2100, 1300),
    ("P10", "Network Switch 24p", "Networking", 8900, 6400),
    ("P11", "Wi-Fi Router AX", "Networking", 3400, 2400),
    ("P12", "External SSD 1TB", "Storage", 2750, 1900),
]
REGIONS = ["Cairo", "Giza", "Alexandria", "Delta", "Upper Egypt"]
SEGMENTS = ["Enterprise", "SMB", "Consumer"]


def main() -> None:
    # --- Date table: 2024-01-01 .. 2026-12-31 ---
    start, end = date(2024, 1, 1), date(2026, 12, 31)
    dates = []
    d = start
    while d <= end:
        dates.append(d)
        d += timedelta(days=1)
    with open(OUT / "Date.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Date", "Year", "Quarter", "Month", "MonthName", "MonthKey"])
        for d in dates:
            q = (d.month - 1) // 3 + 1
            w.writerow([d.isoformat(), d.year, f"Q{q}", d.month,
                        d.strftime("%B"), f"{d.year}-{d.month:02d}"])

    # --- Products ---
    with open(OUT / "Products.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ProductID", "ProductName", "Category", "UnitPrice", "UnitCost"])
        for p in PRODUCTS:
            w.writerow(p)

    # --- Customers ---
    customers = []
    with open(OUT / "Customers.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["CustomerID", "CustomerName", "Segment", "Region"])
        for i in range(1, 41):
            seg = SEGMENTS[(i - 1) % len(SEGMENTS)]
            reg = REGIONS[(i - 1) % len(REGIONS)]
            customers.append((f"C{i:02d}", f"Customer {i:02d}", seg, reg))
            w.writerow(customers[-1])

    # --- Sales: seeded random orders, 2024-2026 ---
    # Volume grows year over year (2024 < 2025 < 2026) so YoY is positive.
    rows = []
    order_id = 1000
    for year, n_orders in ((2024, 420), (2025, 520), (2026, 640)):
        for _ in range(n_orders):
            order_id += 1
            d = date(year, rng.randint(1, 12), rng.randint(1, 28))
            prod = rng.choice(PRODUCTS)
            qty = rng.choice([1, 1, 1, 2, 2, 3, 4, 5])
            cust = rng.choice(customers)
            revenue = qty * prod[3]
            cost = qty * prod[4]
            rows.append([order_id, d.isoformat(), prod[0], cust[0], qty,
                         prod[3], prod[4], revenue, cost, revenue - cost])
    rows.sort(key=lambda r: (r[1], r[0]))
    with open(OUT / "Sales.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["OrderID", "OrderDate", "ProductID", "CustomerID", "Quantity",
                    "UnitPrice", "UnitCost", "Revenue", "Cost", "Profit"])
        w.writerows(rows)
    print(f"Wrote {len(rows)} sales rows, {len(dates)} dates, "
          f"{len(PRODUCTS)} products, {len(customers)} customers")


if __name__ == "__main__":
    main()
