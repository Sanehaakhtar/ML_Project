from __future__ import annotations

import json
import math
import subprocess
import sys
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from aabflow import runs
from aabflow.api import common
from aabflow.api.main import app
from aabflow.api.queue import Queue, _popen_kwargs
from aabflow.api.queue import status as queue_status

# ---------------------------------------------------------------------------- unit tests


def test_clean_handles_missing_values_timestamps_and_precision():
    out = common.clean(
        {
            "nat": pd.NaT,
            "na": pd.NA,
            "np_nat": np.datetime64("NaT", "ns"),
            "nan": float("nan"),
            "inf": float("inf"),
            "ninf": float("-inf"),
            "np_nan": np.float64("nan"),
            "ts": pd.Timestamp("2024-11-20T06:00:00"),
            "int": np.int64(42),
            "bool": np.bool_(True),
            "coord": [72.32145678, 30.78912345],
            "unix_ts": 1766211212.123456,
            "arr": np.array([1.23456789, np.nan]),
        }
    )
    assert out["nat"] is None
    assert out["na"] is None
    assert out["np_nat"] is None
    assert out["nan"] is None
    assert out["inf"] is None
    assert out["ninf"] is None
    assert out["np_nan"] is None
    assert out["ts"] == "2024-11-20T06:00:00"
    assert out["int"] == 42 and type(out["int"]) is int
    assert out["bool"] is True and type(out["bool"]) is bool
    # High-precision coordinates and Unix timestamps are not truncated to 4 decimals.
    assert out["coord"] == [72.32145678, 30.78912345]
    assert out["unix_ts"] == 1766211212.123456
    assert out["arr"] == [1.23456789, None]
    # Result is strictly JSON-serializable without NaN.
    json.dumps(out, allow_nan=False)


@pytest.mark.parametrize(
    "bad_cfg",
    [
        {"region": "all"},
        {"water": [0.21]},
        {"wheat": 123},
        {"layout": "default"},
        {"kind": "sweep", "sweep": [0.6, 1.0]},
        {"closure": ["12-26", "02-31"]},
        {"closure": ["12-26", "02-29"]},  # 2025 is not a leap year
        {"closure": ["04-31", "05-01"]},
        {"closure": [1226, 120]},
        {"region": {"kind": "polygon", "coordinates": [[72.3, 30.8], [72.31, 30.8]]}},
        {"region": {"kind": "polygon", "coordinates": [["bad", 30.8], [72.3, 30.8], [72.3, 30.9]]}},
        {"region": {"kind": "polygon", "coordinates": [[72.3], [72.3, 30.8], [72.3, 30.9]]}},
        {"region": {"kind": "polygon", "coordinates": [[True, 30.8], [72.3, 30.8], [72.3, 30.9]]}},
        {"region": {"kind": "polygon", "coordinates": [[200.0, 30.8], [72.3, 30.8], [72.3, 30.9]]}},
    ],
)
def test_validation_returns_422_not_500(bad_cfg):
    with pytest.raises(runs.RunError):
        runs.check(bad_cfg)
    r = TestClient(app).post("/api/runs", json=bad_cfg)
    assert r.status_code == 422


def test_area_preview_bad_polygon_is_422():
    r = TestClient(app).post(
        "/api/areas/preview",
        json={"region": {"kind": "polygon", "coordinates": [["x", "y"], [72.3, 30.8], [72.3, 30.9]]}},
    )
    assert r.status_code == 422


def test_status_preserves_elapsed_from_started(tmp_path):
    st1 = runs.Status(tmp_path)
    started = time.time() - 12.5
    st1.write(state="running", started=started, pid=12345)
    # A fresh Status instance (like Queue.cancel) must NOT reset elapsed_s to 0.0.
    st2 = runs.Status(tmp_path)
    st2.write(state="cancelled", message="Cancelled")
    saved = json.loads((tmp_path / "status.json").read_text())
    assert saved["state"] == "cancelled"
    assert saved["elapsed_s"] >= 12.0


def test_summarise_guards_zero_denominators():
    sp = SimpleNamespace(
        fields=pd.DataFrame({"pred_yield_t_ha": [4.0], "ry": [0.8]}, index=["F1"]),
        commands=pd.DataFrame(
            {"planned_m3": [100.0], "capacity_m3": [200.0], "status": ["OPTIMAL"], "gap": [0.0]}
        ),
    )
    wb = pd.DataFrame({"pred_yield_t_ha": [0.0]}, index=["F1"])
    wf = pd.DataFrame({"area_ha": [1.0], "position": ["tail"]}, index=["F1"])
    s = runs.summarise(sp, wb, wf, 1.0, 0.8)
    assert s["gain"] is None
    assert s["tail_head_ratio"] is None
    json.dumps(s, allow_nan=False)


