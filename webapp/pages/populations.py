"""
Page 4: the scientist chooses the accumulated cost threshold. Shows the sensitivity analysis overview, in which two
draggable bars set the range of the high-resolution sensitivity analysis, the high-resolution run (with a draggable
threshold bar), and
the populations for the chosen threshold with plain-language checks.
"""
import os

import dash
import numpy as np
import pandas as pd
from dash import Input, Output, Patch, State, callback, dash_table, dcc, html

from bioinvasion import pipeline
from bioinvasion.report import insights
from bioinvasion.report.figures import population_table
from webapp import figures, jobs, tasks, ui

dash.register_page(__name__, path="/populations", order=4, name="4 Populations and expansion rates",
                   title="Populations and expansion rates")

MAX_FINE_STEPS = 5000

layout = html.Div(id="pop-page", children=[
    html.H2("4 Populations and expansion rates"),
    ui.method_panel([
        ("panel_delineation.svg", "Population delineation: a high-cost path is removed"),
        ("panel_populations.svg", "Result: two separate populations A and B")],
        "To delineate populations, least-cost paths that exceed an **accumulated cost threshold** "
        "(first parameter) are removed from the result set. This separates populations that are connected only by "
        "paths of high accumulated cost.\n\n"
        "Expansion rates are analysed for populations with a certain level of spatio-temporal data coverage only. "
        "The data coverage is calculated as the median observation count per year, and you set the required level "
        "by setting the minimum median (**robust population definition**)."),
    ui.method_panel([
        ("panel_regression.svg", "Distance regression: circles of increasing distance around the first observation of "
                                 "a population"),
        ("panel_rates.svg", "Result: distance (km) against time for the populations A and B")],
        "To determine the **expansion rate** of a population, a distance regression approach is adopted: the Euclidean "
        "distance of each observation to the first observation (reference point) is calculated, and the cumulative "
        "maximum distance for each year is regressed against year. The slope of the regression line represents the "
        "expansion rate (km/year)."),
    dcc.Markdown("The sensitivity analysis below shows how varying the accumulated cost threshold and the robust "
                 "population definition impacts the delineation of populations and expansion rates. The ideal parameters "
                 "fall in a \"plateau\" with low sensitivity to parameter changes."),
    html.Div(id="pop-missing"),
    html.H3("Sensitivity analysis: overview"),
    dcc.Markdown(id="pop-coarse-text"),
    dcc.Graph(id="pop-coarse", config=figures.SENSITIVITY_GRAPH_CONFIG),
    html.Div(className="row", children=[
        # No debounce: the value counts with every keystroke, so a click right after typing uses what is shown
        html.Label("From"), dcc.Input(id="pop-from", type="number"),
        html.Label("to"), dcc.Input(id="pop-to", type="number"),
        html.Label("step"), dcc.Input(id="pop-step", type="number"),
        html.Button("Run high-resolution analysis", id="pop-rerun", disabled=True),
        html.Span(id="pop-rerun-hint", className="hint")]),
    html.Div(id="pop-rerun-progress"),
    html.Div(id="pop-fine-box", hidden=True, children=[
        html.H3("Sensitivity analysis: high resolution"),
        dcc.Markdown("Select the accumulated cost threshold to be applied by dragging the black bar, "
                     "or type the value below. Then click \"Show populations\"."),
        dcc.Graph(id="pop-fine", config=figures.SENSITIVITY_GRAPH_CONFIG),
        html.Div(className="row", children=[
            html.Label("Threshold"), dcc.Input(id="pop-threshold", type="number"),
            html.Label("Robust population definition: median observations per year above"),
            dcc.Input(id="pop-robust", type="number", value=10, min=0),
            html.Button("Show populations", id="pop-apply", disabled=True),
            html.Span(id="pop-apply-hint", className="hint")])]),
    dcc.Loading(html.Div(id="pop-result")),
    dcc.Store(id="pop-refresh"),
])


def load(job):
    """(cfg, coarse, fine, range); fine and range are None before the first high-resolution test."""
    cfg = jobs.config(job)
    folder = pipeline.current_paths_folder(cfg)
    coarse_csv = os.path.join(folder, "sensitivity_coarse.csv")
    if not os.path.exists(coarse_csv):
        raise FileNotFoundError("No sensitivity analysis yet: import observations and click 'Compute' on page 3.")
    fine, chosen = pipeline.latest_fine_sensitivity(folder)
    return cfg, pd.read_csv(coarse_csv), fine, chosen


