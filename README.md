<div align="center">

AgriAI AI Yield Intelligence for Nigerian Farmers

**A data gap that costs Nigeria's smallholder farmers real yield, closed one prediction at a time.**

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React Native](https://img.shields.io/badge/React_Native-0.74-61DAFB?style=for-the-badge&logo=react&logoColor=black)](https://reactnative.dev/)
[![AWS Lambda](https://img.shields.io/badge/AWS_Lambda-eu--west--1-FF9900?style=for-the-badge&logo=awslambda&logoColor=white)](https://aws.amazon.com/lambda/)
[![Backend tests](https://img.shields.io/github/actions/workflow/status/JulietChinenyeDuru/agriAI-insights/test-backend.yml?style=for-the-badge&label=tests)](.github/workflows/test-backend.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge)](LICENSE)
[![Live App](https://img.shields.io/badge/Live_App-Netlify-00C7B7?style=for-the-badge&logo=netlify&logoColor=white)](https://agriai-insight.netlify.app)


[Live App](https://agriai-insight.netlify.app) · [Problem](#-the-problem) · [Architecture](#-system-architecture) · [API](#-api-reference) · [Install](#-installation) · [Impact](#-real-world-impact) · [Research](#-research--academic-context) · [Roadmap](#-roadmap)

</div>

---

The Problem

Nigerian agriculture employs a substantial share of the national labour force, yet productivity per hectare remains among the lowest globally. Research on smallholder farming across sub-Saharan Africa (including Nigeria) has found no meaningful productivity growth over the past decade, despite the availability of higher-yielding inputs and practices. The root cause is not effort, it is information asymmetry. While farmers in Iowa, Punjab, and the Netherlands plant against satellite imagery, soil-sensor telemetry, and ML-driven yield models, the smallholder in Borno, Kebbi, or Cross River plants against memory of last year's rain.



### How AgriAI Solves It

AgriAI is a Nigeria-first, mobile-first decision support system that puts a yield estimate and planting advice directly into a farmer's hand, designed for low-cost Android phones and slow connections, in any of Nigeria's six geopolitical zones.

> **About the yield engine.** For maize, rice, cassava, yam, sorghum, millet, groundnut and tomato, estimates come from a gradient-boosted model trained on 25 years (1999–2023) of state-level harvest records from [HarvestStat Africa](https://doi.org/10.1038/s41597-025-05001-z). In a year-by-year test (2014–2023, each year predicted only from earlier years) its typical error was **15%**, against **46%** for the original hand-set rules. Every estimate comes with a range that contained the real yield 85% of the time in that test (target 80%). Cocoa and plantain are not in the dataset and still use the original rules. See [Research](#research--academic-context).

| Pain Point                                                  | AgriAI's Response                                                                                          |
| ----------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| Farmers don't know what their land *can* yield              | A POST to `/predict` returns tonnes-per-hectare grounded in regional rainfall × soil × fertilizer × season |
| No localized agronomic guidance                             | Every prediction returns a context-aware recommendation (e.g. "apply 100–150 kg/ha NPK", "switch season")  |
| Extension officers can't reach 36M farmers                  | A serverless FastAPI backend on AWS Lambda that scales with demand, plus a React Native client             |
| Connectivity gaps in rural areas                            | Saved predictions are kept on the device (AsyncStorage, last 100) and can be reviewed offline              |
| Crop calendars vary across regions but advice is one-size   | Six-zone yield index (North-West, North-East, North-Central, South-West, South-East, South-South)         |

---

System Architecture

This diagram shows what is deployed today.

```
   ┌────────────────────────────────────────────────────────────┐
   │  FARMER'S ANDROID / iOS DEVICE                             │
   │  React Native + Expo client                                │
   │  • Home · Prediction · Results · History screens           │
   │  • ApiService: fetch with 15 s timeout                     │
   │  • AsyncStorage: last 100 saved predictions, offline view  │
   └───────────────────────────┬────────────────────────────────┘
                               │ HTTPS · JSON
                               ▼
   ┌────────────────────────────────────────────────────────────┐
   │  AWS · eu-west-1 · provisioned with CloudFormation         │
   │                                                            │
   │  API Gateway (HTTP API)                                    │
   │          │                                                 │
   │          ▼                                                 │
   │  AWS Lambda (Python 3.12) · FastAPI via Mangum             │
   │    /predict  /regions  /crops  /seasons/current            │
   │    /insights/regional-summary  /history                    │
   │          │                                                 │
   │          ▼                                                 │
   │  Yield engine (in-process, no ML libraries at runtime)     │
   │    src/yield_model.json: estimate + 80% range for each     │
   │    state × crop (8 crops), exported by                     │
   │    research/train_model.py                                 │
   │    × soil and fertiliser rule-of-thumb adjustments         │
   │    Cocoa, plantain: original expert rules, no range        │
   └────────────────────────────────────────────────────────────┘

   OFFLINE (research/, run by hand)
   HarvestStat Africa yields ──┐
   NASA POWER weather ─────────┼─▶ train_model.py ─▶ year-by-year
                               │   test vs expert-rule baseline
                               └─▶ yield_model.json ─▶ deployed

   External uptime monitoring: UptimeRobot
   CI/CD: GitHub Actions (backend tests; Lambda, website and
          mobile deploy workflows)
```

**Implementation notes.**
- Server-side `/history` is held in memory and resets when Lambda starts a new instance; there is no database. Durable history lives on the device.
- `yield_range_per_hectare` / `yield_range_tonnes` give the 80% range; `confidence` is that range's target coverage (0.80), or `null` for rule-based crops.
- Soil and fertiliser inputs scale the trained estimate by rule of thumb; this adjustment is not learned from data. The `rainfall_mm` input no longer changes the trained estimate, because state-level weather did not improve accuracy in testing.
- For 37 of the 296 state × crop pairs there are no harvest records; the model borrows from other states and the response says so.
- The `monitoring/` folder holds optional Prometheus, Grafana and Zipkin configurations for local experiments; they are not wired into the deployed backend.

---

 API Reference

The backend exposes **seven endpoints**, all returning JSON, all auto-documented at `/docs` (Swagger UI) and `/redoc`.

| # | Method | Endpoint                       | Purpose                                                                   |
| - | ------ | ------------------------------ | ------------------------------------------------------------------------- |
| 1 | `GET`  | `/`                            | Service metadata · version · author · docs link                           |
| 2 | `POST` | `/predict`                     | Run the yield engine on a farm-data payload; returns yield + advice       |
| 3 | `GET`  | `/regions`                     | All 36 Nigerian states + FCT, grouped by geopolitical zone                |
| 4 | `GET`  | `/crops`                       | Catalogue of supported crops with avg yield, season, and region fit       |
| 5 | `GET`  | `/seasons/current`             | Current Nigerian farming season (rainy ↔ dry / Harmattan)                 |
| 6 | `GET`  | `/insights/regional-summary`   | Aggregate yield benchmarks per zone rainfall, multiplier, performance   |
| 7 | `GET`  | `/history?limit=N`             | Most recent server-side predictions, newest first (max 500)               |

 Example: `POST /predict`

```bash
curl -X POST http://localhost:8000/predict \
  -H "Content-Type: application/json" \
  -d '{
        "state": "Kano",
        "crop": "maize",
        "farm_size_hectares": 2.5
      }'
```

```json
{
  "prediction_id": "7782bd3e-39a3-4046-a1a8-03f2941f3cd8",
  "state": "Kano",
  "region": "North-West",
  "crop": "maize",
  "farm_size_hectares": 2.5,
  "predicted_yield_tonnes": 7.57,
  "predicted_yield_per_hectare": 3.03,
  "yield_range_per_hectare": [2.62, 3.51],
  "yield_range_tonnes": [6.55, 8.77],
  "confidence": 0.8,
  "method": "data-driven",
  "model_version": "hgb-2024",
  "season": "dry",
  "recommendation": "Maize is best planted in the rainy season — this estimate assumes normal growing conditions, so treat it with extra caution. Apply 100-150 kg/ha of fertilizer to lift yield by ~20%.",
  "created_at": "2026-12-03T22:36:30.363084+00:00"
}
```

---

Tech Stack

| Layer                 | Technology                                   | Why it was chosen                                                  |
| --------------------- | -------------------------------------------- | ------------------------------------------------------------------ |
| Mobile UI             | **React Native 0.74** + **Expo 51**          | Single codebase for Android (primary) + iOS; EAS builds            |
| Mobile navigation     | **@react-navigation/native-stack 6**         | Native-feel transitions on low-end Android devices                 |
| Offline persistence   | **@react-native-async-storage 1.23**         | Saved predictions remain viewable without a connection             |
| API framework         | **FastAPI 0.115**                            | Auto-generated OpenAPI docs; typed request handling                |
| Data validation       | **Pydantic 2.9**                             | Rejects invalid states, crops and out-of-range inputs              |
| Lambda adapter        | **Mangum 0.17**                              | Runs the FastAPI app unchanged on AWS Lambda                       |
| Language (backend)    | **Python 3.12**                              | Mature data/ML ecosystem; readable for academic collaborators      |
| Yield model           | **scikit-learn gradient boosting**, exported to JSON | Trained offline; the API reads a lookup file, so Lambda needs no ML libraries |
| Research data         | **HarvestStat Africa** v1.2, **NASA POWER**  | Open, citable state-level yields and weather                       |
| Cloud                 | **AWS Lambda + API Gateway HTTP API**, eu-west-1 | Serverless, pay-per-request, no servers to manage              |
| Infrastructure as code| **AWS CloudFormation**                       | `infrastructure/lambda.yaml`, `infrastructure/s3-website.yaml`     |
| Uptime monitoring     | **UptimeRobot**                              | External checks on the live API                                    |
| CI/CD                 | **GitHub Actions**                           | Backend tests on every push/PR; deploys on `main`                  |
| Licence               | **MIT**                                      | Free reuse, modification and citation                              |

---

Installation

Prerequisites
- **Python 3.10+** (3.12 recommended)
- **Node.js 18+** and **npm 9+**
- **Expo Go** app installed on your phone (Android or iOS) for live preview

1️⃣ Backend setup (FastAPI)

```bash
# from the repository root
cd backend

# create and activate an isolated environment
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

# install pinned dependencies
pip install -r requirements.txt

# run the API with auto-reload
uvicorn src.main:app --reload --host 0.0.0.0 --port 8000
```

The interactive API docs are then live at <http://localhost:8000/docs>.

2️⃣ Mobile app setup (React Native + Expo)

```bash
cd mobile

npm install
npx expo start
```

A QR code prints in the terminal. Open it in the **Expo Go** app on a real device (emulators don't reflect real low-end performance).

By default the app calls the deployed API. To point it at another backend (e.g. your laptop over LAN):

```bash
EXPO_PUBLIC_AGRIAI_API_URL=http://192.168.1.20:8000 npx expo start
```

3️⃣ Running tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest -v
```

The backend suite (`backend/tests/`) checks the trained model file and its ranges, the expert-rule baseline formula, season handling, recommendations, input validation and all seven endpoints. It runs automatically in GitHub Actions on every push and pull request. Mobile tests are not yet written.

---

 Screenshots

| Home (current season) | Prediction form | AI results |
| --<img width="1906" height="922" alt="image" src="https://github.com/user-attachments/assets/7bb3e7e5-2de4-45a8-a78f-ce3e5fff3d90" />
<img width="1917" height="867" alt="image" src="https://github.com/user-attachments/assets/211e2479-c91e-40bb-b1a2-d3367fb29cde" />

Prediction form 
<img width="1917" height="875" alt="image" src="https://github.com/user-attachments/assets/a1e2b7e3-54b5-4ff6-ab28-6a356482ee1b" />

AI results
<img width="1917" height="840" alt="image" src="https://github.com/user-attachments/assets/a7b1e30b-6376-4b1b-b244-977e23fd859c" />

| History (saved predictions) 
<img width="1897" height="917" alt="image" src="https://github.com/user-attachments/assets/46ed2f29-b79f-4870-9a22-6787bbede8d7" />
Real-World Impact

Who benefits

**Nigeria's smallholder farmers** the intended primary user base, reachable at scale through low-cost Android devices and 3G connectivity.
- State agricultural extension officers AgriAI gives them a scalable triage tool: a tablet, an internet connection, and they can serve hundreds of farmers a week instead of dozens.
- **Cooperatives and input-finance lenders** better yield priors translate directly into better collateral models.
- **Agritech researchers**open API and open licence make AgriAI a citable benchmark for downstream work.

 Coverage all 36 states + the FCT

| Zone           | States                                                                                          |
| -------------- | ----------------------------------------------------------------------------------------------- |
| North-West     | Kano · Kaduna · Katsina · Jigawa · Kebbi · Sokoto · Zamfara                                     |
| North-East     | Borno · Yobe · Bauchi · Gombe · Adamawa · Taraba                                                |
| North-Central  | Plateau · Nasarawa · Niger · Kwara · Kogi · Benue · **FCT**                                     |
| South-West     | Lagos · Ogun · Oyo · Osun · Ondo · Ekiti                                                        |
| South-East     | Anambra · Enugu · Imo · **Abia** · Ebonyi                                                       |
| South-South    | Rivers · Bayelsa · Delta · Edo · Cross River · Akwa Ibom                                        |

Automated tests check that every state above maps to a zone and is served by `/regions`, `/predict` and `/insights/regional-summary`.

 Advancing the African tech ecosystem

- **Open source by default.**any Nigerian  or pan-African engineer can fork, extend, or self-host without negotiating a commercial licence.
- **Locally grounded data model.** The yield engine encodes Nigerian agronomic reality (Harmattan timing, North-East rainfall scarcity, South-East cassava dominance) instead of bolting Nigeria onto a model trained on temperate latitudes.
- **Talent flywheel.** The codebase is intentionally readable typed Pydantic models, named factors, no opaque ML so that an undergraduate at **Abia State University** can run it, modify the factor model, and publish a follow-up paper without first wrestling a research framework into shape.
- **Architectural blueprint.** The FastAPI + React Native + AWS pattern is reusable for adjacent African verticals: aquaculture in Lagos, livestock in Kaduna, agroforestry in Cross River.

---

 Research & Academic Context

This project is part of the author's academic work affiliated with **Abia State University, Nigeria**, and draws on three research strands:

1. **Yield estimation for sub-Saharan smallholders.** Subnational yield data for Nigeria is scarce, so many decision-support tools rely on expert rules. AgriAI makes such a rule set explicit and testable, so it can be benchmarked against data-driven models.
2. **Mobile-first information systems for low-resource settings.** Design choices such as on-device storage of saved predictions, pickers instead of free-text inputs and small JSON payloads are aimed at low-end phones and unreliable connections.
3. **Serverless delivery for developing economies.** Running the API on AWS Lambda keeps hosting costs close to zero when traffic is low.

A research software paper is in preparation.

**Reproducing the results.** Everything is in `research/`:

```bash
pip install -r research/requirements.txt
# HarvestStat data: https://github.com/HarvestStat/HarvestStat-Africa (public/hvstat_africa_data_v1.2.csv)
python research/train_model.py --harveststat path/to/hvstat_africa_data_v1.2.csv \
                               --weather research/data/nasa_weather_nigeria.csv
```

This writes `research/results/` and rebuilds `backend/src/yield_model.json`. The weather file can be re-downloaded with `python research/get_nasa_weather.py`.

**Results** (year-by-year test, 2014–2023, 2,175 state-crop-years; typical = median absolute percentage error):

| Method | Typical error |
| --- | --- |
| Original expert rules | 45.9% |
| Each state-crop's past average | 24.9% |
| Trained model | 15.3% |

Adding NASA POWER weather (four different summaries) did not improve accuracy on the 2014–2018 validation years, so the deployed model uses state, crop, year and each state-crop's past average yield. Full tables: `research/results/`.

**Data sources.** Lee, D. et al. (2025). HarvestStat Africa – Harmonized subnational crop statistics for sub-Saharan Africa. *Scientific Data* 12, 690. https://doi.org/10.1038/s41597-025-05001-z · NASA POWER (https://power.larc.nasa.gov), monthly point data, AG community.

---

Roadmap

| #  | Milestone                                          | What it unlocks                                                                  |
| -- | -------------------------------------------------- | -------------------------------------------------------------------------------- |
| 01 | **Farm-level data**                                | Learn soil and fertiliser effects from data instead of rules of thumb            |
| 02 | **Cocoa and plantain data**                        | Replace the last two rule-based crops with trained estimates                     |
| 03 | **Satellite-derived NDVI fusion**                  | Add vegetation-health signals from Sentinel-2                                    |
| 04 | **Hausa, Yoruba & Igbo localisation**              | Reach farmers who don't use English as a first language                          |
| 05 | **USSD / SMS fallback channel**                    | Serve farmers on feature phones                                                  |
| 06 | **Market price overlay**                           | Pair yield estimates with commodity prices → expected revenue                    |
| 07 | **Persistent server-side history**                 | Keep predictions across Lambda restarts                                          |
| 08 | **Federated learning across cooperatives**         | Improve the model without centralising raw farm data                             |

---

Contributing

AgriAI is **open source and Nigerian-built** and contributions from anywhere are explicitly welcome.

1. Fork the repository.
2. Create a feature branch: `git checkout -b feat/your-feature`.
3. Run the backend test suite locally: `cd backend && pytest`.
4. Submit a PR with a clear description and, where relevant, before/after screenshots.

If you are a **Nigerian undergraduate, graduate student, or extension officer**, please open an issue first  there may be a research-track contribution path with co-authorship.

Areas where help is most useful right now:
- Translating the mobile app into **Hausa, Yoruba, or Igbo**.
- Sourcing **farm-level yield, soil and fertiliser data** to replace the rule-of-thumb adjustments.
- Writing **mobile tests** (Jest + React Native Testing Library).

---

License

Released under the [MIT License](LICENSE). © 2026 Juliet Chinenye Duru.

---

 Author

<table>
  <tr>
    <td width="180" valign="top">
      <img src="https://github.com/JulietChinenyeDuru.png" alt="Juliet Chinenye Duru" width="160" />
    </td>
    <td valign="top">
      <h3>Juliet Chinenye Duru</h3>
      <p><em>Academic Researcher · Data Engineer · Cloud &amp; AI DevOps Enthusiast</em></p>
      <p>
         <strong>Abia State University, Nigeria</strong><br/>
         GitHub: <a href="https://github.com/JulietChinenyeDuru">@JulietChinenyeDuru</a><br/>
         durujulietchinenye@gmail.com /duru.juliet@abiastateuniversity.edu.ng
      </p>
      <p>
        Juliet builds open-source, cloud-native data systems for African agricultural and public-sector use cases.
        Her work bridges peer-reviewed research and shipped production code turning academic insight into
        software that runs on the phone of a farmer in Umuahia or Kano, not just on a poster at a conference.
      </p>
    </td>
  </tr>
</table>

---


---

<div align="center">

**Built For Nigerian farmers · For the global open-source commons.**

*If this project advances your work, please consider citing it and starring the repository.*

</div>