def test_corrupt_run_dir_does_not_break_listing(tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "RUNS", tmp_path)
    bad = tmp_path / "0101-000000-corrupt-aaaa"
    bad.mkdir()
    (bad / "config.json").write_text("{not valid json")
    (bad / "status.json").write_text("{also broken")

    good = tmp_path / "0101-000001-good-bbbb"
    good.mkdir()
    (good / "config.json").write_text(json.dumps({"name": "Good", "created": 100.0}))
    (good / "status.json").write_text("{broken status")

    items = runs.listing()
    assert [i["id"] for i in items] == ["0101-000001-good-bbbb"]
    assert items[0]["status"] == {}
    assert queue_status("0101-000000-corrupt-aaaa") == {}


def test_queue_cancel_and_shutdown_safety(tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "RUNS", tmp_path)
    q = Queue()
    d = tmp_path / "0101-000002-cancel-cccc"
    d.mkdir()
    (d / "config.json").write_text(json.dumps({"name": "Cancel me", "created": 1.0}))
    runs.Status(d).write(state="running", started=time.time() - 5.0)

    # Spawn a dummy process group that sleeps so we can verify cancel + shutdown cleanly kill it.
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        **_popen_kwargs(),
    )
    with q.lock:
        q.proc = proc
        q.current = d.name
    q.cancel(d.name)
    proc.wait(timeout=3.0)
    assert proc.returncode is not None
    saved = json.loads((d / "status.json").read_text())
    assert saved["state"] == "cancelled"
    assert saved["elapsed_s"] >= 4.5
    # Cancelling again after process exited must not raise ProcessLookupError.
    q.cancel(d.name)

    # Now test shutdown() terminating an active process group.
    proc2 = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        **_popen_kwargs(),
    )
    with q.lock:
        q.proc = proc2
        q.current = "active-run"
    q.shutdown(timeout=2.0)
    assert proc2.poll() is not None


# ---------------------------------------------------------------------------- API tests


def test_unknown_api_path_is_json_404():
    r = TestClient(app).get("/api/does-not-exist")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")


def test_missing_pipeline_output_is_json_503(monkeypatch):
    from aabflow.api import main

    def missing():
        raise FileNotFoundError("/data/fields/fields.parquet")

    monkeypatch.setattr(main, "fields", missing)
    r = TestClient(app, raise_server_exceptions=False).get("/api/meta")
    assert r.status_code == 503
    assert "fields.parquet" in r.json()["detail"]


def test_missing_run_file_is_404_not_503(monkeypatch):
    from aabflow.api import workspace

    def missing_run_file(*_a, **_kw):
        raise FileNotFoundError("/tmp/data/runs/fake-run/fields.parquet")

    monkeypatch.setattr(workspace, "need_done", missing_run_file)
    r = TestClient(app, raise_server_exceptions=False).get("/api/runs/fake-run/plan")
    assert r.status_code == 404


def test_meta_and_overlays_list(monkeypatch):
    c = TestClient(app)
    r = c.get("/api/meta")
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body["overlays"], list)
    assert body["fields"] > 0

    # Missing overlays.json must return [] (not {}).
    from aabflow.api import main

    orig_read = main.read_json
    monkeypatch.setattr(
        main, "read_json", lambda p: None if p.name == "overlays.json" else orig_read(p)
    )
    r2 = c.get("/api/meta")
    assert r2.status_code == 200
    assert r2.json()["overlays"] == []


def test_canals_and_previews():
    c = TestClient(app)

    rc = c.get("/api/canals")
    assert rc.status_code == 200
    canals_data = rc.json()
    assert len(canals_data["canals"]) > 0
    assert "counts" in canals_data

    ra = c.post("/api/areas/preview", json={"region": {"kind": "all"}})
    assert ra.status_code == 200
    assert ra.json()["fields"] > 0

    rw = c.post(
        "/api/wheat/preview",
        json={"region": {"kind": "all"}, "rules": {"nov_max": 0.35}},
    )
    assert rw.status_code == 200
    wdata = rw.json()
    assert wdata["wheat_fields"] > 0
    assert "sowing" in wdata

    rl = c.post("/api/layout/preview", json={"region": {"kind": "all"}, "rules": {}})
    assert rl.status_code == 200
    ldata = rl.json()
    assert len(ldata["commands"]) > 0
    assert len(ldata["outlines"]["features"]) == len(ldata["commands"])


