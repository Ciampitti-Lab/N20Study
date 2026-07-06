import sys
sys.path.append("/home/ramir713/repos/")
import dagtools.dagtools.boundaries.boundaries as bd
import geopandas as gpd
import matplotlib.pyplot as plt
import pandas as pd

states = bd.get_us_states(coterminous=True)
counties = bd.get_us_counties(coterminous=True)
midwest = states.loc[
    states["name"].isin(
        [
            "Illinois",
            "Indiana",
            "Iowa",
            "Kansas",
            "Michigan",
            "Minnesota",
            "Missouri",
            "Nebraska",
            "North Dakota",
            "Ohio",
            "South Dakota",
            "Wisconsin",
        ]
    )
]

frames = []
for _, state in midwest.iterrows():
    geometry = state["geometry"]
    state_counties = counties.loc[counties.within(geometry)].copy()
    state_counties["state_abbv"] = state["name_abbv"]
    frames.append(state_counties)

all_counties = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True))
if all_counties.crs is None:
    all_counties.set_crs(counties.crs, inplace=True)

projected = all_counties.to_crs("EPSG:5070")
centroids = projected.geometry.centroid.to_crs(all_counties.crs)
all_counties["latitude"] = centroids.y
all_counties["longitude"] = centroids.x


all_counties.drop(columns=["geometry","geoid"]).to_csv(
    "/home/ramir713/repos/N20Study/_WeatherFeaturesExtraction/midwest_counties.csv",
    index=False,
)
    
