"""pytest: checks the invariants of c_sample_scenario.json. Run: pytest docs/ui/fixtures"""
import json, pathlib
F = json.loads((pathlib.Path(__file__).parent / "c_sample_scenario.json").read_text(encoding="utf-8"))
L = F["link_L1"]
B = {r["key"]: r["value"] for r in L["at_cursor"]["budget"]}

def test_budget_sums():
    top = [r for r in L["at_cursor"]["budget"] if r["kind"] == "contribution" and r["parent"] is None]
    assert abs(sum(r["value"] for r in top) - B["pr"]) < 0.05
    assert abs(B["fs"] + B["dif"] + B["gas"] - B["btl"]) < 0.05
    assert abs(B["pr"] - B["n"] - B["snr"]) < 0.05
    assert abs(B["snr"] - B["req"] - B["m"]) < 0.05

def test_state_at_cursor():
    th = F["scenario"]["thresholds"]
    assert th["required_margin_db"] <= B["m"] < th["marginal_db"]
    assert L["at_cursor"]["state"] == "marginal"

def test_series_consistency():
    s, t = L["series"], L["term_series"]
    for i, pr in enumerate(s["pr_pred_dbw"]):
        assert abs(pr - (s["margin_db"][i] - 121.0)) < 0.02
        assert abs(sum(t[k][i] for k in t) - pr) < 0.06

def test_outages_match_negative_margin():
    s = L["series"]; tol = 13
    for t, m in zip(s["t_s"], s["margin_db"]):
        inside = any(o["t0_s"] - tol <= t <= o["t1_s"] + tol for o in L["outages"])
        if m < -0.05:
            assert inside, t

def test_flags_at_cursor():
    c = F["scenario"]["cursor_s"]
    assert sorted(f["id"] for f in F["flags"] if f["t0_s"] <= c <= f["t1_s"]) == ["F1", "F2"]
