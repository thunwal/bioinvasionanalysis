"""Page 2: import the observations (CSV, GeoPackage or iNaturalist), then compute paths and the sensitivity test."""
import os

import dash
import geopandas as gpd
from dash import Input, Output, State, callback, dcc, html

from bioinvasion import pipeline
from bioinvasion.sources.files import InvalidPresenceData, gpkg_layers
from webapp import figures, jobs, tasks, ui

dash.register_page(__name__, path="/observations", order=2, name="2 Observation data", title="Observations")

CSV_SPEC = ("**CSV**: UTF-8 encoded, comma or semicolon separated.\n - Required columns: `longitude`, "
            "`latitude` (WGS84 decimal degrees) and `year` (integer)\n"
            "- Optional columns: `location` (e.g. country; used to name the populations, e.g. \"France 2008\"), `source`, "
            "`source_id`.\n\n **GeoPackage**: one point layer with a defined coordinate "
            "reference system.\n - Required column: `year` (integer).\n - Optional columns: `location`, `source`, `source_id`.\n\n"
            "Additional columns or layers are ignored.\n")

layout = html.Div(id="obs-page", children=[
    html.H2("2 Observation data"),
    ui.method_panel(
        [("panel_observations.svg", "Map of observations of Megachile sculpturalis in Europe")],
        "The observation data consist of the locations where the species was observed, each with the year of the "
        "observation. Upload your own file, or download observations from iNaturalist."),
    dcc.Tabs(id="obs-tabs", value="file", children=[
        dcc.Tab(label="Upload a file", value="file", children=[
            dcc.Markdown(CSV_SPEC),
            dcc.Upload(id="obs-upload", children=html.Div(["Drop a CSV or GeoPackage here or ", html.A("choose a file")]),
                       className="upload", accept=".csv,.gpkg", max_size=jobs.MAX_UPLOAD_MB * 1_000_000),
            html.Div(id="obs-layer-box", hidden=True, children=[
                html.Label("The GeoPackage has several layers. Layer:"),
                dcc.Dropdown(id="obs-layer"),
                html.Button("Import this layer", id="obs-layer-import", disabled=True)]),
        ]),
        dcc.Tab(label="Download from iNaturalist", value="inat", children=[
            dcc.Markdown("Downloads all observations of a taxon within the extent of the cost surface (page 1). "
                         "iNaturalist allows about one request per second, so this can take a few minutes. "
                         f"At most {jobs.MAX_OBSERVATIONS:,} observations."),
            html.Label("Taxon (scientific name or iNaturalist taxon ID)"),
            dcc.Input(id="inat-taxon", type="text", placeholder="e.g. Megachile sculpturalis"),
            dcc.Checklist(id="inat-options", value=["research"], options=[
                {"label": "Research grade only (identification confirmed by the community)", "value": "research"},
                {"label": "Include observations with obscured coordinates (randomised by up to ~20 km)",
                 "value": "obscured"}]),
            html.Label("Exclude observations with a positional accuracy worse than (m; empty = no limit)"),
            dcc.Input(id="inat-accuracy", type="number", min=1, placeholder="no limit"),
            html.Div(className="row", style={"marginTop": "12px"}, children=[
                html.Button("Download", id="inat-download", disabled=True), html.Span(id="inat-hint", className="hint")]),
            html.Div(id="inat-progress"),
        ]),
    ]),
    html.Div(id="obs-result"),
    html.H3("Years to analyse"),
    dcc.Markdown("Empty = from the first to the last year in the data."),
    html.Div(className="row", children=[
        html.Label("From"), dcc.Input(id="obs-start", type="number", step=1, debounce=True, placeholder="first year"),
        html.Label("to"), dcc.Input(id="obs-end", type="number", step=1, debounce=True, placeholder="last year"),
        html.Span(id="obs-years-saved")]),
    html.H3("Compute"),
    ui.method_panel(
        [("panel_leastcost.svg", "Sequential least-cost modelling: arrows connect each observation to an earlier one")],
        "Prepares the input data by removing observations outside the cost surface or on NoData cells, "
        "keeping only the earliest observation per cell, and connects each observation to an earlier one by a "
        "least-cost path. Then runs a sensitivity analysis for the parameters needed in the next step.\n\n"
        "This can take several minutes."),
    html.Div(className="row", children=[
        html.Button("Compute paths and sensitivity test", id="obs-compute", disabled=True),
        html.Span(id="obs-compute-hint", className="hint")]),
    html.Div(id="obs-compute-progress"),
    html.Div(id="obs-compute-result"),
])


