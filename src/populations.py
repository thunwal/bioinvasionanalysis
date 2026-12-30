from datetime import datetime as dt
import numpy as np
import pandas as pd
import geopandas as gpd
from rasterio.transform import rowcol
from shapely.geometry import MultiLineString, LineString


def get_endpoints(geom):
    """
    Extracts the start and end point of a LineString or MultiLineString.
    """
    if isinstance(geom, LineString):
        return [geom.coords[0], geom.coords[-1]]
    elif isinstance(geom, MultiLineString):
        return [line.coords[0] for line in geom.geoms] + [line.coords[-1] for line in geom.geoms]


def group_paths(lines):
    """
    Assigns an ID to each group of MultiLineStrings which share start and/or end points.
    """
    # Work with dataframe copy to avoid warning from GeoPandas
    gdf = lines.copy()

    # Adds start and endpoint to the dataframe
    gdf['endpoints'] = gdf.geometry.apply(get_endpoints)

    # Initialize column for storing the group ID
    gdf['group_id'] = None

    # Iteratively check each feature's connectivity and tag it with group ID
    group_id = 0

    while gdf['group_id'].isnull().any():
        # Start with the first untagged feature
        untagged = gdf[gdf['group_id'].isnull()]
        first_untagged_idx = untagged.index[0]
        current_endpoints = set(untagged.at[first_untagged_idx, 'endpoints'])

        connected = {first_untagged_idx}
        more_to_check = True

        while more_to_check:
            more_to_check = False
            for idx, row in untagged.iterrows():
                if idx not in connected:
                    # Check if any endpoint matches
                    if any(pt in current_endpoints for pt in row['endpoints']):
                        connected.add(idx)
                        current_endpoints.update(row['endpoints'])
                        more_to_check = True

        # Assign the group ID to all connected features
        gdf.loc[list(connected), 'group_id'] = group_id
        group_id += 1

    # Cleanup before returning
    gdf = gdf.drop(columns=['endpoints'])
    gdf['group_id'] = gdf['group_id'].astype('string')   # group_id becomes dtype object somehow. Set as string (must be nullable)
    return gdf


def statistics(in_gpkg, in_paths):
    """
    Returns the upper outlier fence (Q3 + 1.5 x IQR) for accumulated cost as a quantile and an absolute value.
    """
    gdf = gpd.read_file(in_gpkg, layer=in_paths)

    # Calculate Q1 and Q3
    q1 = np.quantile(gdf['accumulated_cost'], 0.25)
    q3 = np.quantile(gdf['accumulated_cost'], 0.75)

    # Define the upper outlier fence
    iqr = q3 - q1
    upper_bound = q3 + 1.5 * iqr

    # Find rank of the outlier fence
    upper_bound_quantile = (gdf['accumulated_cost'] < upper_bound).mean()

    # Generate steps for sensitivity testing (100 evenly spaced values)
    min_cost = gdf['accumulated_cost'].min()
    max_cost = gdf['accumulated_cost'].max()
    #acc_cost_test_steps = np.linspace(min_cost, max_cost, 1000)
    acc_cost_test_steps = np.arange(0.00, max_cost + 0.01, 0.01)

    print(f"[{dt.now().strftime('%H:%M:%S')}] Upper outlier fence (Q3 + 1.5 x IQR) for accumulated cost is {round(upper_bound,3)} (Q{round(upper_bound_quantile,3)}).")

    return upper_bound_quantile, upper_bound, acc_cost_test_steps


