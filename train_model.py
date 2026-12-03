# I train and evaluate the AgriAI yield model on HarvestStat Africa + NASA POWER data and export it for the API.
"""
Reproduces every number in the AgriAI Insight research paper.

Inputs
  --harveststat  hvstat_africa_data_v1.2.csv  (HarvestStat Africa, Lee et al. 2025,
                 Scientific Data 12:690, doi:10.1038/s41597-025-05001-z;
                 https://github.com/HarvestStat/HarvestStat-Africa, folder public/)
  --weather      nasa_weather_nigeria.csv     (made by research/get_nasa_weather.py)

Outputs (in --out, default research/results/)
  weather_validation.csv   weather feature sets compared on 2014-2018 (trained on <=2013)
  yearly_test_results.csv  year-by-year test 2014-2023, each year predicted from earlier years only
  yearly_test_by_crop.csv  the same, by crop
  ../../backend/src/yield_model.json   the deployed model (lookup table for 2024 onwards)

Run from the repository root:
  pip install -r research/requirements.txt
  python research/train_model.py --harveststat path/to/hvstat_africa_data_v1.2.csv \
                                 --weather research/data/nasa_weather_nigeria.csv
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from src.main import REGIONAL_YIELD_INDEX, STATE_TO_REGION, SUPPORTED_CROPS  # noqa: E402

PRODUCT_TO_CROP = {
    "Maize": "maize", "Rice": "rice", "Cassava": "cassava", "Yams": "yam", "Sorghum": "sorghum",
    "Millet": "millet", "Groundnuts (In Shell)": "groundnut", "Tomato": "tomato",
}
HS_TO_APP_STATE = {"Federal Capital Territory": "FCT"}
# Main rainy season by zone (author's choice from Nigeria's broad rainfall belts)
RAINY_SEASON = {"North-West": range(6, 10), "North-East": range(6, 10), "North-Central": range(5, 11),
                "South-West": range(3, 11), "South-East": range(3, 11), "South-South": range(3, 11)}
CORE = ["crop_c", "state_c", "year", "sc_mean"]
INTERVAL_LEVEL = 0.80
CAL_YEARS = 5          # range width for year Y comes from forecast errors in the 5 years before Y
MIN_CAL = 30           # fewer crop-specific errors than this -> use all crops' errors


def load(harveststat, weather):
    h = pd.read_csv(harveststat, low_memory=False)
    h = h[(h.country_code == "NG") & h["yield"].notna() & (h.qc_flag == 0) & h["product"].isin(PRODUCT_TO_CROP)].copy()
    h["crop"] = h["product"].map(PRODUCT_TO_CROP)
    h = h.rename(columns={"admin_1": "state", "harvest_year": "year"})
    h["state"] = h.state.replace(HS_TO_APP_STATE)

    w = pd.read_csv(weather)
    w["state"] = w.state.replace(HS_TO_APP_STATE)
    w["zone"] = w.state.map(STATE_TO_REGION)
    w["rs"] = [m in RAINY_SEASON[z] for m, z in zip(w.month, w.zone)]
    to_mm = lambda x: (x * 30.4).sum()
    gs = w[w.month.between(4, 10)].groupby(["state", "year"]).agg(
        gs_rain_mm=("rain_mm_per_day", to_mm), gs_temp_c=("temp_mean_c", "mean"),
        gs_tmax_c=("temp_max_c", "mean"), gs_rh=("humidity_pct", "mean"))
    rs = w[w.rs].groupby(["state", "year"]).agg(
        rs_rain_mm=("rain_mm_per_day", to_mm), rs_temp_c=("temp_mean_c", "mean"),
        rs_tmax_c=("temp_max_c", "mean"), rs_rh=("humidity_pct", "mean"),
        rs_dry_months=("rain_mm_per_day", lambda x: (x * 30.4 < 50).sum()))
    ann = w.groupby(["state", "year"]).agg(ann_rain_mm=("rain_mm_per_day", to_mm))
    d = h.merge(gs.join(rs).join(ann).reset_index(), on=["state", "year"], how="left")
    assert d.gs_rain_mm.notna().all(), "weather missing for some state-years"
    d["pred_rules"] = [expert_rule(s, c) for s, c in zip(d.state, d.crop)]
    return d


def expert_rule(state, crop):
    """The app's original engine with its defaults: medium soil, zone-average rainfall, no fertiliser."""
    z = REGIONAL_YIELD_INDEX[STATE_TO_REGION[state]]
    return SUPPORTED_CROPS[crop]["avg_yield_t_ha"] * z["yield_multiplier"] * min(1.2, max(0.5, z["rainfall_mm"] / 1200))


