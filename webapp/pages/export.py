"""Page 5: download the results of the chosen threshold as one zip file."""
import dash
from dash import Input, Output, State, callback, dcc, html

from bioinvasion import pipeline
from webapp import jobs, ui

dash.register_page(__name__, path="/export", order=5, name="5 Export", title="Export")

layout = html.Div(id="exp-page", children=[
    html.H2("5 Export"),
    html.Div(id="exp-current"),
    dcc.Markdown("The zip file contains:\n - populations and paths (GeoPackage), \n - expansion rates and cumulative distances "
                 "(CSV), \n - the sensitivity analyses (CSV), \n - the figures and tables, \n - one map per year end (PNG), "
                 "\n - `settings.txt` with all settings and numbers in words, "
                 "\n - the import report, \n - the manifests, \n - and `project.toml`, with which the "
                 "analysis can be repeated on your computer (`python cli.py export <folder>`)."),
    html.Div(className="row", children=[html.Button("Create zip file", id="exp-build", disabled=True),
                                        html.Span(id="exp-hint", className="hint")]),
    html.Div(id="exp-progress"),
    html.Div(id="exp-result"),
    dcc.Download(id="exp-download"),
])


def missing(job):
    """Why the export cannot start ("" if it can)."""
    if not jobs.exists(job):
        return "This session has expired. Please reload the page."
    if "threshold" not in jobs.read_settings(job).get("delineation", {}):
        return "Please choose a threshold first (page 4, 'Show populations')."
    return ui.wait_hint(job)


@callback(Output("exp-build", "disabled", allow_duplicate=True), Output("exp-hint", "children"),
          Input("exp-page", "id"), Input("status-download", "data"), Input("status-compute", "data"),
          State("job", "data"), prevent_initial_call="initial_duplicate")
def button(_, __, ___, job):
    problem = missing(job)
    return bool(problem), problem


@callback(Output("exp-current", "children"), Input("exp-page", "id"), State("job", "data"))
def current(_, job):
    try:
        d = jobs.read_settings(job).get("delineation", {})
    except ValueError as e:
        return ui.error(e)
    if "threshold" not in d:
        return None  # the reason is shown next to the greyed-out button
    return ui.messages([("info", f"Your settings: Accumulated cost threshold **{d['threshold']:g}**, robust population definition: median observations per "
                                 f"year above **{d.get('robust_definition', 10):g}**.")])


@callback(Output("exp-download", "data"), Output("exp-result", "children"), Input("exp-build", "n_clicks"),
          State("job", "data"), background=True, progress=[Output("exp-progress", "children")],
          running=[(Output("exp-build", "disabled"), True, False)], prevent_initial_call=True)
def build(set_progress, _, job):
    if missing(job):  # the button is greyed out then; checked again
        return dash.no_update, ui.error(missing(job))
    set_progress(ui.busy("Creating figures, tables and year maps..."))
    log = ui.Log()
    try:
        zip_path = pipeline.export(jobs.config(job), log=log)
    except Exception as e:
        set_progress(None)
        return dash.no_update, ui.flat(ui.error(e), ui.log_box(log))
    set_progress(None)
    return dcc.send_file(zip_path, filename="bioinvasion_results.zip"), ui.log_box(log)
