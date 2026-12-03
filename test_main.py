# I test the trained yield model, the expert-rule baseline and every API endpoint.
import pytest
from fastapi.testclient import TestClient

from src import main
from src.main import (
    NIGERIAN_STATES,
    REGIONAL_YIELD_INDEX,
    STATE_TO_REGION,
    SUPPORTED_CROPS,
    YIELD_MODEL,
    FarmData,
    _compute_prediction,
    _expert_rule_yield,
    _performance_label,
    app,
)

client = TestClient(app)

RAINY = {"season": "rainy", "label": "", "months": "", "primary_crops": []}
DRY = {"season": "dry", "label": "", "months": "", "primary_crops": []}


@pytest.fixture
def rainy(monkeypatch):
    monkeypatch.setattr(main, "_current_season", lambda: RAINY)


@pytest.fixture
def dry(monkeypatch):
    monkeypatch.setattr(main, "_current_season", lambda: DRY)


@pytest.fixture(autouse=True)
def clear_history():
    main._prediction_history.clear()
    yield
    main._prediction_history.clear()


def farm(**overrides):
    payload = {"state": "Kano", "crop": "maize", "farm_size_hectares": 1.0}
    payload.update(overrides)
    return FarmData(**payload)


# ---------- reference data integrity ----------

def test_covers_36_states_plus_fct():
    assert len(NIGERIAN_STATES) == 37
    assert len(set(NIGERIAN_STATES)) == 37
    assert "FCT" in NIGERIAN_STATES


def test_every_state_maps_to_a_known_zone():
    assert set(STATE_TO_REGION) == set(NIGERIAN_STATES)
    assert set(STATE_TO_REGION.values()) == set(REGIONAL_YIELD_INDEX)


# ---------- the expert-rule formula (baseline; still used for cocoa and plantain) ----------

def rule(**kw):
    f = farm(**kw)
    return round(_expert_rule_yield(f, STATE_TO_REGION[f.state]), 2)


def test_formula_matches_documented_factors():
    # Kano is North-West (x0.85); medium soil x1.0; 850 mm / 1200; 120 kg/ha -> 1 + 120/500
    expected = round(2.0 * 0.85 * 1.0 * (850 / 1200) * (1 + 120 / 500), 2)
    assert rule(rainfall_mm=850, fertilizer_kg_per_ha=120) == expected


def test_default_rainfall_is_the_zone_average():
    assert rule() == rule(rainfall_mm=REGIONAL_YIELD_INDEX["North-West"]["rainfall_mm"])


@pytest.mark.parametrize("rain, factor", [(0, 0.5), (300, 0.5), (1200, 1.0), (5000, 1.2)])
def test_rainfall_factor_is_clamped(rain, factor):
    assert rule(rainfall_mm=rain) == round(2.0 * 0.85 * factor, 2)


@pytest.mark.parametrize("fert, factor", [(0, 1.0), (100, 1.2), (150, 1.3), (1000, 1.3)])
def test_fertilizer_factor_is_capped(fert, factor):
    assert rule(rainfall_mm=1200, fertilizer_kg_per_ha=fert) == round(2.0 * 0.85 * factor, 2)


def test_rule_crops_have_no_range(rainy):
    r = _compute_prediction(farm(state="Ondo", crop="cocoa"))
    assert r.method == "expert-rule"
    assert r.yield_range_per_hectare is None and r.confidence is None
    assert "rough rule-based estimate" in r.recommendation


# ---------- the trained model ----------

def test_model_file_loaded_and_covers_every_state():
    assert YIELD_MODEL is not None
    assert set(YIELD_MODEL["crops"]) == {"maize", "rice", "cassava", "yam", "sorghum", "millet", "groundnut", "tomato"}
    for crop, states in YIELD_MODEL["crops"].items():
        assert set(states) == set(NIGERIAN_STATES), crop
        for e in states.values():
            assert 0 < e["low_t_ha"] < e["t_ha"] < e["high_t_ha"]


def test_data_driven_prediction_uses_model_entry(rainy):
    e = YIELD_MODEL["crops"]["maize"]["Kano"]
    r = _compute_prediction(farm(farm_size_hectares=2.0))
    assert r.method == "data-driven" and r.model_version == YIELD_MODEL["model_version"]
    assert r.predicted_yield_per_hectare == round(e["t_ha"], 2)
    assert r.yield_range_per_hectare == [round(e["low_t_ha"], 2), round(e["high_t_ha"], 2)]
    assert r.yield_range_tonnes == [round(v * 2, 2) for v in r.yield_range_per_hectare]
    assert r.confidence == YIELD_MODEL["interval_level"] == 0.8


def test_estimate_lies_inside_its_range(rainy):
    for crop in YIELD_MODEL["crops"]:
        r = _compute_prediction(farm(state="Benue", crop=crop))
        lo, hi = r.yield_range_per_hectare
        assert lo <= r.predicted_yield_per_hectare <= hi


