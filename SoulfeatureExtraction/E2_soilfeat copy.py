import os
import gc
import geopandas as gpd
import sys
import pandas as pd
import numpy as np
from shapely.geometry import Point  # ← added
sys.path.append("/home/ramir713/repos/")
from dagtools.dagtools import config
from dagtools.dagtools.boundaries.boundaries import get_state_from_coords  # already there

CSB_PATH = os.path.join(
    config.SHARED_DIR,
    "NationalCSB_2017-2024_rev23",
    "NationalCSB_2017-2024_rev23",
    "csb_preprocessed.parquet",
)

# ── HELPER: snapshot of county counts per state ───────────────────────────────
def county_snapshot(gdf, label):
    counts = gdf.groupby('STATEFIPS')['CNTYFIPS'].nunique().reset_index()
    counts.columns = ['STATEFIPS', 'n_counties']
    total = counts['n_counties'].sum()
    print(f"\n{'='*55}")
    print(f"  {label}  →  {total} total counties")
    print(f"{'='*55}")
    print(counts.to_string(index=False))
    return counts

# ── HELPER: diff between two snapshots ───────────────────────────────────────
def county_diff(snap_before, snap_after, gdf_before, label_before, label_after):
    merged = snap_before.merge(snap_after, on='STATEFIPS', how='outer',
                               suffixes=('_before', '_after')).fillna(0)
    merged['lost'] = merged['n_counties_before'] - merged['n_counties_after']
    changed = merged[merged['lost'] != 0]
    if changed.empty:
        print(f"\n✓ No counties lost between [{label_before}] → [{label_after}]")
        return

    print(f"\n{'='*55}")
    print(f"  Counties lost: [{label_before}] → [{label_after}]")
    print(f"{'='*55}")
    print(changed[['STATEFIPS', 'n_counties_before', 'n_counties_after', 'lost']].to_string(index=False))

    # Show exactly which FIPS were dropped
    fips_before = set(zip(gdf_before['STATEFIPS'], gdf_before['CNTYFIPS']))
    # Reconstruct fips_after from snap_after index — pass gdf_after explicitly
    return fips_before  # caller compares against next gdf

def get_dominant_mukey(
    df,
    lat_col,
    lon_col,
    src_dir=os.path.join(config.SHARED_DIR, "features", "gSSURGO", "processed"),
    geom_col=None,
):
    dominant_mukeys = {}
    skipped = []

    for i, row in df.iterrows():
        if i % 100 == 0:
            print(f'row {i}/{len(df)}', end='\r')

        # Capture full FIPS upfront, available in all skip cases
        statefips = row['STATEFIPS']
        cntyfips  = row['CNTYFIPS']
        full_fips = f"{statefips}{cntyfips}"

        lat = row[lat_col]
        lon = row[lon_col]
        state_abbv = get_state_from_coords(lon, lat)
        if state_abbv is None:
            skipped.append((full_fips, statefips, cntyfips, "could not identify state"))
            continue

        if geom_col:
            geometry = row[geom_col]
        else:
            geometry = Point(lon, lat).buffer(1000 / 111320)

        geometry = geometry.buffer(0)
        spatial_gdf = gpd.GeoDataFrame({"geometry": [geometry]}, crs="EPSG:4326")

        file_name = f"{src_dir}/gssurgo_map_{state_abbv.lower()}.gpkg"
        try:
            soils_gdf = gpd.read_file(file_name, bbox=spatial_gdf, layer=0)
        except Exception as e:
            
            skipped.append((full_fips, statefips, cntyfips, f"{state_abbv} read error: {e}"))
            continue

        if len(soils_gdf) == 0:
            skipped.append((full_fips, statefips, cntyfips, f"{state_abbv}: no soil data in bbox"))
            continue

        spatial_gdf = spatial_gdf.to_crs(soils_gdf.crs)
        spatial_gdf["geometry"] = spatial_gdf["geometry"].buffer(0)
        soils_gdf.columns = soils_gdf.columns.str.lower()
        soils_gdf = soils_gdf.explode(index_parts=True).reset_index(drop=True)

        try:
            soils_gdf = soils_gdf.clip(spatial_gdf)
        except Exception as e:
            skipped.append((full_fips, statefips, cntyfips, f"{state_abbv} clip error: {e}"))
            continue

        if len(soils_gdf) == 0:
            skipped.append((full_fips, statefips, cntyfips, f"{state_abbv}: empty after clip"))
            continue

        soils_gdf["mukey"] = soils_gdf["mukey"].astype(int)
        soils_gdf["geometry"] = soils_gdf["geometry"].buffer(0)
        soils_gdf["area_m2"] = soils_gdf["geometry"].to_crs(epsg=5070).area

        dominant_mukey = soils_gdf.groupby("mukey")["area_m2"].sum().idxmax()
        dominant_mukeys[i] = dominant_mukey

    if skipped:
        skipped_df = pd.DataFrame(skipped, columns=['full_fips', 'STATEFIPS', 'CNTYFIPS', 'reason'])
        print(f"\nSkipped {len(skipped_df)} counties:")
        print(skipped_df.groupby(['STATEFIPS', 'reason']).size().to_string())
    else:
        skipped_df = pd.DataFrame(columns=['full_fips', 'STATEFIPS', 'CNTYFIPS', 'reason'])

    df = df.copy()
    df["dominant_mukey"] = pd.Series(dominant_mukeys)
    return df, skipped_df


# ── 1. Load only Midwest rows via predicate pushdown ──────────────────────────
midwest_FIPS = [17, 18, 26, 39, 55, 19, 20, 27, 29, 31, 38, 46]
MIDWEST_FIPS_STR = [str(f).zfill(2) for f in midwest_FIPS]