def has_coarse_test(job):
    try:
        return os.path.exists(os.path.join(pipeline.current_paths_folder(jobs.config(job)), "sensitivity_coarse.csv"))
    except Exception:
        return False


def rerun_problem(start, end, step):
    """Why the high-resolution test cannot run with these values ("" if it can)."""
    if None in (start, end, step) or step <= 0 or end <= start:
        return "Please give from < to and a positive step."
    if (end - start) / step > MAX_FINE_STEPS:
        return f"More than {MAX_FINE_STEPS:,} steps: please choose a larger step."
    return ""


@callback(Output("pop-rerun", "disabled"), Output("pop-rerun-hint", "children"),
          Output("pop-apply", "disabled"), Output("pop-apply-hint", "children"),
          Input("pop-from", "value"), Input("pop-to", "value"), Input("pop-step", "value"),
          Input("pop-threshold", "value"), Input("pop-robust", "value"), Input("pop-missing", "children"),
          Input("task-state", "data"), State("job", "data"))
def buttons(start, end, step, threshold, robust, _, __, job):
    """Buttons are only active when their step can start; the hint says why not."""
    missing = "" if has_coarse_test(job) else "Please compute paths and the sensitivity analysis first (page 3)."
    rerun = ui.wait_hint(job) or missing or rerun_problem(start, end, step)
    apply = ui.wait_hint(job) or missing or (
        "Please set a threshold and a robust population definition." if threshold is None or robust is None else "")
    return bool(rerun), rerun, bool(apply), apply


def coarse_text(folder):
    """Explanation above the overview, with the step width it was computed in (from its manifest)."""
    step = pipeline.read_manifest(os.path.join(folder, "sensitivity_coarse.manifest.json"))["settings"]["step"]
    return (f"The overview varies the accumulated cost threshold in steps of `{step:g}` accumulated cost units. "
            "Choose the range for a high-resolution sensitivity analysis by dragging the two bars, or type the values "
            "below. Then click "
            "\"Run high-resolution analysis\".")


def proposed_step(start, end, cfg):
    return insights.nice_step((end - start) / cfg.sensitivity.fine_steps) if end > start else None


def sensitivity_figures(coarse, fine, threshold, bars):
    """Overview figure (with the range bars) and high-resolution figure (with the threshold bar; None without a test)."""
    range_bars = [(x, label, figures.BAR_COLOUR) for x, label in zip(bars, ("from", "to"))]
    coarse_fig = figures.sensitivity_figure(coarse, bars=range_bars)
    fine_fig = None
    if fine is not None:  # without a threshold yet, the bar starts at the left end
        x = float(fine["threshold"].min()) if threshold is None else threshold
        fine_fig = figures.sensitivity_figure(fine, bars=[(x, "threshold", figures.BAR_COLOUR)])
    return coarse_fig, fine_fig


@callback(Output("pop-missing", "children"), Output("pop-coarse-text", "children"), Output("pop-coarse", "figure"), Output("pop-fine", "figure"),
          Output("pop-fine-box", "hidden"), Output("pop-from", "value"),
          Output("pop-to", "value"), Output("pop-step", "value"), Output("pop-threshold", "value"),
          Output("pop-robust", "value"),
          Input("pop-page", "id"), Input("pop-refresh", "data"), State("job", "data"))
def show_tests(_, __, job):
    if not has_coarse_test(job):  # nothing to show yet: the hint next to the button says what to do
        return (None,) + (dash.no_update,) * 9
    try:
        cfg, coarse, fine, chosen = load(job)
    except Exception as e:
        return (ui.error(e),) + (dash.no_update,) * 9
    if chosen:
        start, end, step = chosen["from"], chosen["to"], chosen["step"]
    else:  # no range chosen yet: the bars start at the ends of the tested thresholds
        start, end = float(coarse["threshold"].min()), float(coarse["threshold"].max())
        step = proposed_step(start, end, cfg)
    robust = cfg.delineation.robust_definition
    threshold = cfg.delineation.threshold
    coarse_fig, fine_fig = sensitivity_figures(coarse, fine, threshold, (start, end))
    text = coarse_text(pipeline.current_paths_folder(cfg))
    return (None, text, coarse_fig, fine_fig or dash.no_update, fine is None, start, end, step, threshold, robust)


