from apsimxpy.field.soil.ssurgo import sdapoly, sdaprop
from apsimxpy.field.soil.ssurgo import soil_extraction as se
from apsimxpy.field.soil.ssurgo import saxton as sax
from apsimxpy.field.soil.ssurgo import soil_apsim as sa
import pandas as pd
import numpy as np
from concurrent.futures import ProcessPoolExecutor, as_completed

# ── Load data ──────────────────────────────────────────────────────────────────
dominant_soil_df = pd.read_csv(
    '/depot/ciampitti/data/N2oStudyData/soil/dominant_mukey_clean.csv'
)

# ── Worker function ────────────────────────────────────────────────────────────
def worker_function(chunk: pd.DataFrame) -> list[pd.DataFrame]:
    results = []
    FIPS_processed = []
    skipped = []
    for _, row in chunk.iterrows():
        fips = row['County FIPS code']
        mukey = int(row['mukey'])
        props = se.get_soil_props(dominant_soil_df, mukey)
        if props.empty:
            skipped.append((mukey, fips, 'no_props'))
            continue
        apsim_df = sa.soil_apsim(props)
        if apsim_df is not None:
            apsim_df['County FIPS code'] = fips
            results.append(apsim_df)
            FIPS_processed.append(fips)
        else:
            skipped.append((mukey, fips, 'apsim_failed'))
    return results, skipped, FIPS_processed


# ── Split into chunks (keeping DataFrame structure) ─────────────────────────
n = len(dominant_soil_df)
chunk_size = n // 16
chunks = [
    dominant_soil_df.iloc[i * chunk_size : (i + 1) * chunk_size] if i < 15
    else dominant_soil_df.iloc[i * chunk_size :]   # last chunk gets the remainder
    for i in range(16)
]
# ── Parallel execution ─────────────────────────────────────────────────────────
soils_list: list[pd.DataFrame] = []
skipped_all: list[tuple] = []
FIPS_processed: list[str] = []
with ProcessPoolExecutor(max_workers=16) as executor:
    futures = {executor.submit(worker_function, chunk): i for i, chunk in enumerate(chunks)}

    for future in as_completed(futures):
        chunk_idx = futures[future]
        try:
            chunk_results, chunk_skipped, chunk_FIPS_processed = future.result()
            soils_list.extend(chunk_results)
            skipped_all.extend(chunk_skipped)
            FIPS_processed.extend(chunk_FIPS_processed)
            print(f"[INFO] Chunk {chunk_idx} done — {len(chunk_results)} soils collected.")
        except Exception as e:
            print(f"[ERROR] Chunk {chunk_idx} crashed: {e}")
soils_df = pd.concat(soils_list, ignore_index=True)            

new_layers = [
    (0,50),(50,100),
    (100,150),(150,200),(200,400),
    (400,600),(600,800),(800,1000),
    (1000,1500),(1500,2000)
]
 
weighted_vars = [
    'SAND','CLAY','SILT','BD','KSAT','SAT','DUL','LL','AirDry',
    'PO','SWCON','CONA','DiffusConst','XF_maize','KL_maize',
    'e','PH','CO','CEC','SW'
]
 
copy_vars = ['RootCN','RootWt','County FIPS code']
 
def weighted_layer(df, ztop, zbot):
    out = {}
    for var in weighted_vars:
        num, den = 0.0, 0.0
        for _, r in df.iterrows():
            overlap = max(0, min(zbot, r.BOT_LAYER) - max(ztop, r.TOP_LAYER))
            if overlap > 0:
                num += overlap * r[var]
                den += overlap
        out[var] = num / den if den > 0 else None
    return out
 
rows = []
 
for _, df_cell in soils_df.groupby('County FIPS code'):
 
    df_cell = df_cell.sort_values('TOP_LAYER')
 
    for ztop, zbot in new_layers:
        row = weighted_layer(df_cell, ztop, zbot)
 
        row['TOP_LAYER'] = ztop
        row['BOT_LAYER'] = zbot
        row['THICK'] = zbot - ztop
 
        for v in copy_vars:
            row[v] = df_cell[v].iloc[0]
 
        rows.append(row)
 
new_profile = pd.DataFrame(rows)
 
new_profile.to_csv('/depot/ciampitti/data/N2oStudyData/soil/soils.csv', index=False)
 
print('Variables extracted successful!!! step 3/4')
 
           
skipped_df = pd.DataFrame(skipped_all, columns=['mukey', 'fips', 'reason'])
print(f"Skipped: {len(skipped_all)} mukeys — saved to skipped_mukeys.csv")       
soils_list 
soils_df = pd.concat(soils_list, ignore_index=True)
print(soils_df.head())
soils_df.to_csv('/home/ramir713/repos/N20Study/SoulfeatureExtraction/soil_apsim.csv', index=False)
# print(f"Done — {len(soils_list)} soil DataFrames total.")
        