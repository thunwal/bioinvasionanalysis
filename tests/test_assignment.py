"""Assignment of observations to populations by cell, and what happens to observations that cannot be assigned."""
import geopandas as gpd
import numpy as np
import rasterio as rio
from rasterio.transform import from_origin
from shapely.geometry import Point

from bioinvasion.core.leastcostpaths import least_cost_paths
from bioinvasion.core.populations import delineate
from bioinvasion.core.thinning import filter_points, thin

CELL = 1000
CRS = "ESRI:102031"


def run(tmp_path, observations, threshold=1e9):
    """observations: (column, row, year) in cells of a 10 x 3 cost surface; column 5 is NoData, a barrier."""
    values = np.ones((3, 10), dtype="float32")
    values[:, 5] = -9999
    file = str(tmp_path / "cost.tif")
    with rio.open(file, "w", driver="GTiff", width=10, height=3, count=1, dtype="float32", crs=CRS, nodata=-9999,
                  transform=from_origin(0, 3 * CELL, CELL, CELL)) as dst:
        dst.write(values, 1)
    points = gpd.GeoDataFrame({"year": [o[2] for o in observations], "location": "X"}, crs=CRS,
                              geometry=[Point(c * CELL, 3 * CELL - r * CELL) for c, r, _ in observations])
    messages = []
    with rio.open(file) as cost:
        points, _ = filter_points(points, cost, 2000, 2010)
        paths = least_cost_paths(thin(points, cost), cost, 2000, 2003, log=messages.append)
        _, grouped, _ = delineate(paths, points, threshold, cost.transform)
    return grouped["group_id"].isna().tolist(), [m for m in messages if m.startswith("INFO")]


def test_nodata_and_barrier(tmp_path):
    # the third is on a NoData cell, 0.55 cells from the centre of the second's cell; the fourth is behind the barrier
    isolated, messages = run(tmp_path, [(1.5, 1.5, 2000), (4.5, 1.5, 2001), (5.05, 1.5, 2002), (8.5, 1.5, 2002)])
    assert isolated == [False, False, True, True]
    assert len(messages) == 2
    assert "located on a NoData cell: X, 2002 (x=5050, y=1500)" in messages[0]
    assert "separated from all earlier observations by NoData cells: X, 2002 (x=8500, y=1500)" in messages[1]


def test_removed_path_is_not_bypassed(tmp_path):
    # the third is next to the second's cell, but its own path costs more than the threshold
    observations = [(0.5, 1.5, 2000), (1.5, 1.5, 2001), (2.05, 1.5, 2002)]
    assert run(tmp_path, observations)[0] == [False, False, False]
    assert run(tmp_path, observations, threshold=0.5)[0] == [True, True, True]  # no path left at all


def test_first_observation_on_nodata(tmp_path):
    isolated, _ = run(tmp_path, [(5.5, 1.5, 2000), (1.5, 1.5, 2001), (2.5, 1.5, 2002)])
    assert isolated == [True, False, False]