def add_features(train, other, crops, states):
    sc = train.groupby(["state", "crop"])["yield"].mean()
    cm = train.groupby("crop")["yield"].mean()
    clim = train.groupby("state")[["rs_rain_mm", "rs_temp_c", "rs_tmax_c", "gs_rain_mm", "gs_temp_c"]].mean()
    out = []
    for x in (train.copy(), other.copy()):
        x["crop_c"] = pd.Categorical(x.crop, categories=crops).codes
        x["state_c"] = pd.Categorical(x.state, categories=states).codes
        x["sc_mean"] = [sc.get((s, c), cm[c]) for s, c in zip(x.state, x.crop)]
        for col in clim.columns:
            if col in x:
                x[col + "_anom"] = x[col] - x.state.map(clim[col])
        out.append(x)
    return out


def fit_predict(train, other, feats, crops, states):
    other = other[other.crop.isin(train.crop.unique())]
    tr, ot = add_features(train, other, crops, states)
    model = HistGradientBoostingRegressor(
        max_iter=400, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=20,
        l2_regularization=1.0, random_state=0,
        categorical_features=[f in ("crop_c", "state_c") for f in feats])
    model.fit(tr[feats], np.log(tr["yield"]))
    return np.exp(model.predict(ot[feats])), ot


def mdape(y, p):
    return 100 * np.median(np.abs(p - y) / y)


def weather_validation(d, crops, states):
    variants = {
        "no weather": CORE,
        "Apr-Oct weather": CORE + ["gs_rain_mm", "gs_temp_c", "gs_tmax_c", "gs_rh", "ann_rain_mm"],
        "regional rainy season": CORE + ["rs_rain_mm", "rs_temp_c", "rs_tmax_c", "rs_rh", "rs_dry_months"],
        "Apr-Oct, difference from normal": CORE + ["gs_rain_mm_anom", "gs_temp_c_anom"],
        "regional season, difference from normal": CORE + ["rs_rain_mm_anom", "rs_temp_c_anom", "rs_tmax_c_anom", "rs_dry_months"],
    }
    tr, va = d[d.year <= 2013], d[d.year.between(2014, 2018)]
    rows = []
    for name, feats in variants.items():
        p, t = fit_predict(tr, va, feats, crops, states)
        rows.append({"features": name, "n": len(t), "MdAPE_pct": round(mdape(t["yield"].values, p), 2),
                     "MAE_t_ha": round(float(np.abs(p - t["yield"]).mean()), 3)})
    return pd.DataFrame(rows)


def rolling_forecasts(d, crops, states, first=2004, last=2023):
    parts = []
    for year in range(first, last + 1):
        tr, te = d[d.year < year], d[d.year == year]
        p, t = fit_predict(tr, te, CORE, crops, states)
        sc = tr.groupby(["state", "crop"])["yield"].mean()
        cm = tr.groupby("crop")["yield"].mean()
        t = t.assign(pred_model=p, pred_hist=[sc.get((s, c), cm[c]) for s, c in zip(t.state, t.crop)])
        parts.append(t[["state", "crop", "year", "yield", "pred_rules", "pred_hist", "pred_model"]])
    p = pd.concat(parts, ignore_index=True)
    p["abs_log_err"] = np.abs(np.log(p["yield"]) - np.log(p.pred_model))
    return p


