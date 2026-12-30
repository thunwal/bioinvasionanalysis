# Changes

Plain-language log of the `refactor` branch, phase by phase. "Results" says whether analysis results change compared
with the published version (details and numbers in [tests/REFERENCE.md](tests/REFERENCE.md)).

## Phase 0: safety
- Full backup of the repository and the report worktree: `~/backup_bioinvasionanalysis_20261127/`.
- Unfinished animation work committed on branch `animation`; branch `refactor` created from it, with branch `report`
  merged in. `main` is unchanged.
- Personal one-off scripts (neovelutina WFS download, Excel import) moved to `~/Git/bioinvasion-personal`.

## Phase 1: regression test against the paper
- `tests/test_regression.py` runs the current code on the input data of the paper (*M. sculpturalis*) and compares
  its results with the result files published with the paper, which the old code produced at the time. The old code
  itself is not run. Paths and populations are reproduced exactly.
- **Found and fixed: expansion rates did not follow the paper's methods.** The code regressed every observation with a
  running maximum whose value depended on the order of the rows within a year, so results changed with the file order
  and the pandas version (up to 7 km/year). Now one cumulative maximum per year is regressed, as the methods describe.
  Results: **yes**, e.g. Italy 2009 58.6 → 67.2 km/year (REFERENCE.md, difference 2).
- **Robust populations**: the sensitivity test used "median ≥ definition", everything else (and the paper) "median > definition".
  Now one helper, `is_robust()`, applies `>` everywhere. Results: only the sensitivity test, in 1.6 % of its rows
  (REFERENCE.md, difference 3).

## Phases 2–3: project folders, CLI, package
- **`params.py` and `main.py` are replaced** by one `project.toml` per project folder and `cli.py`
  (`init`, `import`, `paths`, `sensitivity`, `delineate`, `report`). Outputs go into the project folder, into subfolders
  named after the settings that produced them. Each stage writes a `manifest.json` and is skipped when nothing has
  changed, so trying another threshold reuses the least-cost paths.
- **Thresholds are absolute accumulated costs only**; the quantile is reported next to them.
- **Strict input checks**: CSV (comma or semicolon) or GeoPackage with fixed column names; invalid files are rejected
  with the reason and the affected rows. iNaturalist import with the options research grade / obscured / accuracy.
- **Sensitivity test**: an overview over all thresholds, then a high-resolution run over a range the scientist chooses
  after looking at the overview. An automatically suggested range and automatically detected "stable ranges" were
  tried and removed: their rules were hard to follow, and the choice is the scientist's.
- **Code**: the computations (`bioinvasion/core`) no longer read or write files; `bioinvasion/pipeline.py` does all
  file handling. Population grouping and thinning were rewritten to be fast (grouping 30× faster); the test confirms
  identical results.
- Removed: `report.py` (now `cli.py report`), the results explorer notebook (to be replaced by the web app), and
  the old demo outputs. The animation moved to the personal repository. The demo notebook works again.
- Results: no further changes.

## Phase 4: year maps and export
- `cli.py yearmaps`: one PNG per year end in the style of the population map of the paper (robust populations
  coloured, the same colour in every year), without title or source credits; the year is the file name.
- `cli.py export`: report, year maps, populations, expansion rates, sensitivity tests and manifests in one zip file, with a
  `settings.txt` that states all settings and numbers in words (for the methods section).
- Results: no changes.

## Phase 5: web app
- `python -m webapp` starts a Dash app with four pages: **1 Cost surface** (demo or upload, checked), **2 Observation data**
  (CSV/GeoPackage upload with the same strict checks, or iNaturalist download; map and observations per year; then
  "Compute" runs paths and the sensitivity test with a progress bar), **3 Parameters** (overview, in which two draggable
  bars set the range of the high-resolution sensitivity test; in the high-resolution chart a draggable bar sets the
  threshold; you set the threshold and robust definition and see the populations
  on a map, the population table and the plain-language checks), **4 Export** (zip as in the CLI, plus `project.toml`).
- No animation in the web app; it stays a personal script.
- Limits for the public server: 2 million raster cells, 50,000 observations (iNaturalist queries with more are refused before the download), 50 MB uploads, two computations at a
  time, sessions deleted after 24 hours.
- Tested end to end in a headless browser (`tests/e2e_webapp.py`), with the development server and with gunicorn.
- Results: no changes.

## Phase 6: deployment
- `Dockerfile` for the web app (Python 3.13, gunicorn on port 7860; the demo cost surface and the country borders are
  downloaded during the build) and `docs/deployment.md` with the steps for a Hugging Face Space (PRO account,
  $9/month) or any Docker host.
- `requirements.txt` now holds what the app and the analysis need; `requirements-dev.txt` adds tests and the notebook.
- Manifests record the package version when git is not available (e.g. in the Docker image).
- The image was built and tested locally: the whole browser flow works in the container, and all tests (including
  the full sensitivity test of the paper) pass inside it. The slim base image needed `libexpat1` for rasterio.
- Manifest timestamps include the time zone (the container runs on UTC).
- Deployed: https://huggingface.co/spaces/thunwal/bioinvasionanalysis (connected via SSH). Hugging Face does not
  accept binary files in git, so the demo cost surface is downloaded from GitHub (fixed commit) during the build.