def show_presence(job, report=None):
    folder = jobs.job_dir(job)
    gdf = gpd.read_file(pipeline.presence_path(jobs.config(job)), layer="presence")
    if report is None:
        path = os.path.join(folder, "presence", "import_report.txt")
        report = open(path, encoding="utf-8").read().splitlines() if os.path.exists(path) else []
    return ui.flat(ui.messages([("ok", "  \n".join(report))]),
                   dcc.Graph(figure=figures.observations_map(gdf)), dcc.Graph(figure=figures.observations_per_year(gdf)))


def has_presence(job):
    return os.path.exists(os.path.join(jobs.job_dir(job), "presence", "presence.gpkg"))


def import_now(job, changes):
    """Writes the data settings and imports a file. Returns the page content."""
    if tasks.active(job):
        return ui.error(f"Please wait until the {tasks.LABELS[tasks.active(job)]} is finished.")
    jobs.write_config(job, {"data": changes})
    tasks.clear(job, "compute")  # its results belong to the previous observations
    tasks.clear(job, "download")
    try:
        jobs.import_observations(job, log=ui.Log())
    except (InvalidPresenceData, ValueError) as e:
        return ui.error(f"Import stopped: {e}")
    return show_presence(job)


@callback(Output("obs-start", "value"), Output("obs-end", "value"), Output("obs-tabs", "value"),
          Output("inat-taxon", "value"), Output("inat-options", "value"), Output("inat-accuracy", "value"),
          Input("obs-page", "id"), State("job", "data"))
def show_settings(_, job):
    """Shows the current settings when the page is opened again, on the tab they came from."""
    try:
        data = jobs.read_settings(job).get("data", {})
    except ValueError:
        return None, None, "file", None, ["research"], None
    tab = "inat" if data.get("source") == "inaturalist" else "file"
    options = ([o for o, key in (("research", "research_grade_only"), ("obscured", "include_obscured"))
                if data.get(key, key == "research_grade_only")])
    return (data.get("start_year"), data.get("end_year"), tab, data.get("taxon"), options,
            data.get("max_positional_accuracy_m"))


@callback(Output("obs-result", "children", allow_duplicate=True), Output("inat-progress", "children"),
          Input("status-download", "data"), State("job", "data"), prevent_initial_call="initial_duplicate")
def show_download(_, job):
    """The imported observations, or the state of the iNaturalist download (also after reloading the page)."""
    if not jobs.exists(job):
        return None, None
    status = tasks.status(job, "download")
    state = (status or {}).get("state")
    if state == "running":
        return None, ui.busy(status["message"], status.get("done"), status.get("total"))
    progress = None
    if state == "error":
        resumable = os.path.exists(os.path.join(jobs.job_dir(job), "presence", "inaturalist_partial.jsonl"))
        progress = ui.flat(ui.error(status["message"] + (" Click Download to continue where it stopped."
                                                         if resumable else "")), ui.log_box(status.get("log")))
    return (show_presence(job) if has_presence(job) else None), progress


@callback(Output("obs-compute-result", "children"), Output("obs-compute-progress", "children"),
          Input("status-compute", "data"), State("job", "data"))
def show_compute(_, job):
    """The state of the computation (also after reloading the page)."""
    status = tasks.status(job, "compute") if jobs.exists(job) else None
    state = (status or {}).get("state")
    if state == "running":
        return None, ui.busy(status["message"], status.get("done"), status.get("total"))
    if state == "done":
        return ui.flat(ui.messages([("ok", status["message"])]), ui.log_box(status.get("log")),
                       dcc.Link("Next: 3 Parameters →", href="/thresholds", className="next")), None
    if state == "error":
        return ui.flat(ui.error(status["message"]), ui.log_box(status.get("log"))), None
    return None, None


@callback(Output("inat-download", "disabled"), Output("inat-hint", "children"), Output("obs-compute", "disabled"),
          Output("obs-compute-hint", "children"), Output("obs-upload", "disabled"),
          Output("obs-layer-import", "disabled"), Output("obs-start", "disabled"), Output("obs-end", "disabled"),
          Input("status-download", "data"), Input("status-compute", "data"), Input("inat-taxon", "value"),
          Input("obs-result", "children"), Input("obs-layer", "value"), State("job", "data"))
def buttons(_, __, taxon, ___, layer, job):
    """Buttons are only active when their step can start; the hint says why not."""
    if not jobs.exists(job):
        return True, "", True, "", True, True, True, True
    running = tasks.active(job)
    if running:
        wait = f"Please wait until the {tasks.LABELS[running]} is finished."
        return True, wait, True, wait, True, True, True, True
    if not jobs.read_settings(job).get("cost", {}).get("file"):
        inat = "Please choose the cost surface first (page 1): it defines the area to download."
    else:
        inat = "" if taxon and str(taxon).strip() else "Please enter a taxon."
    data = "" if has_presence(job) else "Please import observations first."
    return bool(inat), inat, bool(data), data, False, not layer, False, False


