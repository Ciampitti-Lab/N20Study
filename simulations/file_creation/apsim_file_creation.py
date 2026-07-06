import apsimxpy
import geopandas as gpd
import sys
from pathlib import Path
import json
import numpy as np
import shutil
import pandas as pd
import os
import yaml
sys.path.append(str(Path(__file__).resolve().parent.parent))
 
# Setting configuration
def load_config():
    config_path = Path(__file__).resolve().parent / "config.yaml"
    with open(config_path) as f:
        return yaml.safe_load(f)

config = load_config()

# Access values cleanly
standards_folder = config['paths']['apsimx_standards']
output_folder    = config['paths']['simulation_output']
weather_folder   = config['paths']['weather_folder']
soils_csv        = config['paths']['soils_csv']

n_start = config['params']['nitrogen_rates']['start']   # 0
n_stop  = config['params']['nitrogen_rates']['stop']    # 320
n_step  = config['params']['nitrogen_rates']['step'] 
 
# fields=gpd.read_file(config['data']['_3AgroDataExtractionData']['calibration_sample_file'])
# region_group=config['region_group'][config['selected_region']]
# years=config['params']['simulated_year']
nitrogen = np.arange(
    config['params']['nitrogen_rates']['start'],
    config['params']['nitrogen_rates']['stop'] + config['params']['nitrogen_rates']['step'],
    config['params']['nitrogen_rates']['step']
)
 
soils=pd.read_csv(soils_csv)
cols = ['SAND', 'CLAY', 'SILT', 'BD']
soils = soils[~(soils[cols].fillna(0) == 0).all(axis=1)] #Fix the columns
 
 
# available_regions = sorted(fields["region"].dropna().unique())
# print("Available regions:", available_regions)
# region = 'SW' #input('Select region (or type "all"): ')
 
# if region.lower() == "all":
#     sample_fields = fields
# elif region in available_regions:
#     sample_fields = fields[fields["region"] == region]
# else:
#     print("Invalid region. Available options:", available_regions)
#     sample_fields = fields
 
 
for id,row in sample_fields.iterrows():
    print(row['id_cell'])
    apsim_file = f"CornSoybean_{row['region']}"
    
    params_path = region_group['region_params'][row['region']]
    with open(params_path, "r") as f:
        params = json.load(f)
    soil_params=params['soil_parameters']
    
    if row['id_within_cell']%2==0:
        for year in list(range(years['initial'],years['final']+1,2)):
            
            init_obg=apsimxpy.Initialize(apsim_folder_input=region_group['main_path'],apsim_file_input= apsim_file)
 
            clock1=apsimxpy.Clock(init_obj=init_obg)
 
            clock1.set_StartDate((1,1,year))
            clock1.set_EndDate((31,12,year))
            
            met=apsimxpy.Weather(init_obg)
            soil1=apsimxpy.field.Soil(init_obg)
            fert=apsimxpy.field.management.Fertilize(init_obg)
            mng1=apsimxpy.field.management.Management(init_obg)
            til1=apsimxpy.field.management.Tillage(init_obg)
            nappa1=apsimxpy.field.management.Nappa(init_obg)
            
            # Setting the weather
            weather_name=f"w_id_{row['id_cell']}_{row['id_within_cell']}"
            met.set_weather(weather_name)
            
            # Setting soil
            soil=soils[(soils['id_cell']==row['id_cell']) & (soils['id_within_cell']==row['id_within_cell'])]
            if soil.empty:
                print(soil)
                continue
            
            soil1.set_soil_saxton(soil,soil_params)
            
            mng1.set_start_sowing(row['apsim_start_date'])
            mng1.set_end_sowing(row['apsim_end_date'])
            til1.set_tillage_date(row['apsim_tillage_date'])
            print(mng1.get_start_sowing())
            print(mng1.get_end_sowing())
            
            for n_rate in nitrogen:
                fert.set_fert_sowing(n_rate)
                # Creating a file for each field
                shutil.copy(Path(region_group['main_path']) / f"{apsim_file}.apsimx",
                            Path(config['data']['_4RunSimulationsData']['apsim_files_folder'])/f"{apsim_file}_{row['id_cell']}_{row['id_within_cell']}_N{n_rate}_Y{year}.apsimx")
 
    else:
        for year in list(range(years['initial']+1,years['final']+1,2)):
            init_obg=apsimxpy.Initialize(apsim_folder_input=region_group['main_path'],apsim_file_input= apsim_file)
 
            clock1=apsimxpy.Clock(init_obj=init_obg)
 
            clock1.set_StartDate((1,1,year))
            clock1.set_EndDate((31,12,year))
            
            met=apsimxpy.Weather(init_obg)
            soil1=apsimxpy.field.Soil(init_obg)
            fert=apsimxpy.field.management.Fertilize(init_obg)
            mng1=apsimxpy.field.management.Management(init_obg)
            til1=apsimxpy.field.management.Tillage(init_obg)
            nappa1=apsimxpy.field.management.Nappa(init_obg)
            
            # Setting the weather
            weather_name=f"w_id_{row['id_cell']}_{row['id_within_cell']}"
            met.set_weather(weather_name)
            
            # Setting soil
            soil=soils[(soils['id_cell']==row['id_cell']) & (soils['id_within_cell']==row['id_within_cell'])]
            if soil.empty:
                continue
            soil1.set_soil_saxton(soil,soil_params)
            
            mng1.set_start_sowing(row['apsim_start_date'])
            mng1.set_end_sowing(row['apsim_end_date'])
            til1.set_tillage_date(row['apsim_tillage_date'])
            print(mng1.get_start_sowing())
            print(mng1.get_end_sowing())
            
            for n_rate in nitrogen:
                fert.set_fert_sowing(n_rate)
                # Creating a file for each field
                shutil.copy(Path(region_group['main_path']) / f"{apsim_file}.apsimx",
                            Path(config['data']['_4RunSimulationsData']['apsim_files_folder'])/f"{apsim_file}_{row['id_cell']}_{row['id_within_cell']}_N{n_rate}_Y{year}.apsimx")
 
 
 
 