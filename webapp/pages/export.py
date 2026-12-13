"""Page 5: download the results of the chosen threshold as one zip file."""
import dash
from dash import Input, Output, State, callback, dcc, html

from webapp import jobs, tasks, ui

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
])


def missing(job):
    """Why the export cannot start ("" if it can)."""
    if not jobs.exists(job):
        return "This session has expired. Please reload the page."
    if "threshold" not in jobs.read_settings(job).get("delineation", {}):
        return "Please choose a threshold first (page 4, 'Show populations')."
    return ui.wait_hint(job)


@callback(Output("exp-build", "disabled"), Output("exp-hint", "children"),
          Input("exp-page", "id"), Input("task-state", "data"), State("job", "data"))
def button(_, __, job):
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


@callback(Output("status-export", "data", allow_duplicate=True), Output("task-poll", "interval", allow_duplicate=True),
          Output("exp-result", "children", allow_duplicate=True), Input("exp-build", "n_clicks"), State("job", "data"),
          prevent_initial_call=True)
def build(n_clicks, job):
    """Starts the export as a task (webapp/tasks.py); the zip file is then downloaded with a plain link."""
    if not n_clicks:  # Dash also calls this when the page opens (its outputs are outside the page)
        return dash.no_update, dash.no_update, dash.no_update
    try:
        if missing(job):  # the button is greyed out then; checked again
            raise ValueError(missing(job))
        tasks.start(job, "export")
    except (ValueError, jobs.Busy) as e:
        return dash.no_update, dash.no_update, ui.error(e)
    return tasks.status(job, "export"), tasks.POLL_RUNNING_MS, None


@callback(Output("exp-result", "children"), Output("exp-progress", "children"), Input("status-export", "data"),
          State("job", "data"))
def show_build(_, job):
    """The state of the export (also after reloading the page), with the download link when it is done."""
    status = tasks.status(job, "export") if jobs.exists(job) else None
    state = (status or {}).get("state")
    if state == "running":
        return None, ui.busy(status["message"])
    if state == "done":
        return ui.flat(ui.messages([("ok", status["message"])]),
                       html.A("Download zip file", href=dash.get_relative_path(f"/download/{job}"), className="next", id="exp-link"),
                       ui.log_box(status.get("log"))), None
    if state == "error":
        return ui.flat(ui.error(status["message"]), ui.log_box(status.get("log"))), None
    return None, None
