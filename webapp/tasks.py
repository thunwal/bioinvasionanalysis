"""
Long tasks of the web app (iNaturalist download, paths and sensitivity analysis, high-resolution sensitivity
analysis, zip export). Each task runs as its own process (python -m webapp.tasks <task> <job>) and writes its state to
<job>/tasks/<task>.json. The pages read that file every second (app.py: poll_tasks), so a task keeps running, and its
progress stays visible, when the user reloads the page, opens other pages, or a single request of the browser is lost
(which happens behind the proxy of Hugging Face Spaces). One task per job at a time.

Status file: {"state": "running" | "done" | "error", "message": ..., "done": i, "total": n, "log": [...],
              "params": {...} (settings given by the page), "file": ... (export: the zip),
              "pid": ..., "started": ..., "updated": ...}
A "running" task whose process no longer exists (e.g. after a server restart) is reported as "error".
"""
import json
import os
import subprocess
import sys
import time

import psutil

from webapp import jobs

# In the order of the method: starting a task forgets the states of the later ones, whose results it makes outdated.
TASKS = ("download", "compute", "fine", "export")
LABELS = {"download": "iNaturalist download", "compute": "Least-cost paths and sensitivity analysis",
          "fine": "High-resolution sensitivity analysis", "export": "Zip file export"}
POLL_RUNNING_MS = 1000  # how often the pages read the task states while a task runs
POLL_IDLE_MS = 5000     # ... and otherwise: notices a task whose start reply was lost on the way to the browser
# The page on which each task is started and shown: (path, name)
PAGES = {"download": ("/observations", "2 Observation data"), "compute": ("/leastcost", "3 Least-cost modelling"),
         "fine": ("/populations", "4 Populations and expansion rates"), "export": ("/export", "5 Export")}


def _path(job, task):
    return os.path.join(jobs.job_dir(job), "tasks", f"{task}.json")


def _write(job, task, status):
    path = _path(job, task)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump({**status, "updated": time.time()}, f)
    os.replace(path + ".tmp", path)  # readers never see a half-written file


def _alive(status):
    try:
        p = psutil.Process(status["pid"])
        # the same process (pids are reused) and not finished
        return abs(p.create_time() - status["created"]) < 1 and p.status() != psutil.STATUS_ZOMBIE
    except (psutil.Error, KeyError, TypeError):
        return False


def status(job, task):
    """The task's status, or None if it has not run in this job."""
    try:
        with open(_path(job, task), encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        return None
    if s["state"] == "running" and ("pid" in s and not _alive(s) or "pid" not in s and time.time() - s["started"] > 60):
        s = {**s, "state": "error", "message": "The task was interrupted (e.g. by a restart of the server)."}
    return s


def active(job):
    """The task running in this job, or None."""
    for task in TASKS:
        s = status(job, task)
        if s and s["state"] == "running":
            return task
    return None


def clear(job, task):
    """Forgets a task's status, e.g. the export after another threshold was chosen."""
    if os.path.exists(_path(job, task)):
        os.remove(_path(job, task))


def clear_from(job, task):
    """Forgets the status of a task and of all later tasks, e.g. after new observations were imported."""
    for t in TASKS[TASKS.index(task):]:
        clear(job, t)


def start(job, task, params=None):
    """
    Starts a task. The settings it uses must already be in the job's project.toml; params are settings that are not
    (e.g. the range of the high-resolution sensitivity analysis).
    """
    running = active(job)
    if running:
        raise jobs.Busy(f"Please wait until the {LABELS[running]} is finished.")
    clear_from(job, task)
    _write(job, task, {"state": "running", "message": "Starting...", "started": time.time(), "params": params or {}})
    # The task's process writes its pid into the status file itself.
    subprocess.Popen([sys.executable, "-u", "-m", "webapp.tasks", task, job], cwd=jobs.REPO, start_new_session=True)


# ------------------------------------------------------------------ in the task's process ---------------------------

class Reporter:
    """Progress and log of a running task, written to its status file."""

    def __init__(self, job, task):
        self.job, self.task, self.log_lines = job, task, []
        self.status = {**(status(job, task) or {"started": time.time()}),
                       "pid": os.getpid(), "created": psutil.Process().create_time()}

    def update(self, **values):
        self.status.update(values, state="running", log=self.log_lines)
        _write(self.job, self.task, self.status)

    def progress(self, message, done=None, total=None):
        self.update(message=message, done=done, total=total)

    def log(self, msg):
        print(f"[{time.strftime('%H:%M:%S')} {self.task} {self.job[:6]}] {msg}", flush=True)  # server log
        self.log_lines.append(msg)
        self.update()

    def finish(self, state, message, **values):
        self.status.update(values, state=state, message=message, log=self.log_lines, done=None, total=None)
        _write(self.job, self.task, self.status)


def run_download(job, r):
    r.progress("Connecting to iNaturalist...")
    jobs.import_observations(job, log=r.log, progress=lambda done, total: r.progress(
        f"{done:,} of {total:,} observations downloaded", done, total))
    r.finish("done", "Download finished.")


def run_compute(job, r):
    from bioinvasion import pipeline
    cfg = jobs.config(job)
    with jobs.running(job):
        r.progress("Least-cost paths: starting...")
        pipeline.compute_paths(cfg, log=r.log, progress=lambda i, n: r.progress(
            f"Least-cost paths: year {i} of {n}", i, n))

        def sensitivity_progress(i, n):
            if i % 5 == 0 or i == n:
                r.progress(f"Sensitivity analysis: {i} of {n} thresholds", i, n)

        pipeline.sensitivity_test(cfg, log=r.log, progress=sensitivity_progress)
    r.finish("done", "Least-cost paths and sensitivity analysis overview are ready.")


def run_fine(job, r):
    from bioinvasion import pipeline
    p = r.status["params"]
    with jobs.running(job):
        r.progress("Sensitivity analysis: starting...")
        pipeline.sensitivity_test(jobs.config(job), p["from"], p["to"], p["step"], log=r.log, progress=lambda i, n: r.progress(
            f"Sensitivity analysis: {i} of {n} thresholds", i, n))
    r.finish("done", "High-resolution sensitivity analysis is ready.")


def run_export(job, r):
    from bioinvasion import pipeline
    r.progress("Creating figures, tables and year maps...")
    zip_path = pipeline.export(jobs.config(job), log=r.log)
    r.finish("done", "The zip file is ready.", file=zip_path)


def main(task, job):
    r = Reporter(job, task)
    try:
        {"download": run_download, "compute": run_compute, "fine": run_fine, "export": run_export}[task](job, r)
    except Exception as e:
        r.log(f"Stopped: {type(e).__name__}: {e}")
        r.finish("error", f"{LABELS[task]} stopped: {e}")


if __name__ == "__main__":
    main(*sys.argv[1:])
