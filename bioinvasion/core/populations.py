import numpy as np
import pandas as pd
from rasterio.transform import rowcol
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from shapely.geometry import MultiLineString, LineString


def get_endpoints(geom):
    """Start and end point(s) of a LineString or MultiLineString."""
    if isinstance(geom, LineString):
        return [geom.coords[0], geom.coords[-1]]
    elif isinstance(geom, MultiLineString):
        return [line.coords[0] for line in geom.geoms] + [line.coords[-1] for line in geom.geoms]


def group_paths(paths):
    """
    Assigns a population id ('group_id') to paths that are connected by shared endpoints, directly or via other paths.

    The paths and their endpoints form a network: a path links its endpoints, and two paths are connected if they
    share an endpoint (identical coordinates). The populations are the separate parts of this network ("connected
    components"), found by scipy in one pass. The ids are numbered in the order of the first path of each population.
    """
    gdf = paths.copy()
    node_ids = {}
    path_index, node_index = [], []
    for i, geom in enumerate(gdf.geometry):
        for point in get_endpoints(geom):
            path_index.append(i)
            node_index.append(node_ids.setdefault(point, len(node_ids)))
    n = len(gdf) + len(node_ids)
    links = coo_matrix((np.ones(len(path_index)), (path_index, np.array(node_index) + len(gdf))), shape=(n, n))
    _, component = connected_components(links, directed=False)
    gdf["group_id"] = pd.Series(pd.factorize(component[:len(gdf)])[0], index=gdf.index).astype(str).astype("string")
    return gdf


def filter_paths(paths, threshold):
    """Removes paths with an accumulated cost at or above the threshold. Returns the kept paths and their share."""
    kept = paths[paths["accumulated_cost"] < threshold].reset_index(drop=True)
    return kept, len(kept) / len(paths) if len(paths) else float("nan")


def group_points(points, paths_grouped, transform):
    """
    Assigns each observation the population of the paths that start or end in the same cost surface cell. Observations
    without such a path get no group_id (isolated). 'transform' is the affine transform of the cost surface.
    """
    # Paths with an endpoint in the same cell share this endpoint (the cell centre), so they always belong to the same
    # population: one population per cell.
    endpoints = [(x, y, gid) for geom, gid in zip(paths_grouped.geometry, paths_grouped["group_id"])
                 for x, y in get_endpoints(geom)]
    rows, cols = rowcol(transform, [e[0] for e in endpoints], [e[1] for e in endpoints])
    group_by_cell = {(row, col): endpoint[2] for row, col, endpoint in zip(rows, cols, endpoints)}

    out = points.copy()
    rows, cols = rowcol(transform, out.geometry.x.to_numpy(), out.geometry.y.to_numpy())
    out["group_id"] = pd.array([group_by_cell.get(cell) for cell in zip(rows, cols)], dtype="string")
    return out


def delineate(paths, points, threshold, transform):
    """Population delineation: threshold the paths, group them, and assign the observations to the groups."""
    kept, share = filter_paths(paths, threshold)
    paths_grouped = group_paths(kept)
    return paths_grouped, group_points(points, paths_grouped, transform), share
