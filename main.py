"""
AgriAI Backend API
FastAPI service providing data-driven yield estimates and regional insights
for Nigerian smallholder farmers.

Yield estimates for maize, rice, cassava, yam, sorghum, millet, groundnut and
tomato come from a model trained on HarvestStat Africa state-level yields
(see research/train_model.py), exported to src/yield_model.json. Cocoa and
plantain are not in that dataset and still use the original expert rules.

Author: Juliet Chinenye Duru
"""
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from uuid import uuid4

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from mangum import Mangum
from pydantic import BaseModel, ConfigDict, Field, field_validator

app = FastAPI(
    title="AgriAI API",
    description="Data-driven yield estimates and agricultural insights for Nigerian farmers",
    version="1.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


NIGERIAN_STATES = [
    "Abia", "Adamawa", "Akwa Ibom", "Anambra", "Bauchi", "Bayelsa",
    "Benue", "Borno", "Cross River", "Delta", "Ebonyi", "Edo", "Ekiti",
    "Enugu", "FCT", "Gombe", "Imo", "Jigawa", "Kaduna", "Kano", "Katsina",
    "Kebbi", "Kogi", "Kwara", "Lagos", "Nasarawa", "Niger", "Ogun", "Ondo",
    "Osun", "Oyo", "Plateau", "Rivers", "Sokoto", "Taraba", "Yobe", "Zamfara",
]

SUPPORTED_CROPS = {
    "maize":    {"avg_yield_t_ha": 2.0, "season": "rainy",  "regions": ["North", "Middle Belt"]},
    "rice":     {"avg_yield_t_ha": 2.5, "season": "rainy",  "regions": ["North", "South-South"]},
    "cassava":  {"avg_yield_t_ha": 12.0, "season": "all",   "regions": ["South", "Middle Belt"]},
    "yam":      {"avg_yield_t_ha": 10.0, "season": "rainy", "regions": ["Middle Belt", "South-East"]},
    "sorghum":  {"avg_yield_t_ha": 1.3, "season": "rainy",  "regions": ["North"]},
    "millet":   {"avg_yield_t_ha": 1.0, "season": "rainy",  "regions": ["North"]},
    "cocoa":    {"avg_yield_t_ha": 0.6, "season": "all",    "regions": ["South-West"]},
    "groundnut":{"avg_yield_t_ha": 1.2, "season": "rainy",  "regions": ["North"]},
    "tomato":   {"avg_yield_t_ha": 8.0, "season": "dry",    "regions": ["North", "Middle Belt"]},
    "plantain": {"avg_yield_t_ha": 7.0, "season": "all",    "regions": ["South"]},
}

REGIONAL_YIELD_INDEX = {
    "North-West":   {"rainfall_mm": 800,  "yield_multiplier": 0.85},
    "North-East":   {"rainfall_mm": 700,  "yield_multiplier": 0.75},
    "North-Central":{"rainfall_mm": 1200, "yield_multiplier": 1.00},
    "South-West":   {"rainfall_mm": 1500, "yield_multiplier": 1.10},
    "South-East":   {"rainfall_mm": 1800, "yield_multiplier": 1.15},
    "South-South":  {"rainfall_mm": 2400, "yield_multiplier": 1.20},
}

STATE_TO_REGION = {
    "Kano": "North-West", "Kaduna": "North-West", "Katsina": "North-West",
    "Jigawa": "North-West", "Kebbi": "North-West", "Sokoto": "North-West", "Zamfara": "North-West",
    "Borno": "North-East", "Yobe": "North-East", "Bauchi": "North-East",
    "Gombe": "North-East", "Adamawa": "North-East", "Taraba": "North-East",
    "Plateau": "North-Central", "Nasarawa": "North-Central", "Niger": "North-Central",
    "Kwara": "North-Central", "Kogi": "North-Central", "Benue": "North-Central", "FCT": "North-Central",
    "Lagos": "South-West", "Ogun": "South-West", "Oyo": "South-West",
    "Osun": "South-West", "Ondo": "South-West", "Ekiti": "South-West",
    "Anambra": "South-East", "Enugu": "South-East", "Imo": "South-East",
    "Abia": "South-East", "Ebonyi": "South-East",
    "Rivers": "South-South", "Bayelsa": "South-South", "Delta": "South-South",
    "Edo": "South-South", "Cross River": "South-South", "Akwa Ibom": "South-South",
}


MODEL_PATH = Path(__file__).with_name("yield_model.json")


def _load_yield_model() -> Optional[dict]:
    """Load the exported data-driven model; None if the file has not been built."""
    if not MODEL_PATH.exists():
        return None
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))