## Phase 7: wording, demo data, documentation
- "Sweep" is now called **sensitivity test** everywhere: command `python cli.py sensitivity`, settings section
  `[sensitivity]` in `project.toml`, files `sensitivity_coarse.csv` and `sensitivity__<from>-<to>x<step>.csv`.
  Existing project folders need `[sweep]` renamed to `[sensitivity]`; their old sweep files are not read any more.
- No demo observations any more (the *Isodontia mexicana* data are removed); the demo notebook downloads
  *M. sculpturalis* from iNaturalist instead. The tests use invented observations (`tests/synthetic.py`).
- Demo cost surface: the GTOPO30 surface with costs from 1 to 10 (1 + 9 × the former 0–1 surface) replaces the 0–1
  surface, in the web app, the notebook and the Docker image.
- README rewritten for users; maintainer information moved to `docs/maintainer.md`.
- Results: no changes (the regression test does not use the demo data).

## Phase 8: robust iNaturalist download and long tasks in the web app
- **iNaturalist**: the options "obscured coordinates" and "positional accuracy" are now sent to iNaturalist as filters
  (`obscuration=none`, `acc_below_or_unknown`), so only the observations needed are downloaded and the announced
  total is the real one; the same rules are still checked on the downloaded data.
- Throttling: all downloads on one computer share one pace of one request per second (iNaturalist limits per IP
  address, and several web app sessions share one). Refusals (HTTP 429), server errors and network problems are
  retried for about 8 minutes, following iNaturalist's `Retry-After`; other refusals and the final failure stop
  with a clear message. Before, the download stopped without a message after about 5 minutes of refusals.
- An interrupted download continues where it stopped when it is started again with the same query
  (`presence/inaturalist_partial.jsonl`; also with `cli.py import`).
- **Web app**: the iNaturalist download and "Compute" run as separate processes (`webapp/tasks.py`) that write their
  progress into the job folder. They keep running, and their progress stays visible, when the page is reloaded or
  other pages are opened (a banner on the other pages shows it). Every running step shows a progress bar.
- On all pages, buttons (and the cost surface choice and year fields) are greyed out while their step cannot start,
  with the reason next to them: a missing earlier step, invalid values, or a download or computation still running.
- Results: no changes.

## Web app: least-cost modelling on its own page
- "Years to analyse" and "Compute" moved from page 2 to a new page **3 Least-cost modelling** (`/leastcost`), so that
  each page is one step of the method. "Parameters" and "Export" are now pages 4 and 5. In the overview figure, the
  sequential least-cost modelling panel leads to the new page.
- Results: no changes.

## Web app: page 4 renamed, consistent wording
- Page 4 "Parameters" is now **4 Populations and expansion rates** (`/populations`, `webapp/pages/populations.py`),
  named after what it produces, like the other pages.
- Wording follows the paper: "sensitivity analysis" (was "sensitivity test") and "robust population definition" (was
  also "robust definition") in all text, messages and `settings.txt`; function names, the `sensitivity` command, the
  settings and the file names are unchanged. The two runs are called "overview" and "high-resolution" everywhere.
- Page 4 no longer describes the threshold as a "dispersal cost": a path can span several years.
- Results: no changes.

## Web app: long steps survive lost requests
- On Hugging Face Spaces the proxy sometimes answers a single request with HTTP 502. The high-resolution sensitivity
  analysis (page 4) and the export (page 5) ran as Dash background callbacks, which stop following their
  computation after one failed request: the progress bar froze. If the reply to a "Compute" click got lost, nothing
  was shown at all.
- Both now run as tasks like the download and "Compute" (`webapp/tasks.py`): their state is in the job folder, the
  pages read it every second while a task runs and every 5 seconds otherwise, so a lost request is repeated by the
  next one, a reload shows the progress again, and their log appears in the server log. The zip file is downloaded
  with a plain link. Dash background callbacks and `diskcache` are no longer used.
- A click right after typing used the previous values: the fields of page 4 counted only 0.5 s after typing, and
  "Compute" on page 3 read the years from the saved settings, which could still be saved after the click. The fields
  of page 4 now count with every keystroke, "Compute" takes the years from its fields, and `project.toml` is written
  atomically, because two callbacks may save it at the same time.
- Starting a task forgets the states of the later steps (e.g. a new "Compute" removes the old export link);
  choosing another threshold removes the export link.
- Results: no changes.


## Merge of version 1.1.1 from `main`
- Observations are assigned to populations by cost surface cell, as in the paper, no longer by the nearest path
  endpoint, which could be in a neighbouring cell (REFERENCE.md, difference 1).
- The NoData filter is removed: observations on NoData cells are kept as isolated observations. The log names every
  observation that no path can reach, with the reason, and every observation without a population.
- Existing project folders are recomputed on the next run (`METHOD_VERSION` in `bioinvasion/pipeline.py`).
- `requirements.txt` and `requirements-dev.txt` state exact package versions; Python 3.12 or newer is needed.
- Results: **yes**, for single observations; no expansion rate of the paper changes.

## Demo notebook removed
- The web app (also locally: `python -m webapp`) and `cli.py` replace the demo notebook, so `notebook` is no longer in
  `requirements-dev.txt`.
- Results: no changes.