def _bar_dragged(relayout, i, old):
    """
    x of bar i after a drag ('old' if it was not dragged), or None if no bar was dragged. Plotly cannot restrict a
    drag to the x direction, so a bar can be tilted or moved up and down; the mean of its two ends is used, and
    _put_bar puts it upright again.
    """
    if not any(k.startswith(f"shapes[{i}].") for k in relayout or {}):
        return old
    xs = [relayout[k] for k in (f"shapes[{i}].x0", f"shapes[{i}].x1") if k in relayout]
    return float(np.mean(xs)) if xs else old


def _put_bar(fig, i, x):
    """Puts bar i of a figure Patch upright at x, across the whole height of the plot."""
    fig["layout"]["shapes"][i].update(x0=x, x1=x, y0=0, y1=1)


@callback(Output("pop-from", "value", allow_duplicate=True), Output("pop-to", "value", allow_duplicate=True),
          Output("pop-step", "value", allow_duplicate=True), Output("pop-coarse", "figure", allow_duplicate=True),
          Input("pop-coarse", "relayoutData"), State("pop-from", "value"), State("pop-to", "value"),
          State("job", "data"), prevent_initial_call=True)
def bars_moved(relayout, start, end, job):
    """
    A range bar was dragged: takes over its position, clamped to the tested thresholds and rounded to 3 significant
    digits, puts both bars back upright and proposes a step.
    """
    moved = [_bar_dragged(relayout, i, old) for i, old in enumerate((start, end))]
    if moved == [start, end]:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update
    cfg, coarse, _, _ = load(job)
    lo, hi = float(coarse["threshold"].min()), float(coarse["threshold"].max())
    start, end = sorted(min(max(float(insights.fmt(x)), lo), hi) for x in moved)
    fig = Patch()
    _put_bar(fig, 0, start)
    _put_bar(fig, 1, end)
    return start, end, proposed_step(start, end, cfg), fig


@callback(Output("pop-coarse", "figure", allow_duplicate=True), Input("pop-from", "value"), Input("pop-to", "value"),
          prevent_initial_call=True)
def move_bars(start, end):
    """Puts the bars at the values in the From and to fields."""
    fig = Patch()
    for i, x in enumerate((start, end)):
        if x is not None:
            _put_bar(fig, i, x)
    return fig


@callback(Output("status-fine", "data", allow_duplicate=True), Output("task-poll", "interval", allow_duplicate=True),
          Output("pop-rerun-progress", "children", allow_duplicate=True), Input("pop-rerun", "n_clicks"),
          State("pop-from", "value"), State("pop-to", "value"), State("pop-step", "value"), State("job", "data"),
          prevent_initial_call=True)
def rerun(n_clicks, start, end, step, job):
    """Starts the high-resolution sensitivity analysis as a task (webapp/tasks.py)."""
    if not n_clicks:  # Dash also calls this when the page opens (its outputs are outside the page)
        return dash.no_update, dash.no_update, dash.no_update
    try:
        problem = rerun_problem(start, end, step)  # the button is greyed out then; checked again
        if problem:
            raise ValueError(problem)
        tasks.start(job, "fine", {"from": float(start), "to": float(end), "step": float(step)})
    except (ValueError, jobs.Busy) as e:
        return dash.no_update, dash.no_update, ui.error(e)
    return tasks.status(job, "fine"), tasks.POLL_RUNNING_MS, None


@callback(Output("pop-rerun-progress", "children"), Input("status-fine", "data"), State("job", "data"))
def show_rerun(_, job):
    """The state of the high-resolution sensitivity analysis (also after reloading the page)."""
    status = tasks.status(job, "fine") if jobs.exists(job) else None
    state = (status or {}).get("state")
    if state == "running":
        return ui.busy(status["message"], status.get("done"), status.get("total"))
    if state == "error":
        return ui.flat(ui.error(status["message"]), ui.log_box(status.get("log")))
    return None