YIELD_MODEL = _load_yield_model()

SOIL_FACTOR = {"poor": 0.7, "medium": 1.0, "good": 1.25}

_prediction_history: list[dict] = []


class FarmData(BaseModel):
    """Input payload for a yield prediction request."""
    state: str = Field(..., description="Nigerian state where the farm is located")
    crop: str = Field(..., description="Crop being cultivated")
    farm_size_hectares: float = Field(..., gt=0, le=10000)
    rainfall_mm: Optional[float] = Field(None, ge=0, le=5000)
    fertilizer_kg_per_ha: Optional[float] = Field(None, ge=0, le=1000)
    soil_quality: Optional[str] = Field("medium", description="poor | medium | good")

    @field_validator("state")
    @classmethod
    def validate_state(cls, v: str) -> str:
        if v not in NIGERIAN_STATES:
            raise ValueError(f"'{v}' is not a recognised Nigerian state")
        return v

    @field_validator("crop")
    @classmethod
    def validate_crop(cls, v: str) -> str:
        if v.lower() not in SUPPORTED_CROPS:
            raise ValueError(f"'{v}' is not a supported crop")
        return v.lower()

    @field_validator("soil_quality")
    @classmethod
    def validate_soil(cls, v: Optional[str]) -> str:
        v = (v or "medium").lower()
        if v not in {"poor", "medium", "good"}:
            raise ValueError("soil_quality must be poor, medium, or good")
        return v


class PredictionResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    prediction_id: str
    state: str
    region: str
    crop: str
    farm_size_hectares: float
    predicted_yield_tonnes: float
    predicted_yield_per_hectare: float
    yield_range_per_hectare: Optional[list[float]] = Field(
        None, description="[low, high] t/ha; the real yield fell inside such ranges about 80% of the time in testing"
    )
    yield_range_tonnes: Optional[list[float]] = Field(None, description="[low, high] total tonnes")
    confidence: Optional[float] = Field(
        None, description="Coverage level of the yield range (0.80), or null when no tested range exists"
    )
    method: str = Field(..., description="'data-driven' (trained model) or 'expert-rule' (cocoa, plantain)")
    model_version: Optional[str] = None
    season: str
    recommendation: str
    created_at: str


def _current_season() -> dict:
    """Return the current Nigerian farming season based on the calendar month."""
    month = datetime.now(timezone.utc).month
    if 4 <= month <= 10:
        return {
            "season": "rainy",
            "label": "Rainy / Wet Season",
            "months": "April - October",
            "primary_crops": ["maize", "rice", "yam", "sorghum", "millet", "groundnut"],
        }
    return {
        "season": "dry",
        "label": "Dry / Harmattan Season",
        "months": "November - March",
        "primary_crops": ["tomato", "onion", "irrigated rice", "vegetables"],
    }


def _fertilizer_factor(data: FarmData) -> float:
    if data.fertilizer_kg_per_ha is None:
        return 1.0
    return min(1.3, 1.0 + (data.fertilizer_kg_per_ha / 500))