def half_width(pool, crop):
    own = pool[pool.crop == crop].abs_log_err
    return float((own if len(own) >= MIN_CAL else pool.abs_log_err).quantile(INTERVAL_LEVEL))


def add_ranges(p):
    lo, hi = [], []
    for _, r in p.iterrows():
        pool = p[(p.year < r.year) & (p.year >= r.year - CAL_YEARS)]
        w = half_width(pool, r.crop) if len(pool) else np.nan
        lo.append(r.pred_model * np.exp(-w))
        hi.append(r.pred_model * np.exp(w))
    return p.assign(lo=lo, hi=hi, inside=lambda x: (x["yield"] >= x.lo) & (x["yield"] <= x.hi))


def summary(g):
    return pd.Series({
        "n": len(g),
        "current_rules_pct": mdape(g["yield"], g.pred_rules),
        "past_average_pct": mdape(g["yield"], g.pred_hist),
        "trained_model_pct": mdape(g["yield"], g.pred_model),
        "range_inside_pct": 100 * g.inside.mean(),
    })


def export_model(d, forecasts, crops, states, path, harveststat, weather):
    """Train on every year and store the 2024+ estimate for each state x crop, with its 80% range."""
    next_year = int(d.year.max()) + 1
    grid = pd.DataFrame([(s, c, next_year) for c in crops for s in states], columns=["state", "crop", "year"])
    p, g = fit_predict(d, grid, CORE, crops, states)
    seen = set(zip(d.state, d.crop))
    recent = forecasts[forecasts.year > forecasts.year.max() - CAL_YEARS]
    widths = {c: half_width(recent, c) for c in crops}
    table = {}
    for (s, c), est in zip(zip(g.state, g.crop), p):
        w = widths[c]
        table.setdefault(c, {})[s] = {
            "t_ha": round(float(est), 3),
            "low_t_ha": round(float(est * np.exp(-w)), 3),
            "high_t_ha": round(float(est * np.exp(w)), 3),
            "has_local_records": (s, c) in seen,
        }
    model = {
        "model_version": f"hgb-{next_year}",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "trained_on": f"HarvestStat Africa v1.2, Nigeria, harvest years {int(d.year.min())}-{int(d.year.max())}, qc_flag 0",
        "interval_level": INTERVAL_LEVEL,
        "inputs": {"harveststat": Path(harveststat).name, "weather": Path(weather).name},
        "crops": table,
    }
    path.write_text(json.dumps(model, indent=1) + "\n", encoding="utf-8")
    return model


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--harveststat", required=True)
    ap.add_argument("--weather", required=True)
    ap.add_argument("--out", default=str(ROOT / "research" / "results"))
    ap.add_argument("--model-out", default=str(ROOT / "backend" / "src" / "yield_model.json"))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    d = load(args.harveststat, args.weather)
    crops, states = sorted(d.crop.unique()), sorted(STATE_TO_REGION)
    print(f"{len(d)} state-crop-year records, {d.year.min()}-{d.year.max()}")

    wv = weather_validation(d, crops, states)
    wv.to_csv(out / "weather_validation.csv", index=False)
    print("\nWeather check (train <=2013, validate 2014-2018):\n" + wv.to_string(index=False))

    f = add_ranges(rolling_forecasts(d, crops, states))
    test = f[f.year >= 2014]
    yearly = test.groupby("year").apply(summary)
    yearly.loc["All 2014-2023"] = summary(test)
    by_crop = test.groupby("crop").apply(summary)
    yearly.round(1).to_csv(out / "yearly_test_results.csv")
    by_crop.round(1).to_csv(out / "yearly_test_by_crop.csv")
    print("\nYear-by-year test:\n" + yearly.round(1).to_string())
    print("\nBy crop:\n" + by_crop.round(1).to_string())

    m = export_model(d, f, crops, states, Path(args.model_out), args.harveststat, args.weather)
    print(f"\nSaved {args.model_out} ({m['model_version']})")


if __name__ == "__main__":
    main()