def group_paths_save(in_out_gpkg, in_paths, out_paths, threshold, threshold_is_absolute=False):
    """
    Assigns paths to populations. This is done by ignoring paths with an accumulated cost higher than
    the input quantile parameter and checking the connectivity of the remaining paths.
    """
    paths = gpd.read_file(in_out_gpkg, layer=in_paths)

    if threshold_is_absolute:
        # Treat input value as absolute value
        threshold_as_cost = threshold
        # Calculate what quantile this represents (percentage of values below the threshold)
        values_below_threshold = pd.Series(paths['accumulated_cost'] < threshold_as_cost).sum()
        total_values = len(paths)
        threshold_as_quantile = values_below_threshold / total_values
    else:
        # Treat input value as a quantile
        threshold_as_quantile = threshold
        threshold_as_cost = np.quantile(paths['accumulated_cost'], threshold_as_quantile)

    paths_filtered = paths[paths['accumulated_cost'] < threshold_as_cost]
    print(f"[{dt.now().strftime('%H:%M:%S')}] Least-cost paths with accumulated cost < {round(threshold_as_cost,3)} (Q{round(threshold_as_quantile,3)}) loaded.")

    print(f"[{dt.now().strftime('%H:%M:%S')}] Grouping least-cost paths by their connectivity...")
    paths_filtered_grouped = group_paths(paths_filtered)

    # Save the selected and tagged paths to the GeoPackage which specific to the script run
    paths_filtered_grouped.to_file(in_out_gpkg, layer=out_paths)
    print(f"[{dt.now().strftime('%H:%M:%S')}] Grouped least-cost paths saved to '{in_out_gpkg}', layer '{out_paths}'.")

    # Return dataframe (currently only needed for the usage in Jupyter notebook)
    return paths_filtered_grouped


def group_points(in_points, in_paths, transform):
    """
    Assigns each observation to the population of the paths that start or end in the same cost surface cell.
    Observations without such a path get no group_id. 'transform' is the affine transform of the cost surface.
    """
    print(f"[{dt.now().strftime('%H:%M:%S')}] Assigning observations to the groups formed by least-cost paths...")

    # Look up the population by cell (row, column). Paths with an endpoint in the same cell share this endpoint
    # (the cell center), so they always belong to the same population.
    endpoints = [(x, y, group_id) for geom, group_id in zip(in_paths.geometry, in_paths['group_id'])
                 for x, y in get_endpoints(geom)]
    rows, cols = rowcol(transform, [e[0] for e in endpoints], [e[1] for e in endpoints])
    group_by_cell = {(row, col): endpoint[2] for row, col, endpoint in zip(rows, cols, endpoints)}

    out_points = in_points.copy()
    rows, cols = rowcol(transform, out_points.geometry.x, out_points.geometry.y)
    out_points['group_id'] = pd.array([group_by_cell.get(cell) for cell in zip(rows, cols)], dtype='string')
    return out_points


def group_points_save(in_out_gpkg, in_points, in_paths, out_points, transform, year_field, location_field):
    """
    Reads observations and grouped paths from GeoPackage, assigns the observations to populations using group_points(),
    logs every observation which could not be assigned, and writes the result to GeoPackage.
    """
    gdf_points = gpd.read_file(in_out_gpkg, layer=in_points)
    gdf_paths = gpd.read_file(in_out_gpkg, layer=in_paths)

    gdf_points = group_points(gdf_points, gdf_paths, transform)

    # Log the observations without population. They are kept in the output, with an empty group_id.
    unassigned = gdf_points[gdf_points['group_id'].isna()]
    for year, location, point in zip(unassigned[year_field], unassigned[location_field], unassigned.geometry):
        print(f"[{dt.now().strftime('%H:%M:%S')}] INFO: Observation not assigned to a population, no path starts or ends in its cell: {location}, {year} (x={point.x:.0f}, y={point.y:.0f}).")
    print(f"[{dt.now().strftime('%H:%M:%S')}] {len(unassigned)} of {len(gdf_points)} observations were not assigned to a population.")

    # Save the selected and tagged paths to the GeoPackage which is specific to the script run
    gdf_points.to_file(in_out_gpkg, layer=out_points)
    print(f"[{dt.now().strftime('%H:%M:%S')}] Grouped observations saved to '{in_out_gpkg}', layer '{out_points}'.")

    # Return dataframe (needed for sensitivity test and Jupyter notebook)
    return gdf_points