def _expert_rule_yield(data: FarmData, region: str) -> float:
    """The original hand-set rule engine (kept for cocoa and plantain, and as the research baseline)."""
    region_info = REGIONAL_YIELD_INDEX[region]
    base_yield = SUPPORTED_CROPS[data.crop]["avg_yield_t_ha"] * region_info["yield_multiplier"]
    rainfall = data.rainfall_mm if data.rainfall_mm is not None else region_info["rainfall_mm"]
    rainfall_factor = min(1.2, max(0.5, rainfall / 1200))
    return base_yield * SOIL_FACTOR[data.soil_quality] * rainfall_factor * _fertilizer_factor(data)


def _national_average(crop: str) -> float:
    """Mean model estimate over states with harvest records; the hand-set value for rule-based crops."""
    if YIELD_MODEL and crop in YIELD_MODEL["crops"]:
        values = [v["t_ha"] for v in YIELD_MODEL["crops"][crop].values() if v["has_local_records"]]
        return sum(values) / len(values)
    return SUPPORTED_CROPS[crop]["avg_yield_t_ha"]


def _compute_prediction(data: FarmData) -> PredictionResponse:
    crop_info = SUPPORTED_CROPS[data.crop]
    region = STATE_TO_REGION.get(data.state, "North-Central")
    entry = (YIELD_MODEL or {}).get("crops", {}).get(data.crop, {}).get(data.state)

    range_per_ha = range_total = confidence = model_version = None
    adjusted = data.soil_quality != "medium" or data.fertilizer_kg_per_ha is not None
    if entry:
        # Trained estimate for this state and crop; soil and fertiliser are applied as
        # rule-of-thumb adjustments (not learned from data). Rainfall is not used: in
        # testing, state-level weather did not improve accuracy.
        method, model_version = "data-driven", YIELD_MODEL["model_version"]
        adjust = SOIL_FACTOR[data.soil_quality] * _fertilizer_factor(data)
        yield_per_ha = round(entry["t_ha"] * adjust, 2)
        range_per_ha = [round(entry["low_t_ha"] * adjust, 2), round(entry["high_t_ha"] * adjust, 2)]
        range_total = [round(v * data.farm_size_hectares, 2) for v in range_per_ha]
        confidence = YIELD_MODEL["interval_level"]
    else:
        method = "expert-rule"
        yield_per_ha = round(_expert_rule_yield(data, region), 2)
    total_yield = round(yield_per_ha * data.farm_size_hectares, 2)

    season = _current_season()["season"]
    in_season = season in {crop_info["season"], "all"} or crop_info["season"] == "all"

    recommendation = _build_recommendation(data, yield_per_ha, crop_info, in_season, entry, adjusted)

    return PredictionResponse(
        prediction_id=str(uuid4()),
        state=data.state,
        region=region,
        crop=data.crop,
        farm_size_hectares=data.farm_size_hectares,
        predicted_yield_tonnes=total_yield,
        predicted_yield_per_hectare=yield_per_ha,
        yield_range_per_hectare=range_per_ha,
        yield_range_tonnes=range_total,
        confidence=confidence,
        method=method,
        model_version=model_version,
        season=season,
        recommendation=recommendation,
        created_at=datetime.now(timezone.utc).isoformat(),
    )


def _build_recommendation(
    data: FarmData,
    yield_per_ha: float,
    crop_info: dict,
    in_season: bool,
    entry: Optional[dict] = None,
    adjusted: bool = False,
) -> str:
    parts = []
    if entry is None:
        parts.append(
            f"No harvest records exist for {data.crop} in our dataset, so this is a rough rule-based estimate."
        )
    elif not entry["has_local_records"]:
        parts.append(
            f"There are no harvest records for {data.crop} in {data.state}; "
            "this estimate is borrowed from other states, so treat it with extra caution."
        )
    if entry is not None and adjusted:
        parts.append("Your soil and fertiliser answers adjust the estimate by rule of thumb, not by tested data.")
    if not in_season:
        parts.append(
            f"{data.crop.title()} is best planted in the {crop_info['season']} season — "
            "this estimate assumes normal growing conditions, so treat it with extra caution."
        )
    if data.soil_quality == "poor":
        parts.append("Soil is poor — consider organic compost or NPK 15-15-15 before planting.")
    if data.fertilizer_kg_per_ha is None or data.fertilizer_kg_per_ha < 100:
        parts.append("Apply 100-150 kg/ha of fertilizer to lift yield by ~20%.")
    if yield_per_ha < _national_average(data.crop):
        parts.append("Predicted yield is below the national average; review irrigation and inputs.")
    if not parts:
        parts.append("Conditions look favourable — proceed with planting on schedule.")
    return " ".join(parts)