@callback(Output("pop-refresh", "data"), Input("status-fine", "data"), prevent_initial_call=True)
def rerun_finished(status):
    """Shows the new high-resolution figure when the task has just finished (show_tests reads it from disk)."""
    return status["updated"] if (status or {}).get("state") == "done" else dash.no_update


@callback(Output("pop-threshold", "value", allow_duplicate=True), Output("pop-fine", "figure", allow_duplicate=True),
          Input("pop-fine", "relayoutData"), State("pop-threshold", "value"), State("job", "data"),
          prevent_initial_call=True)
def threshold_bar_moved(relayout, threshold, job):
    """
    The threshold bar was dragged: takes over the nearest threshold of the high-resolution test (so it stays within
    the tested range) and puts the bar back upright there.
    """
    x = _bar_dragged(relayout, 0, None)
    if x is None:
        return dash.no_update, dash.no_update
    _, _, fine, _ = load(job)
    tested = fine["threshold"].unique()
    threshold = round(float(tested[np.argmin(np.abs(tested - x))]), 10)
    fig = Patch()
    _put_bar(fig, 0, threshold)
    return threshold, fig


@callback(Output("pop-fine", "figure", allow_duplicate=True), Input("pop-threshold", "value"),
          State("pop-fine-box", "hidden"), prevent_initial_call=True)
def move_threshold_bar(threshold, no_fine):
    """Puts the threshold bar at the value in the Threshold field."""
    if no_fine or threshold is None:
        return dash.no_update
    fig = Patch()
    _put_bar(fig, 0, threshold)
    return fig


@callback(Output("pop-threshold", "value", allow_duplicate=True), Input("pop-fine", "clickData"),
          Input("pop-coarse", "clickData"), prevent_initial_call=True)
def take_threshold(fine_click, coarse_click):
    click = fine_click if dash.ctx.triggered_id == "pop-fine" else coarse_click
    return round(click["points"][0]["x"], 10) if click else dash.no_update


@callback(Output("pop-result", "children"), Output("pop-fine", "figure", allow_duplicate=True),
          Output("pop-coarse", "figure", allow_duplicate=True),
          Input("pop-apply", "n_clicks"), State("pop-threshold", "value"), State("pop-robust", "value"),
          State("pop-from", "value"), State("pop-to", "value"), State("job", "data"), prevent_initial_call=True)
def apply(_, threshold, robust, start, end, job):
    if threshold is None or robust is None:
        return ui.error("Please set a threshold and a robust population definition."), dash.no_update, dash.no_update
    try:
        cfg, coarse, fine, chosen = load(job)
        log = ui.Log()
        delin = pipeline.delineate(cfg, float(threshold), float(robust), log=log)
        data = pipeline.load_delineation(delin)
    except Exception as e:
        return ui.error(e), dash.no_update, dash.no_update
    jobs.write_config(job, {"delineation": {"threshold": float(threshold), "robust_definition": float(robust)}})
    tasks.clear(job, "export")  # its zip file belongs to the previous threshold
    sens = coarse if fine is None else fine
    checks = insights.delineation_checks(data) + insights.sensitivity_checks(sens, float(threshold))
    rates = data["rates"]
    table = population_table(rates[rates["robust"]]).drop(columns="type")
    table["population"] = table["population"].str.removesuffix(" *")
    coarse_fig, fine_fig = sensitivity_figures(coarse, fine, float(threshold), (start, end))
    return (ui.flat(html.P(f"Threshold {threshold:g} (Q{data['threshold_quantile']:.3f}): "
                    f"{len(data['paths_grouped'])} of {len(data['paths'])} paths kept."),
             *ui.messages(checks),
             dcc.Graph(figure=figures.populations_map(data)),
             dash_table.DataTable(data=table.to_dict("records"), columns=[{"name": c, "id": c} for c in table.columns],
                                  sort_action="native", page_size=15, style_table={"overflowX": "auto"},
                                  style_cell={"fontSize": 13, "padding": "3px 8px"})
             if len(table) else html.P("No population is robust at this setting, so there is no table of "
                                       "expansion rates."),
             dcc.Link("Next: 5 Export →", href="/export", className="next")),
            fine_fig or dash.no_update, coarse_fig)
