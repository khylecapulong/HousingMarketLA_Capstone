# -*- coding: utf-8 -*-
"""
Build data.json for the LA Short-Term Rentals dashboard
-------------------------------------------------------
Reads your SQLite database (la_airbnb.db) and writes data.json, the one
small file the web page loads. Run it again any time the database changes.

Needs in the same folder:
    la_airbnb.db       your database (listings, reviews, calendar,
                       neighbourhoods, census_neighbourhood)
    map_shapes.json    neighbourhood outlines for the map (comes with the page)

Run:  python build_data.py
"""

import json
import os
import sqlite3

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "la_airbnb.db")
if not os.path.exists(DB_PATH):                      # also look one folder up
    DB_PATH = os.path.join(os.path.dirname(HERE), "la_airbnb.db")
if not os.path.exists(DB_PATH):
    raise SystemExit("Can't find la_airbnb.db. Put it in the same folder as build_data.py.")
SHAPES_PATH = os.path.join(HERE, "map_shapes.json")
OUT_PATH = os.path.join(HERE, "data.json")

AREAS = ["City of Los Angeles", "Other Cities", "Unincorporated Areas"]
ROOMS = ["Entire home/apt", "Private room", "Shared room", "Hotel room"]
FIRST_YEAR = 2012


def clean_price(series):
    """Works whether price is already a number or text like '$1,250.00'."""
    return pd.to_numeric(series.astype(str).str.replace(r"[$,]", "", regex=True), errors="coerce")


conn = sqlite3.connect(DB_PATH)
cols = {r[1] for r in conn.execute("PRAGMA table_info(listings)")}
nb_col = "neighbourhood_cleansed" if "neighbourhood_cleansed" in cols else "neighbourhood"
scraped = "last_scraped" if "last_scraped" in cols else "NULL"

# ---------------------------------------------------------------- listings
L = pd.read_sql(f"""
    SELECT id, {nb_col} AS neighbourhood, room_type, price, last_review,
           reviews_per_month, calculated_host_listings_count AS host_count,
           availability_365, minimum_nights, {scraped} AS last_scraped
    FROM listings
""", conn)
groups = dict(conn.execute("SELECT neighbourhood, neighbourhood_group FROM neighbourhoods"))
L["group"] = L["neighbourhood"].map(groups)
L = L[L["group"].isin(AREAS) & L["room_type"].isin(ROOMS)].reset_index(drop=True)

# Snapshot date: when Inside Airbnb collected the data
snap = pd.to_datetime(L["last_scraped"]).max()
if pd.isna(snap):
    snap = pd.to_datetime(pd.read_sql("SELECT MAX(date) AS d FROM reviews", conn)["d"][0])
print(f"Listings: {len(L):,}   Snapshot: {snap.date()}")

# Valid prices only (above $0 and up to $10,000), same rule as the SQL queries
price = clean_price(L["price"])
L["p"] = price.where((price > 0) & (price <= 10000))

# Booked-or-blocked days in the calendar, for estimated revenue
fdays = pd.read_sql("""
    SELECT listing_id, SUM(CASE WHEN available = 'f' THEN 1 ELSE 0 END) AS fdays
    FROM calendar GROUP BY listing_id
""", conn)
L = L.merge(fdays, left_on="id", right_on="listing_id", how="left")
L["rev"] = (L["p"] * L["fdays"]).fillna(0)
L["days"] = (snap - pd.to_datetime(L["last_review"])).dt.days

# ---------------------------------------------------------------- RFM segments
# 0 High Performer, 1 Steady, 2 At Risk, 3 Dormant, 4 New/Unproven, 5 Not scored (no price)
scored = L[L["last_review"].notna() & L["p"].notna()].copy()
quint = lambda s: pd.qcut(s.rank(method="first"), 5, labels=False) + 1
total = quint(pd.to_datetime(scored["last_review"])) + quint(scored["reviews_per_month"]) + quint(scored["p"])
scored["seg"] = np.select([total >= 12, total >= 9, total >= 6], [0, 1, 2], 3)
L["seg"] = scored["seg"].reindex(L.index)
L["seg"] = L["seg"].fillna(pd.Series(np.where(L["last_review"].isna(), 4, 5), index=L.index)).astype(int)

