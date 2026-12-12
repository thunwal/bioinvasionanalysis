"""
Helps the scientist choose the accumulated cost threshold: plain-language checks of a delineation and of the chosen
threshold in the light of the sensitivity analysis. Every check states what it is based on. Messages are (level, Markdown text) with level one of
"ok", "info", "warn" or "tip"; the CLI prints them, the web app shows them as coloured notes.
"""
import numpy as np


def fmt(x):
    """Compact number format for thresholds, which range from ~0.001 to ~100 depending on the cost surface."""
    return f"{x:.3g}"


def nice_step(x):
    """Rounds a step width up to 1, 2 or 5 times a power of ten."""
    exp = np.floor(np.log10(x))
    return float(min((m * 10 ** exp for m in (1, 2, 5, 10) if m * 10 ** exp >= x), default=x))


def coarse_thresholds(costs, steps):
    """Thresholds of the sensitivity analysis overview: 0 to the highest accumulated cost, in about 'steps' round steps."""
    step = nice_step(np.max(costs) / steps)
    return np.arange(0, np.max(costs) + step, step).round(12), step


def suggest_breakpoints(years, distances):
    """
    Splits a cumulative distance curve into three linear phases (lag, expansion, final) by minimising the total
    squared error, with the expansion phase being the steepest. Each phase spans at least two years (the expansion
    phase three); neighbouring phases share their boundary year. Returns None if no such split exists.
    """
    years, distances = np.asarray(years), np.asarray(distances)
    best, best_sse = None, np.inf
    for i in range(1, len(years) - 1):
        for j in range(i + 2, len(years) - 1):  # expansion phase: at least three years
            sse, slopes = 0, []
            for a, b in ((0, i), (i, j), (j, len(years) - 1)):
                x, y = years[a:b + 1], distances[a:b + 1]
                coef = np.polyfit(x, y, 1)
                slopes.append(coef[0])
                sse += ((y - np.polyval(coef, x)) ** 2).sum()
            if slopes[1] <= max(slopes[0], slopes[2]):
                continue  # the expansion phase must be the steepest
            if sse < best_sse:
                best, best_sse = (int(years[i]), int(years[j])), sse
    return best


def sensitivity_checks(sens, threshold):
    """Notes on the chosen threshold in the light of the sensitivity analysis."""
    msgs = []
    tmin, tmax = sens["threshold"].min(), sens["threshold"].max()
    if not tmin <= threshold <= tmax:
        msgs.append(("warn", f"The threshold {fmt(threshold)} lies **outside the tested range** {fmt(tmin)}–"
                             f"{fmt(tmax)}, so the sensitivity analysis says nothing about it."))
    return msgs


def delineation_checks(data, previous=None):
    """
    Plain-language checks of a delineation ('data' as built by report.figures.build_run_data). 'previous' is an
    optional dict {"data": ..., "label": ...} of the previous setting, to describe what changed.
    """
    rates, pts = data["rates"], data["points"]
    robust = rates[rates["robust"]]
    n_iso = int(pts["group_id"].isna().sum())
    avg = (f" Their average expansion rate is {robust['expansion_rate_km'].mean():.1f} km/year."
           if len(robust) else "")
    msgs = [("ok", f"**{len(rates)}** populations, **{len(robust)}** of them robust (see table below).{avg} "
                   f"{n_iso} observations ({n_iso / len(pts):.1%}) are isolated.")]
    if previous is not None:
        p_rates = previous["data"]["rates"]
        p_names, names = set(p_rates.loc[p_rates["robust"], "group_name"]), set(robust["group_name"])
        change = (f"Compared to the previous setting ({previous['label']}): populations {len(p_rates)} → "
                  f"{len(rates)}, robust {len(p_names)} → {len(names)}.")
        if names - p_names:
            change += f" Newly robust: {', '.join(sorted(names - p_names))}."
        if p_names - names:
            change += f" No longer robust: {', '.join(sorted(p_names - names))}."
        moved = []
        for name in sorted(names & p_names):
            a = p_rates.loc[p_rates["group_name"] == name, "expansion_rate_km"].iloc[0]
            b = robust.loc[robust["group_name"] == name, "expansion_rate_km"].iloc[0]
            if a > 0 and abs(b - a) / a > 0.2:
                moved.append(f"{name} {a:.1f} → {b:.1f}")
        if moved:
            change += f" Expansion rates changed by more than 20%: {'; '.join(moved)} km/year."
        msgs.append(("info", change))
    if len(robust) == 0:
        msgs.append(("warn", "There are no robust populations, so no reliable expansion rate can be given. "
                             "Lower the robust population definition or raise the threshold."))
    if n_iso / len(pts) > 0.25:
        msgs.append(("warn", f"{n_iso / len(pts):.0%} of the observations are isolated. The threshold may be too "
                             "strict and fragment populations artificially."))
    counts = pts["group_id"].value_counts()
    if len(counts) and counts.iloc[0] / len(pts) > 0.6 and len(robust) <= 2:
        big = rates.loc[rates["group_id"] == counts.index[0], "group_name"].iloc[0]
        minx, miny, maxx, maxy = pts[pts["group_id"] == counts.index[0]].total_bounds
        msgs.append(("warn", f"Population {big} holds {counts.iloc[0] / len(pts):.0%} of all observations and "
                             f"spans about {np.hypot(maxx - minx, maxy - miny) / 1000:,.0f} km. Check whether it "
                             "merges independent introductions (threshold too high)."))
    poor = robust[robust["r2"] < 0.5]
    if len(poor):
        msgs.append(("warn", "The linear model fits poorly for " + ", ".join(
            f"{r.group_name} (R² {r.r2:.2f})" for r in poor.itertuples()) + ". The expansion may not be linear; "
            "consider splitting it into phases."))
    short = robust[robust["max_year"] - robust["min_year"] < 5]
    if len(short):
        msgs.append(("info", "Short observation period (< 5 years) for " + ", ".join(short["group_name"]) +
                             "; their expansion rates are less certain."))
    return msgs
