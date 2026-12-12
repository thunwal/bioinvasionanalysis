"""Interactive Plotly figures of the web app (the static figures of the paper are in bioinvasion/report/figures.py)."""
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from matplotlib.colors import to_hex

from bioinvasion.report.figures import GREY, robust_palette

MAP_STYLE = "carto-positron"


def _zoom(bounds):
    """Rough map zoom level for lon/lat bounds (xmin, ymin, xmax, ymax)."""
    span = max(bounds[2] - bounds[0], (bounds[3] - bounds[1]) * 1.6, 0.01)
    return float(np.clip(np.log2(360 / span) - 0.3, 0, 14))


def _map_layout(fig, gdf_4326, height=520):
    b = gdf_4326.total_bounds
    fig.update_layout(map=dict(style=MAP_STYLE, center=dict(lon=(b[0] + b[2]) / 2, lat=(b[1] + b[3]) / 2),
                               zoom=_zoom(b)),
                      margin=dict(l=0, r=0, t=0, b=0), height=height,
                      legend=dict(bgcolor="rgba(255,255,255,0.8)", x=0.01, y=0.99))
    return fig


def observations_map(points):
    """Observations coloured by year."""
    p = points.to_crs(4326)
    fig = go.Figure(go.Scattermap(lon=p.geometry.x, lat=p.geometry.y, mode="markers",
                                  marker=dict(size=5, color=p["year"], colorscale="Viridis",
                                              colorbar=dict(title="Year")),
                                  text=p["year"].astype(str) + " " + p["location"].astype(str),
                                  hoverinfo="text"))
    return _map_layout(fig, p)


def observations_per_year(points):
    counts = points["year"].value_counts().sort_index()
    fig = go.Figure(go.Bar(x=counts.index, y=counts.values, marker_color="#555"))
    fig.update_layout(height=220, margin=dict(l=40, r=10, t=10, b=30), xaxis_title=None,
                      yaxis_title="Observations", template="simple_white")
    return fig


BAR_COLOUR = "black"

# For the sensitivity figures: no zoom; shapes (only the draggable bars) can be dragged directly, without clicking first.
SENSITIVITY_GRAPH_CONFIG = {"edits": {"shapePosition": True}, "scrollZoom": False, "doubleClick": False,
                            "displaylogo": False,
                            "modeBarButtonsToRemove": ["zoom2d", "pan2d", "select2d", "lasso2d", "zoomIn2d",
                                                       "zoomOut2d", "autoScale2d", "resetScale2d", "sendDataToCloud"]}


