"""
Downloads observations from iNaturalist (https://www.inaturalist.org) in the standard presence schema
(see bioinvasion/sources/files.py).
"""
import http.client
import json
import os
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime as dt

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box

from bioinvasion.naturalearth import natural_earth

try:
    import fcntl  # not on Windows: there, only the requests of one process are spaced
except ImportError:
    fcntl = None

API = "https://api.inaturalist.org"
HEADERS = {"User-Agent": "bioinvasionanalysis (https://github.com/thunwal/bioinvasionanalysis)"}
PAGE_SIZE = 200  # maximum allowed by the API
REQUEST_INTERVAL = 1.0  # seconds; iNaturalist asks API users to stay at or below ~1 request per second
RETRY_WAITS = (5, 10, 20, 40, 60, 120, 120, 120)  # seconds between attempts; about 8 min before giving up
# iNaturalist limits requests per IP address, so all downloads on this computer share one pace (e.g. several
# sessions of the web app). The file holds the time at which the next request may be sent.
PACE_FILE = os.path.join(tempfile.gettempdir(), "bioinvasion_inaturalist_pace")
_next_request = 0.0  # fallback if the pace file cannot be used


def _log(msg):
    print(f"[{dt.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def _reserve_slot(pause=0.0):
    """
    Reserves the next free request time, at least 'pause' seconds from now, for all processes on this computer.
    Returns the seconds to wait until then. A pause (after a refusal) also delays the other downloads.
    """
    global _next_request
    now = time.time()
    try:
        with open(PACE_FILE, "a+") as f:
            if fcntl:
                fcntl.flock(f, fcntl.LOCK_EX)  # released when the file is closed
            f.seek(0)
            try:
                next_free = float(f.read())
            except ValueError:
                next_free = 0.0
            start = max(now + pause, next_free)
            f.seek(0)
            f.truncate()
            f.write(repr(start + REQUEST_INTERVAL))
    except OSError:
        start = max(now + pause, _next_request)
        _next_request = start + REQUEST_INTERVAL
    return start - now


def _get(path, params, log=_log):
    """
    GET request to the API. Too many requests (HTTP 429), server errors and network problems are retried with
    increasing pauses (longer if iNaturalist asks for it with Retry-After); other refusals raise at once.
    """
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers=HEADERS)
    pause = 0.0
    for wait in RETRY_WAITS + (None,):
        time.sleep(_reserve_slot(pause))
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500:
                raise RuntimeError(f"iNaturalist refused the request (HTTP {e.code} {e.reason}): {url}") from e
            reason = (f"iNaturalist is limiting requests (HTTP 429 {e.reason})" if e.code == 429
                      else f"iNaturalist server error (HTTP {e.code} {e.reason})")
            retry_after = (e.headers.get("Retry-After") or "").strip()
            if wait is not None and retry_after.isdigit():
                wait = max(wait, int(retry_after))
        except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:
            reason = f"no valid answer from iNaturalist ({e})"
        if wait is None:
            break
        log(f"{reason}; trying again in {wait} s...")
        pause = wait
    raise RuntimeError(f"The download stopped: {reason}, also after {len(RETRY_WAITS)} further attempts over "
                       f"{sum(RETRY_WAITS) // 60} min. Please try again later.")


def resolve_taxon(taxon, log=_log):
    """Returns (taxon_id, scientific name) for a taxon ID or a scientific name."""
    if isinstance(taxon, (int, np.integer)) or str(taxon).isdigit():
        result = _get(f"/v1/taxa/{int(taxon)}", {}, log)["results"][0]
    else:
        results = _get("/v1/taxa", {"q": taxon, "per_page": 30}, log)["results"]
        exact = [t for t in results if t["name"].lower() == str(taxon).lower()]
        if not exact:
            suggestions = ", ".join(t["name"] for t in results[:5])
            raise ValueError(f"No iNaturalist taxon named '{taxon}'. Did you mean: {suggestions}?")
        result = exact[0]
    return result["id"], result["name"]


def raster_bbox_4326(raster):
    """Lon/lat bounding box of an open rasterio dataset (edges densified, so curved edges are covered)."""
    b = raster.bounds
    edge = gpd.GeoSeries([box(b.left, b.bottom, b.right, b.top).segmentize(
        max(b.right - b.left, b.top - b.bottom) / 100)], crs=raster.crs).to_crs(4326)
    return tuple(edge.total_bounds)


