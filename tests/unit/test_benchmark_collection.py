import pytest

from tools.benchmark_collection import audit, recall


def test_audit_counts_inactive_rows_and_measures_supplied_inventory_only():
    registry = {"companies": [{"name": "A", "type": "ashby"}, {"name": "B", "type": "none"},
                              {"name": "C", "type": "workday", "enabled": False},
                              {"name": "D", "type": "workday", "retired": True}]}
    statuses = {"A": {"state": "ok", "listed": 20, "kept": 4}, "D": {"state": "ok"}}
    jobs = [{"company": "A", "reqId": "alt", "officialReqId": "one", "status": "open"},
            {"company": "A", "reqId": "two", "status": "closed"}]
    truth = {"A": [{"reqId": "one"}, {"reqId": "two"}]}
    result = audit(registry, statuses, jobs=jobs, truth=truth)
    assert result["registered"] == 4
    assert result["active"] == 2
    assert result["states"] == {"ok": 1, "unconfigured": 1, "disabled": 1, "retired": 1}
    assert result["official_recall"] == {"companies": 1, "matched": 1, "eligible": 2, "fraction": 0.5}
    assert result["companies"]["A"]["official_recall"]["missing"] == [{"reqId": "two"}]


def test_recall_rejects_duplicate_ground_truth():
    with pytest.raises(ValueError, match="duplicate identities"):
        recall("A", [{"reqId": "r1"}, {"officialReqId": "R1"}], [])
