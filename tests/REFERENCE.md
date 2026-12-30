# Regression reference

The regression test (`tests/test_regression.py`) compares the code with the published *Megachile sculpturalis*
analysis (Rohrbach et al. 2025, *Landscape Ecology*, https://doi.org/10.1007/s10980-025-02188-9).

## Reference data
Read from `BIOINVASION_REFERENCE_DIR`, by default `../manuscript/data`. They are not part of this repository.

| File | Content |
|---|---|
| `msculpturalis_20241203.gpkg` | input observations (2247) |
| `sdm_esri-102031_inverted_scaled-0-1.tif` | input cost surface (10 km) |
| `msculp20241203_2024_4-4.gpkg` | published run: points, thinned points, paths (886), grouped paths and points |
| `msculp20241203_2024_4-4_expansion_rates.csv`, `..._cumulative_distances.csv` | published results |
| `msculp20241203_2024_sensitivity_0-01_steps_sensitivity_test.csv` | published sensitivity analysis |

Settings of the published run, reconstructed from the paper and confirmed by the test:
- years 2008–2024
- year field `observation_year`, location field `country`
- absolute threshold 4.4
- sensitivity analysis 0–67.91 in steps of 0.01, robust population definitions 5–15

## How to use
- Run `python -m pytest` before every merge, and `python -m pytest -m slow` before merging anything that touches the
  sensitivity analysis.
- A change that is meant to change results gets **its own commit**, which updates the test and adds a section
  below explaining what changed, why, and how large the effect is.

## Intended differences to the published outputs

### 1. Observations are assigned to populations by cell (v1.1.1, 2026-12-30)
**Paper:** "the observation records were assigned to a population based on any path starting or ending in the *same cost
surface cell*".

**Old code:** assigned the nearest path endpoint within half a cell diagonal. If no path started or ended in the cell of an
observation, this could be an endpoint in a neighbouring cell, even if the observation was on a NoData cell or its own
path had been removed by the threshold.

**New code:** compares row and column of the cells.

- One observation changes (Spain 2024, on a NoData cell): it was assigned to the France 2008 population and is now
  isolated. The point count of France 2008 drops from 1000 to 999; no expansion rate changes.
- Observations on NoData cells (6) are kept as isolated observations. From 2026-11-23 to 2026-12-30, this branch
  removed them on import; that filter was dropped, because data issues should stay visible.
- Observations, thinned points, paths and grouped paths are identical to the published ones.

### 2. Expansion rates follow the methods text (one value per year)
**Paper:** "Using the distances, calculate the cumulative maximum *for each year* … the limited number of data points
(*one per year*), inherent to the distance regression method".

**Old code:**
- It sorted all observations of a population by year and took the running maximum *per observation*.
- It then regressed every observation against year.
- Within a year, the running maximum an observation got depended on the arbitrary row order (`sort_values` is not
  stable). So results changed with the order of the input rows and with the pandas version:
  - Shuffling the rows changed rates by up to 7 km/yr and R² by up to 0.35.
  - The published `points_grouped` layer, run through the same code today, gives rates up to 3.3 km/yr different
    from the published table.

**New code:** regresses the yearly cumulative maximum distance (exactly the values in `cumulative_distances.csv`)
against year. This is independent of the row order. The published cumulative distances are reproduced exactly.

Effect on the robust populations of the published run (threshold 4.4, median > 10):

| Population | published (per observation) | new (one value per year) |
|---|---|---|
| Italy 2009 | 58.6 km/yr, R² 0.78 | 67.2 km/yr, R² 0.94 |
| France 2008 | 52.4 km/yr, R² 0.85 | 65.1 km/yr, R² 0.93 |
| Austria 2017 | 13.3 km/yr, R² 0.83 | 11.7 km/yr, R² 0.92 |
| Serbia 2017 | 38.3 km/yr, R² 0.68 | 35.4 km/yr, R² 0.89 |

The phase regressions of the paper (breakpoints, done in R on `cumulative_distances.csv`) already used one value per
year and are not affected.

Decided by the author on 2026-11-27: follow the paper text.

### 3. Robust populations: median *above* the definition (`>`), also in the sensitivity analysis
**Paper:** "Populations with a median above 10 were classified as robust". The R code of the paper uses `> 10`.

**Old code:** the delineation, report and animation used `>`, but the sensitivity analysis used `>=`.

**New code:** one helper, `is_robust()`, is used everywhere and applies `>`.

The published delineation results are unaffected, because they were classified with `> 10` in R. In the sensitivity analysis, only
the robust columns change (`num_groups_robust`, `min_rate`, `max_rate`, `avg_rate`), and only where a population's
median equals an integer robust population definition exactly. The published sensitivity analysis (Fig. 3a) was computed with `>=` and the old
expansion rate method (difference 2). The number of populations per threshold (`num_groups`) is unchanged; the slow
test checks it against the published sensitivity analysis.

Measured on the published sensitivity analysis (74712 rows = 6792 thresholds × 11 robust population definitions): with `>` instead of `>=`,
the number of robust populations differs in 1171 rows (1.6 %), for robust population definitions 5–14.
Together with the assignment by cell (difference 1), it is 1191 rows (still 1.6 %).