csb_midwest = gpd.read_parquet(
    CSB_PATH,
    filters=[("STATEFIPS", "in", MIDWEST_FIPS_STR)],
)
snap1 = county_snapshot(csb_midwest, "STEP 1 — After load")
fips1 = set(zip(csb_midwest['STATEFIPS'], csb_midwest['CNTYFIPS']))
print('step 1 done')
# ── 2. County-level consecutive-crop filter ───────────────────────────────────
CDL_COLS = ['CDL2017', 'CDL2018', 'CDL2019', 'CDL2020',
            'CDL2021', 'CDL2022', 'CDL2023', 'CDL2024']

cdl = csb_midwest[CDL_COLS].to_numpy()
in_range = (cdl == 1) | (cdl == 5)

csb_midwest = csb_midwest.copy()
csb_midwest['_corn_soy_count'] = in_range.sum(axis=1)

county_max = (
    csb_midwest
    .groupby(['STATEFIPS', 'CNTYFIPS'])['_corn_soy_count']
    .max()
    .reset_index()
    .rename(columns={'_corn_soy_count': '_county_max'})
)
# ── DIAGNOSTIC: show distribution of max corn/soy years per county ────────────
print("\n── County max corn/soy-year distribution (before ≥4 cutoff) ──")
print(county_max['_county_max'].value_counts().sort_index().to_string())
print(f"Counties that would be DROPPED (max < 4): {(county_max['_county_max'] < 4).sum()}")
dropped_counties = county_max[county_max['_county_max'] < 4].copy()
if not dropped_counties.empty:
    print("\nDropped counties detail:")
    print(dropped_counties.to_string(index=False))
    
# Keep counties where at least one polygon has ≥4 corn/soy years
qualifying_counties = county_max[county_max['_county_max'] >= 4][['STATEFIPS', 'CNTYFIPS']]

# Filter: keep all polygons belonging to qualifying counties
csb_filtered = csb_midwest.merge(qualifying_counties, on=['STATEFIPS', 'CNTYFIPS'], how='inner').copy()
csb_filtered.drop(columns=['_corn_soy_count'], inplace=True)

snap2 = county_snapshot(csb_filtered, "STEP 2 — After crop filter")
fips2 = set(zip(csb_filtered['STATEFIPS'], csb_filtered['CNTYFIPS']))


lost_at_2 = fips1 - fips2
if lost_at_2:
    lost_df = pd.DataFrame(sorted(lost_at_2), columns=['STATEFIPS', 'CNTYFIPS'])
    print(f"\nCounties removed at STEP 2 ({len(lost_df)}):")
    print(lost_df.to_string(index=False))

del csb_midwest, cdl, in_range, county_max
gc.collect()
print('step 2 done')

# ── 3. Drop unneeded columns ──────────────────────────────────────────────────
cols_to_drop = CDL_COLS + [
    'CSBID', 'CSBYEARS', 'STATEASD', 'ASD',
    'INSIDE_X', 'INSIDE_Y', 'Shape_Length', 'Shape_Area', 'corn_soy_years'
]
csb_filtered.drop(columns=[c for c in cols_to_drop if c in csb_filtered.columns],
                  inplace=True)

snap3 = county_snapshot(csb_filtered, "STEP 3 — After column drop")
fips3 = set(zip(csb_filtered['STATEFIPS'], csb_filtered['CNTYFIPS']))
lost_at_3 = fips2 - fips3
if lost_at_3:
    print(f"\n⚠ Counties lost at STEP 3 (unexpected!): {lost_at_3}")
else:
    print("\n✓ No counties lost at STEP 3")
print('step 3 done')

# ── 4. Dissolve to one geometry per county ────────────────────────────────────
csb_counties = (
    csb_filtered
    .dissolve(by=['STATEFIPS', 'CNTYFIPS'])
    .reset_index()[['STATEFIPS', 'CNTYFIPS', 'geometry']]
)

snap4 = county_snapshot(csb_counties, "STEP 4 — After dissolve")
fips4 = set(zip(csb_counties['STATEFIPS'], csb_counties['CNTYFIPS']))
lost_at_4 = fips3 - fips4
if lost_at_4:
    lost_df4 = pd.DataFrame(sorted(lost_at_4), columns=['STATEFIPS', 'CNTYFIPS'])
    print(f"\n⚠ Counties lost at STEP 4 dissolve ({len(lost_df4)}):")
    print(lost_df4.to_string(index=False))
else:
    print("\n✓ No counties lost at STEP 4")

del csb_filtered
gc.collect()
print(csb_counties.shape[0], "counties after dissolve")
print('step 4 done')
# ── 5. Centroids for state identification ─────────────────────────────────────
csb_counties = csb_counties[['STATEFIPS', 'CNTYFIPS', 'geometry']].to_crs(epsg=4326)
centroids = csb_counties.geometry.to_crs(epsg=5070).centroid.to_crs(epsg=4326)
csb_counties['lon'] = centroids.x
csb_counties['lat'] = centroids.y
# ── 6. Dominant mukey per county ──────────────────────────────────────────────
result, skipped_df = get_dominant_mukey(
    df=csb_counties,
    lat_col='lat',
    lon_col='lon',
    geom_col='geometry',
)
print('step 6 done')
# ── 7. Save ───────────────────────────────────────────────────────────────────
result.to_parquet(
    '/home/ramir713/repos/N20Study/SoulfeatureExtraction/MW_dominant_mukey.parquet'
)
skipped_df.to_csv(
    '/home/ramir713/repos/N20Study/SoulfeatureExtraction/csb_MW_dominant_mukey_skipped.csv',
    index=False
)
print(' done')