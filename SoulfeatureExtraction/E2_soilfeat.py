import os
import gc
import sys
import time
import argparse
import subprocess
import traceback

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

sys.path.append("/home/ramir713/repos/")
from dagtools.dagtools import config

CSB_PATH = os.path.join(
    config.SHARED_DIR,
    "NationalCSB_2017-2024_rev23",
    "NationalCSB_2017-2024_rev23",
    "csb_preprocessed.parquet",
)

GSSURGO_DIR = os.path.join(config.SHARED_DIR, "features", "gSSURGO", "processed")
OUT_DIR = "/home/ramir713/repos/N20Study/SoulfeatureExtraction/by_state"
LOG_DIR = os.path.join(OUT_DIR, "logs")
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

CDL_COLS = [f"CDL{y}" for y in range(2017, 2025)]
COLS_TO_DROP = CDL_COLS + [
    "CSBID", "CSBYEARS", "STATEASD", "ASD",
    "INSIDE_X", "INSIDE_Y", "Shape_Length", "Shape_Area", "corn_soy_years",
]

# Map FIPS -> state abbreviation, since we already know this and don't need
# get_state_from_coords inside the per-row loop anymore.
FIPS_TO_ABBV = {
    "17": "il", "18": "in", "26": "mi", "39": "oh", "55": "wi",
    "19": "ia", "20": "ks", "27": "mn", "29": "mo", "31": "ne",
    "38": "nd", "46": "sd",
}


def get_dominant_mukey_for_state(df, state_abbv, log, lat_col="lat", lon_col="lon", geom_col="geometry"):
    """
    Same logic as before, but scoped to a single state so the .gpkg
    for that state is opened/queried in a tight loop without redundant
    lookups, and nothing from other states is held in memory.
    """
    dominant_mukeys = {}
    skipped = []

    file_name = f"{GSSURGO_DIR}/gssurgo_map_{state_abbv}.gpkg"
    total = len(df)

    for n, (i, row) in enumerate(df.iterrows(), start=1):
        if n == 1 or n % 10 == 0 or n == total:
            log(f"mukey lookup: county {n}/{total}")

        statefips = row["STATEFIPS"]
        cntyfips = row["CNTYFIPS"]
        full_fips = f"{statefips}{cntyfips}"

        if geom_col:
            geometry = row[geom_col]
        else:
            lat, lon = row[lat_col], row[lon_col]
            geometry = Point(lon, lat).buffer(1000 / 111320)

        geometry = geometry.buffer(0)
        spatial_gdf = gpd.GeoDataFrame({"geometry": [geometry]}, crs="EPSG:4326")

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

        # free per-row intermediates aggressively
        del soils_gdf, spatial_gdf

    skipped_df = pd.DataFrame(skipped, columns=["full_fips", "STATEFIPS", "CNTYFIPS", "reason"])
    df = df.copy()
    df["dominant_mukey"] = pd.Series(dominant_mukeys)
    return df, skipped_df


def process_state(fips):
    """
    Full pipeline (load -> crop filter -> dissolve -> mukey lookup -> save)
    for ONE state. Meant to run as its own OS process (see __main__ below),
    so an OOM kill here can't take down any other state's run.
    """
    state_abbv = FIPS_TO_ABBV[fips]

    def log(msg):
        print(f"[{state_abbv}] {msg}", flush=True)

    out_parquet = os.path.join(OUT_DIR, f"MW_dominant_mukey_{state_abbv}.parquet")
    out_skipped = os.path.join(OUT_DIR, f"MW_dominant_mukey_skipped_{state_abbv}.csv")

    if os.path.exists(out_parquet):
        log("already done, skipping")
        return

    log("starting")

    # 1. Load only this state via predicate pushdown
    log("loading parquet...")
    csb = gpd.read_parquet(CSB_PATH, filters=[("STATEFIPS", "=", fips)])
    log(f"loaded {len(csb)} rows")

    # 2. County-level consecutive-crop filter
    cdl = csb[CDL_COLS].to_numpy()
    in_range = (cdl == 1) | (cdl == 5)
    csb = csb.copy()
    csb["_corn_soy_count"] = in_range.sum(axis=1)
    del cdl, in_range

    county_max = (
        csb.groupby(["STATEFIPS", "CNTYFIPS"])["_corn_soy_count"]
        .max()
        .reset_index()
        .rename(columns={"_corn_soy_count": "_county_max"})
    )
    qualifying = county_max[county_max["_county_max"] >= 4][["STATEFIPS", "CNTYFIPS"]]
    n_dropped = (county_max["_county_max"] < 4).sum()
    log(f"counties dropped by crop filter: {n_dropped}")

    csb = csb.merge(qualifying, on=["STATEFIPS", "CNTYFIPS"], how="inner").copy()
    csb.drop(columns=["_corn_soy_count"], inplace=True)
    del county_max, qualifying
    gc.collect()

    # 3. Drop unneeded columns
    csb.drop(columns=[c for c in COLS_TO_DROP if c in csb.columns], inplace=True)

    # 4. Dissolve to one geometry per county
    log("dissolving...")
    csb_counties = (
        csb.dissolve(by=["STATEFIPS", "CNTYFIPS"])
        .reset_index()[["STATEFIPS", "CNTYFIPS", "geometry"]]
    )
    del csb
    gc.collect()
    log(f"{len(csb_counties)} counties after dissolve")

    # 5. Centroids
    csb_counties = csb_counties.to_crs(epsg=4326)
    centroids = csb_counties.geometry.to_crs(epsg=5070).centroid.to_crs(epsg=4326)
    csb_counties["lon"] = centroids.x
    csb_counties["lat"] = centroids.y
    del centroids

    # 6. Dominant mukey, scoped to this state's gpkg only
    result, skipped_df = get_dominant_mukey_for_state(csb_counties, state_abbv, log)
    del csb_counties
    gc.collect()

    # 7. Save per-state outputs immediately
    result.to_parquet(out_parquet)
    skipped_df.to_csv(out_skipped, index=False)
    log(f"done, {len(skipped_df)} skipped")