@callback(Output("obs-result", "children", allow_duplicate=True), Output("obs-layer-box", "hidden"),
          Output("obs-layer", "options"), Input("obs-upload", "contents"), State("obs-upload", "filename"),
          State("job", "data"), prevent_initial_call=True)
def upload(contents, filename, job):
    if not contents:
        return dash.no_update, dash.no_update, dash.no_update
    try:
        rel = ui.save_upload(job, contents, filename, "upload")
    except ValueError as e:
        return ui.error(e), True, []
    if rel.lower().endswith(".gpkg"):
        layers = gpkg_layers(os.path.join(jobs.job_dir(job), rel))
        if len(layers) > 1:
            jobs.write_config(job, {"data": {"source": "gpkg", "file": rel, "layer": None}})
            return None, False, layers
        return import_now(job, {"source": "gpkg", "file": rel, "layer": None, "taxon": None}), True, []
    return import_now(job, {"source": "csv", "file": rel, "layer": None, "taxon": None}), True, []


@callback(Output("obs-result", "children", allow_duplicate=True), Input("obs-layer-import", "n_clicks"),
          State("obs-layer", "value"), State("job", "data"), prevent_initial_call=True)
def import_layer(_, layer, job):
    if not layer:
        return ui.error("Please choose a layer.")
    return import_now(job, {"layer": layer})


@callback(Output("status-download", "data", allow_duplicate=True), Output("task-poll", "disabled", allow_duplicate=True),
          Output("inat-progress", "children", allow_duplicate=True), Input("inat-download", "n_clicks"),
          State("inat-taxon", "value"), State("inat-options", "value"), State("inat-accuracy", "value"),
          State("job", "data"), prevent_initial_call=True)
def download(n_clicks, taxon, options, accuracy, job):
    """Starts the download as a task (webapp/tasks.py); an interrupted download with the same query continues."""
    if not n_clicks:  # Dash also calls this when the page opens (its outputs are outside the page)
        return dash.no_update, dash.no_update, dash.no_update
    try:
        if tasks.active(job):
            raise jobs.Busy(f"Please wait until the {tasks.LABELS[tasks.active(job)]} is finished.")
        jobs.write_config(job, {"data": {"source": "inaturalist", "taxon": str(taxon or "").strip(), "file": None,
                                         "layer": None, "research_grade_only": "research" in options,
                                         "include_obscured": "obscured" in options,
                                         "max_positional_accuracy_m": float(accuracy) if accuracy else None}})
        cfg = jobs.config(job)
        if os.path.exists(pipeline.presence_path(cfg)):
            os.remove(pipeline.presence_path(cfg))  # the previous observations are replaced
        tasks.clear(job, "compute")  # its results belong to the previous observations
        tasks.start(job, "download")
    except (ValueError, jobs.Busy) as e:
        return dash.no_update, dash.no_update, ui.error(e)
    return tasks.status(job, "download"), False, dash.no_update


@callback(Output("obs-years-saved", "children"), Input("obs-start", "value"), Input("obs-end", "value"),
          State("job", "data"), prevent_initial_call=True)
def years(start, end, job):
    jobs.write_config(job, {"data": {"start_year": int(start) if start else None,
                                     "end_year": int(end) if end else None}})
    return "Saved." if start or end else ""


@callback(Output("status-compute", "data", allow_duplicate=True), Output("task-poll", "disabled", allow_duplicate=True),
          Output("obs-compute-result", "children", allow_duplicate=True), Input("obs-compute", "n_clicks"),
          State("job", "data"), prevent_initial_call=True)
def compute(n_clicks, job):
    """Starts paths and sensitivity test as a task (webapp/tasks.py); page 3 opens when it is done."""
    if not n_clicks:  # Dash also calls this when the page opens (its outputs are outside the page)
        return dash.no_update, dash.no_update, dash.no_update
    try:
        # Checked before the settings: without an import, [data] is incomplete and its validation message misleads.
        if not has_presence(job):
            raise ValueError("Please import observations first (upload a file, or enter a taxon and click Download).")
        jobs.config(job)
        tasks.start(job, "compute")
    except (ValueError, jobs.Busy) as e:
        return dash.no_update, dash.no_update, ui.error(e)
    return tasks.status(job, "compute"), False, None
