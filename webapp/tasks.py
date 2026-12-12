"""
Long tasks of the web app (iNaturalist download, paths and sensitivity analysis). Each task runs as its own process
(python -m webapp.tasks <task> <job>) and writes its state to <job>/tasks/<task>.json. The pages read that file,
so a task keeps running, and its progress stays visible, when the user reloads the page or opens other pages.
One task per job at a time.

Status file: {"state": "running" | "done" | "error", "message": ..., "done": i, "total": n, "log": [...],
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

TASKS = ("download", "compute")
LABELS = {"download": "iNaturalist download", "compute": "Least-cost paths and sensitivity analysis"}
# The page on which each task is started and shown: (path, name)
PAGES = {"download": ("/observations", "2 Observation data"), "compute": ("/leastcost", "3 Least-cost modelling")}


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
    """Forgets a task's status, e.g. the results of 'compute' after new observations were imported."""
    if os.path.exists(_path(job, task)):
        os.remove(_path(job, task))


def start(job, task):
    """Starts a task. The settings it uses must already be in the job's project.toml."""
    running = active(job)
    if running:
        raise jobs.Busy(f"Please wait until the {LABELS[running]} is finished.")
    _write(job, task, {"state": "running", "message": "Starting...", "started": time.time()})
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

    def finish(self, state, message):
        self.status.update(state=state, message=message, log=self.log_lines, done=None, total=None)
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


def main(task, job):
    r = Reporter(job, task)
    try:
        {"download": run_download, "compute": run_compute}[task](job, r)
    except Exception as e:
        r.log(f"Stopped: {type(e).__name__}: {e}")
        r.finish("error", f"{'Download' if task == 'download' else 'Computation'} stopped: {e}")


if __name__ == "__main__":
    main(*sys.argv[1:])
