"""iNaturalist download without network: retries on throttling, clear errors otherwise, resuming an interrupted download."""
import io
import json
import urllib.error

import pytest

from bioinvasion.sources import inaturalist as inat


@pytest.fixture
def api(tmp_path, monkeypatch):
    """Replaces the network: answers are taken from the list 'api.answers' (dict = JSON, int = HTTP error)."""
    class Api:
        answers, urls, sleeps = [], [], []

    def urlopen(request, timeout):
        Api.urls.append(request.full_url)
        answer = Api.answers.pop(0)
        if isinstance(answer, int):
            headers = {"Retry-After": "30"} if answer == 429 else {}
            raise urllib.error.HTTPError(request.full_url, answer, "test", headers, None)
        return io.BytesIO(json.dumps(answer).encode())

    monkeypatch.setattr(inat.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(inat.time, "sleep", lambda s: Api.sleeps.append(s))
    monkeypatch.setattr(inat, "PACE_FILE", str(tmp_path / "pace"))
    monkeypatch.setattr(inat, "REQUEST_INTERVAL", 0.0)
    Api.answers, Api.urls, Api.sleeps = [], [], []
    return Api


def test_retry_after_throttling(api):
    api.answers = [429, 503, {"ok": 1}]
    log = []
    assert inat._get("/x", {}, log.append) == {"ok": 1}
    assert len(api.urls) == 3
    assert "HTTP 429" in log[0] and "in 30 s" in log[0]  # Retry-After is longer than the first pause (5 s)
    assert "server error" in log[1] and "in 10 s" in log[1]
    assert max(api.sleeps) > 25


def test_other_refusals_fail_at_once(api):
    api.answers = [404]
    with pytest.raises(RuntimeError, match="HTTP 404"):
        inat._get("/x", {}, print)
    assert len(api.urls) == 1


def test_gives_up_with_clear_message(api):
    api.answers = [429] * (len(inat.RETRY_WAITS) + 1)
    with pytest.raises(RuntimeError, match="limiting requests.*try again later"):
        inat._get("/x", {}, lambda m: None)


def observation(i):
    return {"id": i, "observed_on": "2020-06-01", "location": "47.0,8.0", "obscured": False, "positional_accuracy": 10}


def test_resume(api, tmp_path, monkeypatch):
    monkeypatch.setattr(inat, "assign_countries", lambda gdf: ["Switzerland"] * len(gdf))
    resume = str(tmp_path / "partial.jsonl")
    taxon = {"results": [{"id": 5, "name": "Testus"}]}
    # first attempt: two pages, then iNaturalist gives up
    api.answers = [taxon, {"total_results": 5}, {"results": [observation(1), observation(2)]},
                   {"results": [observation(3)]}] + [500] * (len(inat.RETRY_WAITS) + 1)
    with pytest.raises(RuntimeError):
        inat.fetch_inaturalist(5, (7, 46, 9, 48), max_positional_accuracy=100, log=lambda m: None,
                               resume_file=resume)
    assert "obscuration=none" in api.urls[1] and "acc_below_or_unknown=101" in api.urls[1]
    # second attempt with the same query continues after id 3
    api.urls.clear()
    api.answers = [taxon, {"total_results": 5}, {"results": [observation(4), observation(5)]}, {"results": []}]
    gdf, report = inat.fetch_inaturalist(5, (7, 46, 9, 48), max_positional_accuracy=100, log=lambda m: None,
                                         resume_file=resume)
    assert "id_above=3" in api.urls[2]
    assert list(gdf["source_id"]) == ["1", "2", "3", "4", "5"]
    assert "continued after 3" in report[2]
    # another query starts over
    api.answers = [taxon, {"total_results": 1}, {"results": [observation(9)]}, {"results": []}]
    gdf, _ = inat.fetch_inaturalist(5, (7, 46, 9, 48), log=lambda m: None, resume_file=resume)
    assert list(gdf["source_id"]) == ["9"]
