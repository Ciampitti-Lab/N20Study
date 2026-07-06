import geopandas as gpd
import pandas as pd
import shapely
import numpy as np
import contextlib
import glob
import os
import shutil
import apsimxpy
from apsimxpy.field.soil.ssurgo import sdapoly, sdaprop
from apsimxpy.field.soil.ssurgo import soil_extraction as se
from apsimxpy.field.soil.ssurgo import saxton as sax
from apsimxpy.field.soil.ssurgo import soil_apsim as sa
from concurrent.futures import ProcessPoolExecutor, as_completed
import sys
from pathlib import Path
import json
 
# Setting configuration
sys.path.append(str(Path(__file__).resolve().parents[2] / "src"))
from config import load_config
config = load_config()
region_group=config['region_group'][config['selected_region']]
 
years=config['params']['simulated_year']
soil_path=config['data']['_4RunSimulationsData']['soil_files_folder']
weather_path=config['data']['_4RunSimulationsData']['weather_files_folder']
 
if os.path.exists(soil_path) and os.path.isdir(soil_path):
    shutil.rmtree(soil_path)
    print(f"Folder soil deleted")
os.makedirs(soil_path)
print(f"Folder soil created")
 
if os.path.exists(weather_path) and os.path.isdir(weather_path):
    shutil.rmtree(weather_path)
    print(f"Folder weather deleted")
os.makedirs(weather_path)
print(f"Folder weather created")
 
# Importing fields and counties
counties = gpd.read_file(config['data']['_AdditionalData']['counties_data'])
counties = counties[['name','geometry']]
counties.columns=['countyname','geometry']
 
# Importing fields
fields=gpd.read_file(config['data']['_2GridSamplingData']['final_sample_file'])
fields=fields[['id_cell','id_within_cell','geometry']]
fields['id_cell'].value_counts().value_counts()
 
region_path=region_group['region_per_county']
with open(region_path, "r") as f:
    region_map = json.load(f)
    
counties["region"] = counties["countyname"].map(region_map).fillna("Other/SandNI")
counties=counties[["region","countyname","geometry"]]
 
fields = fields.to_crs(counties.crs)
 
region_fields = gpd.sjoin(fields, counties, how='inner', predicate='intersects')
 
region_fields_sample = (
    region_fields.groupby(config['params']['calibration_sample']['sample_per'], group_keys=False)
       .apply(lambda x: x.sample(n=min(len(x), config['params']['calibration_sample']['sample_number']),
                                 random_state=config['params']['calibration_sample']['seed']))
)
# region_fields_sample=region_fields_sample[region_fields_sample['id_cell']==718]
region_fields_sample.reset_index(drop=True, inplace=True)
 
region_fields_sample.sort_values(by='id_cell',axis=0,inplace=True)
 
#  Getting atitude and longitude
 
region_fields_sample = region_fields_sample.to_crs(epsg=32616)
 
accurate_centroids = region_fields_sample.centroid
centroids_geographic = accurate_centroids.to_crs(epsg=4326)
 
region_fields_sample['long'] = round(centroids_geographic.x, 7)
region_fields_sample['lat'] = round(centroids_geographic.y, 7)
 
# Reading plant dates
plantdate = gpd.read_file(config['data']['_AdditionalData']['sowing_data'])
plantdate_ind=plantdate[plantdate['state']=='IN'][['county','Year','doy_10','doy_90']]
 
# Selcting starting and ending planting dates
plantdate_ind['doy_10']=pd.to_numeric(plantdate_ind['doy_10'])
plantdate_ind['doy_90']=pd.to_numeric(plantdate_ind['doy_90'])
plantdate_ind['Year']=pd.to_numeric(plantdate_ind['Year'])
 
# Grouping date by county
avg_planting = plantdate_ind.groupby('county')[['doy_10','doy_90','Year']].mean().reset_index()
 
avg_planting.rename(columns={'doy_10': 'avg_doy_10','doy_90': 'avg_doy_90','Year':'year'}, inplace=True)
avg_planting['avg_doy_10']=avg_planting['avg_doy_10'].astype('int')
avg_planting['avg_doy_90']=avg_planting['avg_doy_90'].astype('int')
avg_planting['tillage_date'] = avg_planting['avg_doy_10'] - 8
avg_planting['avg_year']=avg_planting['year'].astype('int')
 
 
# Changing date format (%Y-%j)
avg_planting['startdate']= pd.to_datetime(avg_planting['avg_year'].astype(str) + '-' +
                       avg_planting['avg_doy_10'].astype(str), format='%Y-%j')
avg_planting['enddate']= pd.to_datetime(avg_planting['avg_year'].astype(str) + '-' +
                       avg_planting['avg_doy_90'].astype(str), format='%Y-%j')
avg_planting['tillage_date']= pd.to_datetime(avg_planting['avg_year'].astype(str) + '-' +
                       avg_planting['tillage_date'].astype(str), format='%Y-%j')
 
 
start_dates=avg_planting['startdate']
end_dates=avg_planting['enddate']
tillage_date=avg_planting['tillage_date']
 
 
# Apsim planting dates format
formatted_start_date = start_dates.dt.strftime("%d-%b").str.lower()
formatted_end_date =  end_dates.dt.strftime("%d-%b").str.lower()
formatted_tillage_date =  tillage_date.dt.strftime("%d-%b").str.lower()
 
avg_planting['apsim_start_date'] = formatted_start_date
avg_planting['apsim_end_date'] = formatted_end_date
avg_planting['apsim_tillage_date'] = formatted_tillage_date
 
# Changing names of some counties
avg_planting['county'].replace({'St. Joseph County':'St Joseph County',
                                'DeKalb County':'Dekalb County',
                                'LaGrange County':'Lagrange County',
                                'LaPorte County':'Laporte County'},inplace=True)
 
 
region_fields_sample=pd.merge(region_fields_sample,avg_planting[['county','apsim_start_date','apsim_end_date','apsim_tillage_date','avg_doy_10','avg_doy_90','avg_year']],left_on='countyname',right_on='county',how='left').drop(columns=['index_right','county'])
 
region_fields_sample.to_file(config['data']['_3AgroDataExtractionData']['calibration_sample_file'], driver="GeoJSON")