def test_rainfall_input_does_not_change_trained_estimate(rainy):
    dry = _compute_prediction(farm(rainfall_mm=200)).predicted_yield_per_hectare
    wet = _compute_prediction(farm(rainfall_mm=3000)).predicted_yield_per_hectare
    assert dry == wet


def test_soil_quality_orders_yield(rainy):
    poor, medium, good = (
        _compute_prediction(farm(soil_quality=s)).predicted_yield_per_hectare for s in ("poor", "medium", "good")
    )
    assert poor < medium < good


def test_adjustments_are_flagged(rainy):
    assert "rule of thumb" in _compute_prediction(farm(soil_quality="good")).recommendation
    assert "rule of thumb" not in _compute_prediction(farm()).recommendation


def test_total_yield_scales_with_farm_size(rainy):
    one = _compute_prediction(farm(farm_size_hectares=1.0))
    four = _compute_prediction(farm(farm_size_hectares=4.0))
    assert four.predicted_yield_tonnes == pytest.approx(one.predicted_yield_per_hectare * 4, abs=0.01)


def test_state_without_records_is_flagged(rainy):
    missing = [(c, s) for c, st in YIELD_MODEL["crops"].items() for s, e in st.items() if not e["has_local_records"]]
    crop, state = missing[0]
    assert "no harvest records" in _compute_prediction(farm(state=state, crop=crop)).recommendation


# ---------- season handling ----------

def test_out_of_season_warning(dry):
    result = _compute_prediction(farm())
    assert "best planted in the rainy season" in result.recommendation
    assert "reduced" not in result.recommendation


def test_out_of_season_does_not_change_yield_or_range(rainy, monkeypatch):
    a = _compute_prediction(farm())
    monkeypatch.setattr(main, "_current_season", lambda: DRY)
    b = _compute_prediction(farm())
    assert (a.predicted_yield_per_hectare, a.yield_range_per_hectare) == (b.predicted_yield_per_hectare, b.yield_range_per_hectare)


# ---------- recommendations ----------

def test_poor_soil_and_low_fertilizer_advice(rainy):
    text = _compute_prediction(farm(soil_quality="poor", fertilizer_kg_per_ha=0)).recommendation
    assert "compost" in text
    assert "100-150 kg/ha" in text


def test_above_average_estimate_not_flagged(rainy):
    # Kano maize sits above the national average in the model; medium soil and no inputs given
    text = _compute_prediction(farm(fertilizer_kg_per_ha=None)).recommendation
    assert "below the national average" not in text


@pytest.mark.parametrize("m, label", [(1.2, "high"), (1.0, "above-average"), (0.85, "average"), (0.75, "below-average")])
def test_performance_labels(m, label):
    assert _performance_label(m) == label


# ---------- input validation ----------

@pytest.mark.parametrize(
    "bad",
    [
        {"state": "Atlantis"},
        {"crop": "wheat"},
        {"soil_quality": "excellent"},
        {"farm_size_hectares": 0},
        {"rainfall_mm": -5},
        {"fertilizer_kg_per_ha": 2000},
    ],
)
def test_invalid_payloads_rejected(bad):
    payload = {"state": "Kano", "crop": "maize", "farm_size_hectares": 1.0, **bad}
    assert client.post("/predict", json=payload).status_code == 422


def test_crop_name_is_case_insensitive():
    assert farm(crop="MAIZE").crop == "maize"


# ---------- endpoints ----------

def test_root():
    body = client.get("/").json()
    assert body["name"] == "AgriAI API"
    assert body["model_version"] == YIELD_MODEL["model_version"]


def test_predict_endpoint_and_history(rainy):
    r = client.post("/predict", json={"state": "Abia", "crop": "cassava", "farm_size_hectares": 2})
    assert r.status_code == 200
    body = r.json()
    assert body["region"] == "South-East"
    assert body["predicted_yield_tonnes"] > 0

    history = client.get("/history").json()
    assert history["count"] == 1
    assert history["predictions"][0]["prediction_id"] == body["prediction_id"]


@pytest.mark.parametrize("limit", [0, 501])
def test_history_limit_bounds(limit):
    assert client.get(f"/history?limit={limit}").status_code == 400


def test_history_is_capped_at_500(rainy):
    for _ in range(505):
        client.post("/predict", json={"state": "Kano", "crop": "maize", "farm_size_hectares": 1})
    assert len(main._prediction_history) == 500


def test_regions_endpoint():
    body = client.get("/regions").json()
    assert body["count"] == 37
    assert sum(len(v) for v in body["by_region"].values()) == 37


def test_crops_endpoint():
    body = client.get("/crops").json()
    assert body["count"] == len(SUPPORTED_CROPS)
    methods = {c["name"]: c["method"] for c in body["crops"]}
    assert methods["maize"] == "data-driven" and methods["cocoa"] == "expert-rule"


def test_current_season_endpoint():
    assert client.get("/seasons/current").json()["season"] in {"rainy", "dry"}


def test_regional_summary_endpoint():
    regions = client.get("/insights/regional-summary").json()["regions"]
    assert {r["region"] for r in regions} == set(REGIONAL_YIELD_INDEX)
