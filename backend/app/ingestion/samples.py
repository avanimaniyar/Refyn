import csv
import io
import json
import random

from .schemas import Sample

SAMPLES = {
    sample.id: sample
    for sample in (
        Sample(
            id="retail-sales",
            name="Retail sales",
            filename="retail-sales.csv",
            format="csv",
        ),
        Sample(
            id="customer-records",
            name="Customer records",
            filename="customer-records.json",
            format="json",
        ),
        Sample(
            id="housing-prices",
            name="Housing prices",
            filename="housing-prices.csv",
            format="csv",
        ),
    )
}


def customer_records(rng: random.Random) -> bytes:
    records: list[dict[str, str | float | bool | None]] = [
        {
            "customer_id": f"{i:05}",
            "segment": rng.choice(["Consumer", "Business", "Education"]),
            "postal_code": f"{rng.randint(100, 9999):05}",
            "joined_date": f"2024-{1 + i % 12:02}-{1 + i % 27:02}",
            "contact_opt_in": rng.choice([True, False]),
            "annual_spend": round(rng.uniform(35, 4000), 2),
        }
        for i in range(1, 181)
    ]
    records[4]["segment"] = " consumer "
    records[15]["joined_date"] = "03/04/2024"
    records[50]["contact_opt_in"] = "yes"
    records[60]["annual_spend"] = None
    del records[64]["annual_spend"]
    records[74]["postal_code"] = None
    records[82]["joined_date"] = "NA"
    records.append(records[0].copy())
    return json.dumps(records, indent=2, allow_nan=False).encode("utf-8")


def sample_bytes(sample_id: str) -> bytes:
    rng = random.Random(304)
    if sample_id == "customer-records":
        return customer_records(rng)
    if sample_id == "retail-sales":
        header = [
            "order_id",
            "order_date",
            "region",
            "category",
            "quantity",
            "unit_price",
        ]
        rows = [
            [
                f"{i:05}",
                f"2025-{1 + (i // 28) % 12:02}-{1 + i % 28:02}",
                rng.choice(["North", "South", "East", "West"]),
                rng.choice(["Home", "Stationery", "Electronics"]),
                rng.randint(1, 12),
                f"{rng.uniform(4, 240):.2f}",
            ]
            for i in range(1, 241)
        ]
        rows[3][2] = "north"
        rows[14][5] = ""
        rows[81][4] = 550
    elif sample_id == "housing-prices":
        header = [
            "property_id",
            "neighborhood",
            "floor_area_m2",
            "bedrooms",
            "year_built",
            "sale_price",
        ]
        rows = []
        for i in range(1, 221):
            area = rng.randint(42, 340)
            bedrooms = max(1, round(area / 53 + rng.uniform(-1.25, 1.25)))
            price = round(95000 + area * rng.uniform(1800, 3500) + bedrooms * 8700, -2)
            rows.append(
                [
                    f"H{i:04}",
                    rng.choice(["Birch", "Harbor", "Meadow", "Old Town"]),
                    area,
                    bedrooms,
                    rng.randint(1955, 2024),
                    int(price),
                ]
            )
        rows[6][1] = "harbor"
        rows[44][4] = ""
        rows[70][5] = 11_200_000
    else:
        raise KeyError(sample_id)
    rows.append(rows[0].copy())
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")
