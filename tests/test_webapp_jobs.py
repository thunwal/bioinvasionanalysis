"""Job folders of the web app: settings round trip and protection against invalid session ids."""
import pytest

from webapp import jobs


def test_job_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOBS_DIR", str(tmp_path))
    job = jobs.new_job()
    jobs.write_config(job, {"cost": {"file": "/data/cost.tif", "label": "demo"},
                            "data": {"source": "csv", "file": "upload/a b.csv", "start_year": 2008}})
    jobs.write_config(job, {"data": {"start_year": None}, "delineation": {"threshold": 4.4}})
    cfg = jobs.config(job)
    assert cfg.cost.file == "/data/cost.tif" and cfg.data.file == "upload/a b.csv"
    assert cfg.data.start_year is None and cfg.delineation.threshold == 4.4


@pytest.mark.parametrize("job", ["../etc", "abc", None, "0" * 31 + "/"])
def test_invalid_job_id(job):
    with pytest.raises(ValueError):
        jobs.job_dir(job)


def test_safe_name():
    assert jobs.safe_name("../../evil name.csv") == "evil_name.csv"


def test_task_order(tmp_path, monkeypatch):
    """Starting or clearing a task forgets the later tasks, whose results it makes outdated."""
    from webapp import tasks
    monkeypatch.setattr(jobs, "JOBS_DIR", str(tmp_path))
    job = jobs.new_job()
    for task in tasks.TASKS:
        tasks._write(job, task, {"state": "done", "message": "", "started": 0})
    tasks.clear_from(job, "fine")
    assert [tasks.status(job, t) is not None for t in tasks.TASKS] == [True, True, False, False]


def test_download_route(tmp_path, monkeypatch):
    """The zip link only serves the finished export of a valid job, and only files inside the job folder."""
    from webapp import tasks
    from webapp.app import server
    monkeypatch.setattr(jobs, "JOBS_DIR", str(tmp_path))
    job = jobs.new_job()
    client = server.test_client()
    assert client.get("/download/abc").status_code == 404
    assert client.get(f"/download/{job}").status_code == 404  # no export yet
    outside = tmp_path / "outside.zip"
    outside.write_bytes(b"x")
    tasks._write(job, "export", {"state": "done", "message": "", "started": 0, "file": str(outside)})
    assert client.get(f"/download/{job}").status_code == 404
    inside = tmp_path / job / "results.zip"
    inside.write_bytes(b"zip")
    tasks._write(job, "export", {"state": "done", "message": "", "started": 0, "file": str(inside)})
    r = client.get(f"/download/{job}")
    assert r.status_code == 200 and r.data == b"zip"
