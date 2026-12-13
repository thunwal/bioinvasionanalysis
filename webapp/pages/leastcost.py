"""Page 3: choose the years to analyse, then compute the least-cost paths and the sensitivity analysis."""
import dash
from dash import Input, Output, State, callback, dcc, html

from webapp import jobs, tasks, ui

dash.register_page(__name__, path="/leastcost", order=3, name="3 Least-cost modelling", title="Least-cost modelling")

layout = html.Div(id="lcp-page", children=[
    html.H2("3 Least-cost modelling"),
    ui.method_panel(
        [("panel_leastcost.svg", "Sequential least-cost modelling: arrows connect each observation to an earlier one")],
        "In annual time steps, each observation is linked to the observation that is the least costly to reach. "
        "A sensitivity analysis is then performed for the parameters that you will specify in the next step.\n\n"
        "This can take several minutes."),
    html.H3("Years to analyse"),
    dcc.Markdown("Empty = from the first to the last year in the data."),
    html.Div(className="row", children=[
        html.Label("From"), dcc.Input(id="lcp-start", type="number", step=1, debounce=True, placeholder="first year"),
        html.Label("to"), dcc.Input(id="lcp-end", type="number", step=1, debounce=True, placeholder="last year"),
        html.Span(id="lcp-years-saved")]),
    html.H3("Compute"),
    html.Div(className="row", children=[
        html.Button("Compute paths and sensitivity analysis", id="lcp-compute", disabled=True),
        html.Span(id="lcp-compute-hint", className="hint")]),
    html.Div(id="lcp-compute-progress"),
    html.Div(id="lcp-compute-result"),
])


@callback(Output("lcp-start", "value"), Output("lcp-end", "value"), Input("lcp-page", "id"), State("job", "data"))
def show_settings(_, job):
    """Shows the current years when the page is opened again."""
    try:
        data = jobs.read_settings(job).get("data", {})
    except ValueError:
        return None, None
    return data.get("start_year"), data.get("end_year")


@callback(Output("lcp-compute-result", "children"), Output("lcp-compute-progress", "children"),
          Input("status-compute", "data"), State("job", "data"))
def show_compute(_, job):
    """The state of the computation (also after reloading the page)."""
    status = tasks.status(job, "compute") if jobs.exists(job) else None
    state = (status or {}).get("state")
    if state == "running":
        return None, ui.busy(status["message"], status.get("done"), status.get("total"))
    if state == "done":
        return ui.flat(ui.messages([("ok", status["message"])]), ui.log_box(status.get("log")),
                       dcc.Link("Next: 4 Populations and expansion rates →", href="/populations", className="next")), None
    if state == "error":
        return ui.flat(ui.error(status["message"]), ui.log_box(status.get("log"))), None
    return None, None


@callback(Output("lcp-compute", "disabled"), Output("lcp-compute-hint", "children"), Output("lcp-start", "disabled"),
          Output("lcp-end", "disabled"), Input("task-state", "data"),
          State("job", "data"))
def buttons(_, job):
    """The button is only active when the computation can start; the hint says why not."""
    if not jobs.exists(job):
        return True, "", True, True
    running = tasks.active(job)
    if running:
        return True, f"Please wait until the {tasks.LABELS[running]} is finished.", True, True
    if not jobs.has_presence(job):
        return True, "Please import observations first (page 2).", False, False
    return False, "", False, False


@callback(Output("lcp-years-saved", "children"), Input("lcp-start", "value"), Input("lcp-end", "value"),
          State("job", "data"), prevent_initial_call=True)
def years(start, end, job):
    save_years(job, start, end)
    return "Saved." if start or end else ""


def save_years(job, start, end):
    jobs.write_config(job, {"data": {"start_year": int(start) if start else None,
                                     "end_year": int(end) if end else None}})


@callback(Output("status-compute", "data", allow_duplicate=True), Output("task-poll", "interval", allow_duplicate=True),
          Output("lcp-compute-result", "children", allow_duplicate=True), Input("lcp-compute", "n_clicks"),
          State("lcp-start", "value"), State("lcp-end", "value"), State("job", "data"), prevent_initial_call=True)
def compute(n_clicks, start, end, job):
    """Starts paths and sensitivity analysis as a task (webapp/tasks.py); page 4 opens when it is done."""
    if not n_clicks:  # Dash also calls this when the page opens (its outputs are outside the page)
        return dash.no_update, dash.no_update, dash.no_update
    try:
        # Checked before the settings: without an import, [data] is incomplete and its validation message misleads.
        if not jobs.has_presence(job):
            raise ValueError("Please import observations first (page 2).")
        save_years(job, start, end)  # also here: the click can reach the server before the years() callback
        jobs.config(job)
        tasks.start(job, "compute")
    except (ValueError, jobs.Busy) as e:
        return dash.no_update, dash.no_update, ui.error(e)
    return tasks.status(job, "compute"), tasks.POLL_RUNNING_MS, None
