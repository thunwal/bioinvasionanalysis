"""
Web app of bioinvasionanalysis (Dash, multi-page). Start locally with: python -m webapp
Each page is one module in webapp/pages with its layout and callbacks; all computations go through
bioinvasion.pipeline, the same code as cli.py.
"""
import os

import dash
import diskcache
from dash import Dash, DiskcacheManager, Input, Output, State, dcc, html

from webapp import jobs, tasks, ui

os.makedirs(jobs.JOBS_DIR, exist_ok=True)
cache = diskcache.Cache(os.path.join(jobs.JOBS_DIR, "_callback_cache"))

app = Dash(__name__, use_pages=True, background_callback_manager=DiskcacheManager(cache),
           suppress_callback_exceptions=True, title="Bioinvasion analysis")
server = app.server  # for gunicorn: gunicorn webapp.app:server

app.layout = html.Div([
    dcc.Location(id="url"),
    dcc.Store(id="job", storage_type="session"),
    # State of the long tasks (webapp/tasks.py), read from the job folder every second while one is running
    dcc.Store(id="status-download"), dcc.Store(id="status-compute"),
    dcc.Interval(id="task-poll", interval=1000, disabled=True),
    dcc.Location(id="task-nav", refresh="callback-nav"),
    html.Header([
        html.H1("Bioinvasion analysis"),
        html.P(["Expansion dynamics of non-native species with sequential least-cost modelling, following ",
                html.A("Rohrbach et al. (2025)", href="https://doi.org/10.1007/s10980-025-02188-9", target="_blank"),
                ". Results of a session are kept for 24 hours. ",
                html.A("Reset session.", id="reset-session", href="#", title="Delete all files and results of this "
                       "session and start over")]),
        html.Nav([dcc.Link(page["name"], href=page["relative_path"], className="nav-link")
                  for page in dash.page_registry.values()]),
    ]),
    html.Div(id="task-banner"),
    html.Main(dash.page_container),
])


@dash.callback(Output("job", "data"), Input("url", "pathname"), State("job", "data"))
def ensure_job(_, job):
    """Every browser session (tab) gets its own job folder."""
    if job and jobs.exists(job):
        return dash.no_update
    return jobs.new_job()


@dash.callback(Output("url", "href"), Input("reset-session", "n_clicks"), State("job", "data"),
               prevent_initial_call=True)
def reset_session(_, job):
    """Deletes the job folder and reloads the start page; ensure_job then creates a new job."""
    if jobs.exists(job):
        jobs.delete(job)
    return "/"


@dash.callback(Output("status-download", "data"), Output("status-compute", "data"), Output("task-poll", "disabled"),
               Output("task-nav", "pathname"), Input("task-poll", "n_intervals"), Input("job", "data"),
               Input("url", "pathname"), State("status-download", "data"), State("status-compute", "data"))
def poll_tasks(_, job, pathname, old_download, old_compute):
    """
    Reads the task states from the job folder (stores are only updated when something changed). Polling stops when no
    task is running; the pages start it again with a task. Opens page 3 when the computation has just finished.
    """
    if not jobs.exists(job):
        return None, None, True, dash.no_update
    download, compute = tasks.status(job, "download"), tasks.status(job, "compute")
    running = any(s and s["state"] == "running" for s in (download, compute))
    finished = (old_compute or {}).get("state") == "running" and (compute or {}).get("state") == "done"
    return (dash.no_update if download == old_download else download,
            dash.no_update if compute == old_compute else compute,
            not running, "/thresholds" if finished and pathname == "/observations" else dash.no_update)


@dash.callback(Output("task-banner", "children"), Input("status-download", "data"), Input("status-compute", "data"),
               Input("url", "pathname"))
def task_banner(download, compute, pathname):
    """On the other pages: shows that a task of page 2 is running."""
    for task, s in (("download", download), ("compute", compute)):
        if s and s["state"] == "running" and pathname != "/observations":
            return html.Div([ui.busy(f"{tasks.LABELS[task]}: {s['message']}", s.get("done"), s.get("total")),
                             dcc.Link("2 Observation data", href="/observations")], className="banner")
    return None
