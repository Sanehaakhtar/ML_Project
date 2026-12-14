"""get_job_result reads analysis jobs whose result_ref is the worker's JSON summary."""

import json

from aabflow.copilot.tools.read import analysis_id_of


def test_json_summary_ref_yields_the_analysis_id():
    ref = json.dumps({"analysis_id": "ana_5e80", "child_run_ids": ["run_1", "run_2"]})
    assert analysis_id_of(ref) == "ana_5e80"


def test_plain_and_malformed_refs_are_kept():
    assert analysis_id_of("ana_plain") == "ana_plain"
    assert analysis_id_of("{not json") == "{not json"
    assert analysis_id_of(json.dumps({"child_run_ids": []})) == json.dumps({"child_run_ids": []})
