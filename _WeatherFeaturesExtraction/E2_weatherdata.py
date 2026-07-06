import sys
from pathlib import Path
import pandas as pd
# Setting configuration
sys.path.append(str(Path(__file__).resolve().parents[1] / "src"))
from config import load_config
config = load_config()
# sys.path.append("/home/ramir713/repos/")
import apsimxpy
mainpath=config['paths']['weather']
defaultfile=config['paths']['default_file']
init_obg=apsimxpy.Initialize(apsim_folder_input=mainpath,apsim_file_input=defaultfile)
 

# Set dates to extract weather variables
clock1=apsimxpy.Clock(init_obj=init_obg)
clock1.set_StartDate((1,1,1980))
clock1.set_EndDate((31,12,2025))
 
met=apsimxpy.Weather(init_obg)
# Extraction of weather variables
counties = pd.read_csv("/home/ramir713/repos/N20Study/_WeatherFeaturesExtraction/midwest_counties.csv")
for _, row in counties.iterrows():
    lat = row['latitude']
    long = row['longitude']
    filename = f"{row['state_abbv']}_{row['name']}"
    print(filename)
    met.get_weather((round(long,7), round(lat,7)), clock1, filename)