def sensitivity_figure(sens, bars=(), title=""):
    """
    Two panels against the threshold, one colour per robust population definition (clicking a legend entry toggles both lines):
    top the average expansion rate of robust populations, bottom the number of robust populations.
    'bars' = draggable vertical bars, a list of (x, label, colour), as layout.shapes[0], [1], ...; e.g. "from" and
    "to" of the high-resolution range, or the threshold. They span both panels. With SENSITIVITY_GRAPH_CONFIG every
    shape can be dragged.
    """
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.06, row_heights=[0.62, 0.38])
    rates = sens["avg_rate"].dropna() / 1000
    lo, hi = (float(rates.min()), float(rates.max())) if len(rates) else (0.0, 1.0)
    pad = 0.05 * (hi - lo) or 1.0
    lo, hi = lo - pad, hi + pad
    definitions = sorted(sens["definition_robust"].unique())
    for i, d in enumerate(definitions):
        s = sens[sens["definition_robust"] == d].sort_values("threshold")
        colour = f"hsl({int(250 * i / max(len(definitions) - 1, 1))},70%,45%)"
        hover = np.column_stack([s["quantile"], s["num_groups"], s["num_groups_robust"]])
        fig.add_trace(go.Scatter(x=s["threshold"], y=s["avg_rate"] / 1000, mode="lines", name=f"> {d:g}",
                                 legendgroup=str(d), line=dict(width=1.2, color=colour, shape="hv"), customdata=hover,
                                 hovertemplate="threshold %{x:.4g} (Q%{customdata[0]:.3f})<br>%{y:.1f} km/year<br>"
                                               "%{customdata[2]} robust of %{customdata[1]} populations"),
                      row=1, col=1)
        fig.add_trace(go.Scatter(x=s["threshold"], y=s["num_groups_robust"], mode="lines", name=f"> {d:g}",
                                 legendgroup=str(d), showlegend=False, line=dict(width=1.2, color=colour, shape="hv"),
                                 customdata=hover,
                                 hovertemplate="threshold %{x:.4g} (Q%{customdata[0]:.3f})<br>"
                                               "%{y} robust of %{customdata[1]} populations"),
                      row=2, col=1)
    for x, label, colour in bars:
        fig.add_shape(type="line", x0=x, x1=x, y0=0, y1=1, xref="x", yref="paper", line=dict(color=colour, width=3),
                      opacity=1, label=dict(text=label, textposition="end", textangle=0, yanchor="bottom",
                                            font=dict(color=colour)))
    t_min, t_max = float(sens["threshold"].min()), float(sens["threshold"].max())
    x_pad = 0.02 * (t_max - t_min) or 1.0  # bars at the ends of the range stay inside the plot and can be grabbed
    n_max = sens["num_groups_robust"].max()
    n_max = float(n_max) if np.isfinite(n_max) and n_max > 0 else 1.0
    fig.update_layout(height=480, margin=dict(l=50, r=10, t=40 if title else 25, b=40), template="simple_white",
                      title=title, legend=dict(title="Robust population definition:<br>median obs./year"),
                      hovermode="closest", dragmode=False)
    fig.update_xaxes(range=[t_min - x_pad, t_max + x_pad], fixedrange=True)
    fig.update_xaxes(title="Accumulated cost threshold", row=2, col=1)
    fig.update_yaxes(title="Avg. expansion rate of<br>robust populations (km/y)", range=[lo, hi], fixedrange=True,
                     row=1, col=1)
    fig.update_yaxes(title="No. of robust populations", range=[0, n_max * 1.05], fixedrange=True, row=2, col=1)
    return fig


def _lines(gdf):
    lon, lat = [], []
    for geom in gdf.geometry:
        for part in getattr(geom, "geoms", [geom]):
            x, y = part.xy
            lon += list(x) + [None]
            lat += list(y) + [None]
    return lon, lat


def populations_map(data):
    """Robust populations coloured, sparse populations and isolated observations grey."""
    paths = data["paths_grouped"].to_crs(4326)
    points = data["points"].to_crs(4326)
    rates = data["rates"]
    robust = rates[rates["robust"]].sort_values("group_name")
    colours = dict(zip(robust["group_id"], [to_hex(c) for c in robust_palette(len(robust))]))
    fig = go.Figure()
    sparse = paths[~paths["group_id"].isin(colours)]
    lon, lat = _lines(sparse)
    fig.add_trace(go.Scattermap(lon=lon, lat=lat, mode="lines", line=dict(color=GREY, width=1.5),
                                name="Sparse populations", hoverinfo="skip"))
    iso = points[points["group_id"].isna()]
    fig.add_trace(go.Scattermap(lon=iso.geometry.x, lat=iso.geometry.y, mode="markers", name="Isolated observations",
                                marker=dict(size=5, color=GREY), text=iso["year"].astype(str), hoverinfo="text"))
    for gid, name in zip(robust["group_id"], robust["group_name"]):
        r = rates[rates["group_id"] == gid].iloc[0]
        lon, lat = _lines(paths[paths["group_id"] == gid])
        fig.add_trace(go.Scattermap(lon=lon, lat=lat, mode="lines", line=dict(color=colours[gid], width=2.5),
                                    name=f"{name}: {r['expansion_rate_km']:.1f} km/year",
                                    hovertext=name, hoverinfo="text"))
    return _map_layout(fig, points, height=560)