def combine_outputs():
    parts = []
    for fips, abbv in FIPS_TO_ABBV.items():
        p = os.path.join(OUT_DIR, f"MW_dominant_mukey_{abbv}.parquet")
        if os.path.exists(p):
            parts.append(gpd.read_parquet(p))
        else:
            print(f"[combine] WARNING: missing output for {abbv}, skipping in combined file")
    if parts:
        combined = pd.concat(parts, ignore_index=True)
        combined.to_parquet(
            "/home/ramir713/repos/N20Study/SoulfeatureExtraction/MW_dominant_mukey.parquet"
        )
        print(f"[combine] wrote {len(combined)} rows to final parquet", flush=True)


def orchestrate(max_workers):
    """
    Launches one subprocess per state (this same script with --state FIPS),
    capping concurrency at max_workers. Each state is a fully separate OS
    process: if one gets OOM-killed, the others are unaffected, and you get
    live output streamed straight to its own log file (tail -f it to watch
    progress).
    """
    fips_list = list(FIPS_TO_ABBV.keys())
    script_path = os.path.abspath(__file__)

    running = {}  # fips -> (Popen, log file handle)
    pending = list(fips_list)
    completed, failed = [], []

    print(f"[orchestrator] {len(pending)} states queued, max_workers={max_workers}", flush=True)

    while pending or running:
        # launch new workers up to the cap
        while pending and len(running) < max_workers:
            fips = pending.pop(0)
            abbv = FIPS_TO_ABBV[fips]
            log_path = os.path.join(LOG_DIR, f"{abbv}.log")
            log_f = open(log_path, "w")
            proc = subprocess.Popen(
                [sys.executable, script_path, "--state", fips],
                stdout=log_f,
                stderr=subprocess.STDOUT,
            )
            running[fips] = (proc, log_f)
            print(f"[orchestrator] launched {abbv} (pid={proc.pid}), logging to {log_path}", flush=True)

        # poll running workers
        for fips in list(running.keys()):
            proc, log_f = running[fips]
            ret = proc.poll()
            if ret is not None:
                abbv = FIPS_TO_ABBV[fips]
                log_f.close()
                if ret == 0:
                    print(f"[orchestrator] {abbv} finished OK", flush=True)
                    completed.append(fips)
                else:
                    print(
                        f"[orchestrator] {abbv} FAILED (exit code {ret}, likely OOM-killed "
                        f"if it just stopped abruptly) — see {os.path.join(LOG_DIR, abbv + '.log')}",
                        flush=True,
                    )
                    failed.append(fips)
                del running[fips]

        time.sleep(5)

    print(f"[orchestrator] all done. completed={len(completed)} failed={len(failed)}", flush=True)
    if failed:
        print(f"[orchestrator] failed states: {[FIPS_TO_ABBV[f] for f in failed]}", flush=True)
        print("[orchestrator] consider lowering max_workers (memory pressure) and rerunning "
              "just for these states (already-completed states are skipped automatically).", flush=True)

    combine_outputs()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", help="Run a single state by FIPS code (used internally by the orchestrator)")
    parser.add_argument("--max-workers", type=int, default=int(os.environ.get("E2_MAX_WORKERS", 3)),
                         help="Max concurrent state subprocesses when orchestrating")
    args = parser.parse_args()

    if args.state:
        try:
            process_state(args.state)
        except Exception:
            print(f"[{FIPS_TO_ABBV.get(args.state, args.state)}] FAILED:\n{traceback.format_exc()}", flush=True)
            sys.exit(1)
    else:
        orchestrate(args.max_workers)