def fetch_inaturalist(taxon, bbox_4326, research_grade_only=True, include_obscured=False,
                      max_positional_accuracy=None, start_year=None, end_year=None, max_observations=None,
                      log=_log, progress=None, resume_file=None):
    """
    Downloads all observations of 'taxon' (scientific name or iNaturalist taxon ID) within 'bbox_4326'
    (xmin, ymin, xmax, ymax) and returns them in the standard presence schema, plus a list of report lines.

    research_grade_only: only observations with quality grade "research" (community-confirmed identification)
    include_obscured: keep observations whose coordinates were randomised by iNaturalist (by up to ~20 km)
                      for privacy or species protection reasons
    max_positional_accuracy: drops observations whose positional accuracy (in m) is worse than this value;
                             observations without accuracy information are kept. None = no limit.
    max_observations: abort if the query returns more observations (protects the public web app)
    resume_file: if given, each downloaded page is appended to this file, and an interrupted download with the same
                 query continues where it stopped. The caller deletes the file when it no longer needs it.

    The options are passed to iNaturalist as filters, so only the observations needed are downloaded; the
    same rules are then checked again on the downloaded data.
    """
    taxon_id, taxon_name = resolve_taxon(taxon, log)
    xmin, ymin, xmax, ymax = bbox_4326
    quality_grade = "research" if research_grade_only else "research,needs_id,casual"
    query = {"taxon_id": taxon_id, "quality_grade": quality_grade,
             "swlng": xmin, "swlat": ymin, "nelng": xmax, "nelat": ymax,
             "per_page": PAGE_SIZE, "order_by": "id", "order": "asc",
             "fields": "id,observed_on,location,obscured,positional_accuracy"}
    if not include_obscured:
        query["obscuration"] = "none"
    if max_positional_accuracy is not None:
        # iNaturalist keeps accuracies strictly below the value; accuracies are whole metres, so "+ 1" keeps
        # those equal to the limit, as the check below does
        query["acc_below_or_unknown"] = int(max_positional_accuracy) + 1
    if start_year is not None:
        query["d1"] = f"{start_year}-01-01"
    if end_year is not None:
        query["d2"] = f"{end_year}-12-31"

    total = _get("/v2/observations", {**query, "per_page": 0}, log)["total_results"]
    if max_observations is not None and total > max_observations:
        raise ValueError(f"The query returns {total:,} observations, more than the limit of {max_observations:,}. "
                         f"Use a smaller cost surface or download the data yourself and upload it as CSV.")

    rows = _read_resume_file(resume_file, query) if resume_file else []
    if rows:
        log(f"Continuing an interrupted download of {taxon_name} at {len(rows):,} of {total:,} observations...")
    else:
        log(f"Downloading {total:,} observations of {taxon_name} (iNaturalist taxon {taxon_id}, quality grade "
            f"'{quality_grade}'). This takes about {max(1, round(total / PAGE_SIZE * 2.5 / 60))} min...")
        if resume_file:
            with open(resume_file, "w", encoding="utf-8") as f:
                f.write(json.dumps({"query": query}) + "\n")
    resumed_at = len(rows)
    if progress:
        progress(len(rows), total)
    while True:
        results = _get("/v2/observations", {**query, "id_above": rows[-1]["id"] if rows else 0}, log)["results"]
        if not results:
            break
        rows += results
        if resume_file:
            with open(resume_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(results) + "\n")
        if progress:
            progress(len(rows), total)

    df = pd.DataFrame(rows, columns=["id", "observed_on", "location", "obscured", "positional_accuracy"])
    report = [f"Source: iNaturalist, taxon {taxon_name} (ID {taxon_id}), downloaded {dt.now():%Y-%m-%d %H:%M}",
              f"Query: quality grade '{quality_grade}', bounding box {', '.join(f'{v:.4f}' for v in bbox_4326)} "
              f"(lon/lat), years {start_year or 'all'}-{end_year or 'all'}"
              + ("" if include_obscured else ", without obscured coordinates")
              + ("" if max_positional_accuracy is None else
                 f", positional accuracy at most {max_positional_accuracy:g} m or unknown"),
              f"Observations downloaded: {len(df)}"
              + (f" (interrupted download continued after {resumed_at:,})" if resumed_at else "")]
    n = len(df)
    df = df.dropna(subset=["location", "observed_on"])
    df["year"] = pd.to_datetime(df["observed_on"], errors="coerce").dt.year
    df = df.dropna(subset=["year"])
    report.append(f"Removed without date or location: {n - len(df)}")
    if not include_obscured:
        n = len(df)
        df = df[~df["obscured"].fillna(False).astype(bool)]
        report.append(f"Removed with obscured coordinates: {n - len(df)}")
    if max_positional_accuracy is not None:
        n = len(df)
        df = df[~(df["positional_accuracy"] > max_positional_accuracy)]
        report.append(f"Removed with positional accuracy worse than {max_positional_accuracy:g} m: {n - len(df)} "
                      f"(observations without accuracy information are kept)")

    lat_lon = df["location"].str.split(",", expand=True).astype(float)
    gdf = gpd.GeoDataFrame(
        {"year": df["year"].astype("int32").to_numpy(), "location": "",
         "source": "iNaturalist", "source_id": df["id"].astype(str).to_numpy()},
        geometry=gpd.points_from_xy(lat_lon[1], lat_lon[0]), crs=4326)
    if len(gdf):
        gdf["location"] = assign_countries(gdf)
    report.append(f"Observations imported: {len(gdf)}; 'location' = Natural Earth country (nearest within 20 km for "
                  f"points just off the coast, otherwise 'unknown')")
    return gdf, report


def _read_resume_file(path, query):
    """Observations of an interrupted download with the same query; [] if there is none."""
    if not os.path.exists(path):
        return []
    rows = []
    with open(path, encoding="utf-8") as f:
        try:
            if json.loads(f.readline()) != {"query": json.loads(json.dumps(query))}:
                return []  # another query: start over
        except ValueError:
            return []
        for line in f:
            try:
                rows += json.loads(line)
            except ValueError:
                break  # the last page was not written completely: it is downloaded again
    return rows


def assign_countries(points, max_distance_m=20000):
    """
    Country name (Natural Earth) for each point. Points just outside the coastline polygons are assigned
    the nearest country within 'max_distance_m'; all others get 'unknown'.
    """
    xmin, ymin, xmax, ymax = points.total_bounds
    countries = natural_earth("countries", (xmin - 1, ymin - 1, xmax + 1, ymax + 1), columns=["NAME_EN"])
    joined = gpd.sjoin(points[["geometry"]], countries, how="left", predicate="within")
    country = joined[~joined.index.duplicated()]["NAME_EN"]

    missing = country.isna()
    if missing.any():
        crs = points.estimate_utm_crs()
        near = gpd.sjoin_nearest(points.loc[missing, ["geometry"]].to_crs(crs), countries.to_crs(crs), how="left",
                                 max_distance=max_distance_m)
        country.loc[missing] = near[~near.index.duplicated()]["NAME_EN"]
    return country.fillna("unknown").to_numpy()
