"""
Web app of bioinvasionanalysis (Dash, multi-page). Start locally with: python -m webapp
Each page is one module in webapp/pages with its layout and callbacks; all computations go through
bioinvasion.pipeline, the same code as cli.py.
"""
import os

import dash
import flask
from dash import Dash, Input, Output, State, dcc, html

from webapp import jobs, tasks, ui

os.makedirs(jobs.JOBS_DIR, exist_ok=True)

app = Dash(__name__, use_pages=True, suppress_callback_exceptions=True, title="Bioinvasion analysis")
server = app.server  # for gunicorn: gunicorn webapp.app:server

app.layout = html.Div([
    dcc.Location(id="url"),
    dcc.Store(id="job", storage_type="session"),
    # State of the long tasks (webapp/tasks.py), read from the job folder. status-<task>: the status of one task, for
    # its page; task-state: {task: state} of all tasks, for the buttons of all pages. The interval never stops, so a
    # lost request (e.g. a 502 of the Hugging Face proxy) is simply repeated with the next one.
    *[dcc.Store(id=f"status-{task}") for task in tasks.TASKS], dcc.Store(id="task-state"),
    dcc.Interval(id="task-poll", interval=tasks.POLL_IDLE_MS),
    dcc.Location(id="task-nav", refresh="callback-nav"),
    html.Header([
        html.H1("Bioinvasion analysis"),
        html.P(["Analyse the expansion dynamics of non-native species with sequential least-cost modelling, following ",
                ui.paper_link(),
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


@dash.callback(*[Output(f"status-{task}", "data") for task in tasks.TASKS], Output("task-state", "data"),
               Output("task-poll", "interval"), Output("task-nav", "pathname"),
               Input("task-poll", "n_intervals"), Input("job", "data"), Input("url", "pathname"),
               *[State(f"status-{task}", "data") for task in tasks.TASKS], State("task-state", "data"))
def poll_tasks(_, job, pathname, *old):
    """
    Reads the task states from the job folder (stores are only updated when something changed). Polls every second
    while a task runs, otherwise every few seconds. Opens page 4 when the computation has just finished.
    """
    if not jobs.exists(job):
        return (None,) * len(tasks.TASKS) + (None, tasks.POLL_IDLE_MS, dash.no_update)
    *old_status, old_state = old
    new = [tasks.status(job, task) for task in tasks.TASKS]
    state = {task: s["state"] for task, s in zip(tasks.TASKS, new) if s}
    running = "running" in state.values()
    compute = tasks.TASKS.index("compute")
    finished = (old_status[compute] or {}).get("state") == "running" and (new[compute] or {}).get("state") == "done"
    return (*[dash.no_update if s == o else s for s, o in zip(new, old_status)],
            dash.no_update if state == old_state else state,
            tasks.POLL_RUNNING_MS if running else tasks.POLL_IDLE_MS,
            "/populations" if finished and pathname == tasks.PAGES["compute"][0] else dash.no_update)


@dash.callback(Output("task-banner", "children"), *[Input(f"status-{task}", "data") for task in tasks.TASKS],
               Input("url", "pathname"))
def task_banner(*args):
    """On the other pages: shows that a task is running, with a link to its page."""
    *status, pathname = args
    for task, s in zip(tasks.TASKS, status):
        path, name = tasks.PAGES[task]
        if s and s["state"] == "running" and pathname != path:
            return html.Div([ui.busy(f"{tasks.LABELS[task]}: {s['message']}", s.get("done"), s.get("total")),
                             dcc.Link(name, href=path)], className="banner")
    return None


@server.route("/download/<job>")
def download_zip(job):
    """The zip file of the export task (page 5), as a plain link: does not depend on a Dash callback reply."""
    status = tasks.status(job, "export") or {}  # None for an invalid or expired job
    path = status.get("file")
    if status.get("state") != "done" or not path or not os.path.isfile(path):
        flask.abort(404)
    if os.path.commonpath([os.path.realpath(path), os.path.realpath(jobs.job_dir(job))]) != os.path.realpath(jobs.job_dir(job)):
        flask.abort(404)  # only files of the job itself
    return flask.send_file(path, as_attachment=True, download_name="bioinvasion_results.zip")
