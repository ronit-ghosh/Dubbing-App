"""End-to-end: upload -> transcribe -> translate -> voice -> mix -> download.

Local faster-whisper ('tiny'), passthrough translation, silent TTS by default so it runs offline-ish.
Needs samples/allhands_sample.mp4 (scripts/make_sample.py). Set E2E_TTS=edge for real voices.
"""
import os
import shutil
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "samples" / "allhands_sample.mp4"

TMP = Path(tempfile.mkdtemp(prefix="dubber_test_"))
os.environ.update({
    "DATA_DIR": str(TMP), "DATABASE_URL": f"sqlite:///{(TMP / 'test.db').as_posix()}",
    "TRANSCRIPTION_BACKEND": "local", "LOCAL_WHISPER_MODEL": "tiny", "TRANSLATION_BACKEND": "passthrough",
    "TTS_BACKEND": os.environ.get("E2E_TTS", "silent"), "SEPARATION_BACKEND": "none",
})

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.mark.skipif(not SAMPLE.exists(), reason="run scripts/make_sample.py first")
def test_full_pipeline():
    with TestClient(app) as c:
        r = c.post("/videos", json={"title": "All hands", "filename": "allhands.mp4",
                                    "size_bytes": SAMPLE.stat().st_size, "source_lang": "en"})
        assert r.status_code == 200, r.text
        vid, up = r.json()["video"]["id"], r.json()["upload"]
        assert c.put(up["url"], content=SAMPLE.read_bytes()).status_code == 200

        jobs = c.post(f"/videos/{vid}/jobs", json={"languages": ["hi", "es"]}).json()
        assert {j["target_lang"] for j in jobs} == {"hi", "es"}

        t0 = time.time()
        while time.time() - t0 < 600:
            v = c.get(f"/videos/{vid}").json()
            st = [j["status"] for j in v["jobs"]]
            assert "failed" not in st, v
            if all(s == "done" for s in st):
                break
            time.sleep(1)
        else:
            raise TimeoutError

        for j in v["jobs"]:
            assert j["video_url"] and j["srt_url"] and j["vtt_url"] and j["download_video_url"]
        # media URLs must be stable between polls, or <video> elements keep reloading
        assert c.get(f"/videos/{vid}").json()["jobs"][0]["video_url"] == v["jobs"][0]["video_url"]
        assert c.get(v["jobs"][0]["video_url"]).status_code == 200

        # adding languages in quick succession starts overlapping pipeline runs for the same video;
        # each job must still be dubbed exactly once (regression: duplicate runs corrupted each other)
        c.post(f"/videos/{vid}/jobs", json={"languages": ["fr"]})
        c.post(f"/videos/{vid}/jobs", json={"languages": ["de"]})
        c.post(f"/videos/{vid}/jobs", json={"languages": ["it"]})
        assert c.delete(f"/videos/{vid}").status_code == 409
        while any(j["status"] in ("queued", "running") for j in c.get(f"/videos/{vid}").json()["jobs"]):
            time.sleep(1)
        jobs = c.get(f"/videos/{vid}").json()["jobs"]
        assert len(jobs) == 5
        assert all(j["status"] == "done" for j in jobs), [(j["target_lang"], j["error"]) for j in jobs]
        assert c.delete(f"/videos/{vid}").status_code == 200


def teardown_module():
    shutil.rmtree(TMP, ignore_errors=True)