def test_runs_builtin_closure_discharge_scaling_and_log_bounds():
    c = TestClient(app)

    rr = c.get("/api/runs")
    assert rr.status_code == 200
    entries = rr.json()
    builtins = {e["id"]: e for e in entries if e["config"].get("builtin")}
    assert "season-normal-a8" in builtins
    assert "season-cut20-a8" in builtins
    assert isinstance(builtins["season-normal-a8"]["config"].get("closure"), list)
    assert len(builtins["season-normal-a8"]["config"]["closure"]) == 2

    # commands.geojson includes outlet lon/lat and is fast
    ro = c.get("/api/runs/season-normal-a8/commands.geojson")
    assert ro.status_code == 200
    feats = ro.json()["features"]
    assert len(feats) > 0
    assert "outlet_lon" in feats[0]["properties"]
    assert "outlet_lat" in feats[0]["properties"]

    # Discharge scales with run supply (cut20 = 0.8 * normal)
    cmd_id = feats[0]["properties"]["command"]
    d_norm = c.get(f"/api/runs/season-normal-a8/commands/{cmd_id}").json()["command"]
    d_cut20 = c.get(f"/api/runs/season-cut20-a8/commands/{cmd_id}").json()["command"]
    assert math.isclose(d_cut20["discharge_m3_s"], d_norm["discharge_m3_s"] * 0.8, rel_tol=1e-6)
    assert d_cut20["supply"] == 0.8

    # Plan endpoint returns GZip when requested and caches serialized bytes
    rp = c.get("/api/runs/season-normal-a8/plan", headers={"Accept-Encoding": "gzip"})
    assert rp.status_code == 200
    assert rp.headers.get("content-encoding") == "gzip"
    plan_data = rp.json()
    assert len(plan_data["fields"]) > 0

    # Log lines query validation
    assert c.get("/api/runs/season-normal-a8/log?lines=0").status_code == 422
    assert c.get("/api/runs/season-normal-a8/log?lines=5000").status_code == 422


def test_field_detail_ndvi_only_and_field_response(tmp_path, monkeypatch):
    from aabflow.api import workspace
    from aabflow.model import features
    from aabflow.plan import score

    c = TestClient(app)
    plan_data = c.get("/api/runs/season-normal-a8/plan").json()
    fid = plan_data["fields"][0]["field_id"]

    rf_only = c.get(f"/api/fields/{fid}?ndvi_only=true")
    assert rf_only.status_code == 200
    d_only = rf_only.json()
    assert d_only["field"]["field_id"] == fid
    assert len(d_only["ndvi_obs"]) > 0
    assert len(d_only["ndvi_curve"]) > 0
    assert d_only["plans"] == {}
    assert d_only["warabandi"] == {}

    rf_full = c.get(f"/api/fields/{fid}")
    assert rf_full.status_code == 200
    d_full = rf_full.json()
    assert len(d_full["plans"]) > 0
    assert len(d_full["warabandi"]) > 0

    # Test single-type fallback path (if the on-disk model lags behind updated feature schema,
    # substitute a lightweight deterministic predictor so the scoring pipeline is still exercised).
    booster = score.load_booster()
    if set(booster.feature_name()) != set(features.names()):
        monkeypatch.setattr(
            score,
            "predict_rows",
            lambda df, **_kw: np.array(
                [2.0 + 0.4 * len(json.loads(ev)) for ev in df["events"]], dtype=float
            ),
        )
    workspace._single_type_response.cache_clear()
    r_resp = c.get(f"/api/fields/{fid}/response")
    assert r_resp.status_code == 200
    resp = r_resp.json()
    assert resp["field_id"] == fid
    assert len(resp["by_turns"]) > 0
    assert all("turns" in row and "yield_t_ha" in row and "dates" in row for row in resp["by_turns"])

    # Test precomputed type_response.parquet fast path.
    tr_dir = tmp_path / "plan"
    tr_dir.mkdir()
    tr_path = tr_dir / "type_response.parquet"
    fake_sc = score.Scores(
        types=pd.DataFrame({"sowing": [pd.Timestamp("2024-11-20")]}),
        field_type=pd.Series([0], index=pd.Index([fid], name="field_id")),
        yield_t_ha=[np.array([2.5, 4.2])],
        ry=[np.array([2.5 / 4.2, 1.0])],
        weeks=[np.array([[0, 0, 0], [1, 0, 1]], dtype=np.int8)],
        option_ids=[np.array([0, 1])],
        days=[[[], [25, 80]]],
        half_width=0.35,
    )
    score.save_type_response(fake_sc, tr_path)
    monkeypatch.setattr(workspace, "DATA", tmp_path)
    workspace._type_response_cache.cache_clear()
    r_pre = c.get(f"/api/fields/{fid}/response")
    assert r_pre.status_code == 200
    pre = r_pre.json()
    assert pre["field_id"] == fid
    assert pre["half_width"] == 0.35
    assert [row["turns"] for row in pre["by_turns"]] == [0, 2]
    assert c.get("/api/fields/NOT_A_FIELD/response").status_code == 404