# Likely inactive: no price and no open dates, or a minimum stay over 365 nights
L["inactive"] = ((L["p"].isna() & (L["availability_365"] == 0)) | (L["minimum_nights"] > 365)).astype(int)

# ---------------------------------------------------------------- map shapes + census
shapes = json.load(open(SHAPES_PATH))
census = pd.read_sql("SELECT neighbourhood, median_income, housing_units FROM census_neighbourhood", conn).set_index("neighbourhood")
num = lambda v: None if pd.isna(v) else int(v)
NBP = [[name, grp, d, num(census["median_income"].get(name)), num(census["housing_units"].get(name))]
       for name, grp, d in shapes["shapes"]]
# Neighbourhoods with no outline on the map (Avalon, Catalina Island) still get a row,
# so they count in the Top 5 lists and the side panel, the same as in the SQL queries.
drawn = {row[0] for row in NBP}
for name in sorted(set(L["neighbourhood"]) - drawn):
    NBP.append([name, groups.get(name), "", num(census["median_income"].get(name)), num(census["housing_units"].get(name))])
nb_index = {row[0]: i for i, row in enumerate(NBP)}
extra = []

intcol = lambda s, scale=1: [int(round(x * scale)) if pd.notna(x) else -1 for x in s]
LIST = {
    "nb": [nb_index.get(n, -1) for n in L["neighbourhood"]],
    "nbx": [extra.index(n) if n in extra else -1 for n in L["neighbourhood"]],
    "ar": [AREAS.index(g) for g in L["group"]],
    "rm": [ROOMS.index(r) for r in L["room_type"]],
    "pr": [round(float(x), 2) if pd.notna(x) else -1 for x in L["p"]],
    "sg": L["seg"].tolist(),
    "rv": [int(round(x)) for x in L["rev"]],
    "dy": intcol(L["days"]),
    "rpm": intcol(L["reviews_per_month"], 100),
    "mh": [int(x >= 2) if pd.notna(x) else 0 for x in L["host_count"]],
    "in": L["inactive"].tolist(),
}

# ---------------------------------------------------------------- reviews by month
R = pd.read_sql("SELECT listing_id, date FROM reviews", conn)
R = R.merge(L[["id", "group", "room_type"]], left_on="listing_id", right_on="id", how="inner")
dates = pd.to_datetime(R["date"])
R["y"], R["m"] = dates.dt.year, dates.dt.month
years = list(range(FIRST_YEAR, snap.year + 1))
R = R[R["y"].between(FIRST_YEAR, snap.year)]
TRM = {}
for a in ["All"] + AREAS:
    ra = R if a == "All" else R[R["group"] == a]
    TRM[a] = {}
    for r in ["All"] + ROOMS:
        rr = ra if r == "All" else ra[ra["room_type"] == r]
        counts = rr.groupby(["y", "m"]).size()
        TRM[a][r] = [int(counts.get((y, m), 0)) for y in years for m in range(1, 13)]

# ---------------------------------------------------------------- write
out = {"D": {"NBP": NBP, "years": years, "H": shapes["H"], "snapshot": str(snap.date())},
       "TRM": TRM, "L": LIST, "extraNames": extra}
with open(OUT_PATH, "w") as f:
    json.dump(out, f, separators=(",", ":"))
conn.close()

print(f"Likely active: {len(L) - L['inactive'].sum():,}   Reviews counted: {len(R):,}")
print(f"Wrote {OUT_PATH} ({os.path.getsize(OUT_PATH) / 1e6:.1f} MB)")