@app.get("/", tags=["meta"])
def root():
    return {
        "name": "AgriAI API",
        "version": "1.1.0",
        "model_version": YIELD_MODEL["model_version"] if YIELD_MODEL else None,
        "author": "Juliet Chinenye Duru",
        "docs": "/docs",
    }


@app.post("/predict", response_model=PredictionResponse, tags=["predictions"])
def predict_yield(farm_data: FarmData) -> PredictionResponse:
    """Estimate yield for the given farm data, with an 80% range where the trained model covers the crop."""
    result = _compute_prediction(farm_data)
    _prediction_history.append(result.model_dump())
    if len(_prediction_history) > 500:
        _prediction_history.pop(0)
    return result


@app.get("/regions", tags=["reference"])
def list_regions():
    """Return all 36 Nigerian states plus the FCT, grouped by geopolitical zone."""
    grouped: dict[str, list[str]] = {}
    for state, region in STATE_TO_REGION.items():
        grouped.setdefault(region, []).append(state)
    for region in grouped:
        grouped[region].sort()
    return {"count": len(NIGERIAN_STATES), "states": NIGERIAN_STATES, "by_region": grouped}


@app.get("/crops", tags=["reference"])
def list_crops():
    """Return the catalogue of supported crops with their agronomic profile."""
    return {
        "count": len(SUPPORTED_CROPS),
        "crops": [
            {
                "name": name,
                **info,
                "method": "data-driven" if YIELD_MODEL and name in YIELD_MODEL["crops"] else "expert-rule",
            }
            for name, info in SUPPORTED_CROPS.items()
        ],
    }


@app.get("/seasons/current", tags=["reference"])
def current_season():
    """Return the current Nigerian farming season."""
    return _current_season()


@app.get("/insights/regional-summary", tags=["insights"])
def regional_summary():
    """Aggregate yield benchmarks for each Nigerian geopolitical zone."""
    summary = []
    for region, info in REGIONAL_YIELD_INDEX.items():
        states = sorted([s for s, r in STATE_TO_REGION.items() if r == region])
        summary.append({
            "region": region,
            "states": states,
            "avg_rainfall_mm": info["rainfall_mm"],
            "yield_multiplier": info["yield_multiplier"],
            "performance": _performance_label(info["yield_multiplier"]),
        })
    return {"regions": summary, "generated_at": datetime.now(timezone.utc).isoformat()}


def _performance_label(multiplier: float) -> str:
    if multiplier >= 1.15:
        return "high"
    if multiplier >= 1.0:
        return "above-average"
    if multiplier >= 0.85:
        return "average"
    return "below-average"


@app.get("/history", tags=["predictions"])
def get_history(limit: int = 50):
    """Return the most recent saved predictions (newest first)."""
    if limit < 1 or limit > 500:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="limit must be between 1 and 500",
        )
    return {
        "count": len(_prediction_history),
        "predictions": list(reversed(_prediction_history))[:limit],
    }


# Lambda entry point — Mangum translates API Gateway HTTP API (payload v2.0)
# events into ASGI requests that FastAPI can handle.
# Note: _prediction_history is in-memory and resets on each Lambda cold start.
handler = Mangum(app, lifespan="off")
