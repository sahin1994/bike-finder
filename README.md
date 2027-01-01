# Bike Finder

[![checks](https://github.com/sahin1994/bike-finder/actions/workflows/checks.yml/badge.svg)](https://github.com/sahin1994/bike-finder/actions/workflows/checks.yml)

**Will there still be a bike when you get there?**

The map says 2 bikes. You walk over, and they are gone. Bike Finder reads New York's public bike feed every minute and predicts, for about 2,400 stations, the chance that you find a bike (or a free dock) when you arrive. Afterwards it checks whether it was right.

![The app on a live map. Asking for 3 bikes and a later arrival turns more stations red, and a click on a station shows its chance over the next hour](docs/images/demo.gif)

It is a complete machine learning system, from the raw feed to the map: streaming data, two models, retraining, monitoring, and a Kubernetes setup that I broke on purpose to see what happens. Everything in it is open source, and it all runs on one computer.

> **Status:** it has been running on my own computer since December 30, 2026. There is no public website. The final test, on a month that no model has seen, is still to come.

**On this page:** [how it works](#how-it-works) | [how good it is](#how-good-is-it) | [new versions](#how-a-new-version-goes-live) | [what breaks](#what-happens-when-things-break) | [try it](#try-it) | [find your way around](#find-your-way-around)

## How it works

```mermaid
flowchart LR
  feed([Live feed]) -->|every minute| collector
  collector --> readings[/Kafka: readings/]
  readings --> recorder --> files[(Parquet files)]
  readings --> clues[clue maker] --> topic[/Kafka: clues/]
  files -.->|after a restart| clues
  topic --> ours[predictor: arrivals and departures] --> redis[(Redis)] --> app[API and web app]
  topic --> check[predictor: LightGBM]
  ours --> db[(PostgreSQL)]
  check --> db
  readings --> checker --> db --> app
```

Each service is one small Python file in [`src/bike_finder/services`](src/bike_finder/services).

**The main model predicts movement, not the answer.** A small PyTorch network estimates how fast bikes leave and arrive at each station. Probability math turns those speeds into the chance of 0, 1, 2 ... bikes after any number of minutes. So one model can answer "3 bikes in 45 minutes" and "a free dock in 10", and your browser does the last step while you drag the slider.

**A second model checks the first.** LightGBM gets the same data, but nobody sees its answers. If it keeps winning, something is wrong with the main model.

| Part | Built with |
|---|---|
| Streaming and storage | Kafka, Parquet, PostgreSQL, Redis |
| Models | PyTorch, LightGBM, scikit-learn, DuckDB, pandas |
| Training and versions | Dagster, MLflow |
| App | FastAPI, React, TypeScript, MapLibre |
| Running and watching it | Docker, Kubernetes, Prometheus, Grafana, GitHub Actions |

Why I built it this way is in [Decisions](docs/decisions.md).

## How good is it?

Stations rarely run empty, so "right 97.5% of the time" is easy: just say nothing will change. That never warns you about the case that matters. So I look only at stations that have a bike now, let each model warn about the riskiest 1% of moments, and count how many of those stations really ran out.

On October 11 to 31, 2026, which no model had learned from:

| Model | Warnings that came true | Stations that ran out, found |
|---|---|---|
| "It stays as it is" | 1% | 1% |
| Averages of similar moments | 29% | 21% |
| Logistic regression | 30% | 22% |
| LightGBM | 38% | 28% |
| A network that sees the whole city | 38% | 28% |
| **Arrivals and departures** (used in the app) | **38%** | **27%** |

Three very different models end at the same score. I take that as a sign that the limit is in the data, not in the model. I chose the last one because it answers more questions, not because it scores better.

**What the numbers don't say**

- 6 of 10 warnings are still wrong. People are hard to predict.
- I looked at these October days several times while building, so the scores may be a little too good. November 2026 is the final test. Its answers stay closed until the model is finished, and I will use them once.
- **Live, the warnings are right less often: 433 of 1,957, or 22%,** in the first days (December 30 to January 1). Stations also ran out less than half as often as in October, which leaves fewer warnings to get right. The percentages themselves still match what happens, as the chart on the left shows.

![The track record page: the live predictions lie close to the line where the promised chance equals what happened](docs/images/record.png)

More numbers, and the four notebooks behind them, are in [Models](docs/models.md).

## How a new version goes live

```mermaid
flowchart LR
  files[(Archive and own recordings)] --> check[Check the data] --> train[Train] --> compare{As good as the live one?}
  compare -->|no| kept[(Kept in MLflow)]
  compare -->|yes| hidden[Runs along, hidden] --> you{A person decides} --> live[Live]
  live -.->|one click back| older[An older version]
```

After a week of new recordings, Dagster trains both models again. A new version must be at least as good as the live one on days that neither has seen. Then it runs along in the real city without anyone seeing its answers, and a person decides in the app whether it goes live.

I rehearsed this on October: two more weeks of data changed the score by 0.3 points at most. That is why nothing goes live by itself.

![The page Models shows which version is live, its last test, and when the next training starts](docs/images/models.png)

## What happens when things break

The same programs also run in a small Kubernetes cluster: two computers, simulated in Docker. A script breaks things on purpose while a pretend visitor asks for the city ten times a second.

| What breaks | Until everything works again | Requests without an answer |
|---|---|---|
| One copy of the app is killed | 5 s | 0 of 131 |
| A version that cannot start is released | 122 s, then taken back by itself | 0 of 1,259 |
| Many visitors come at once | 25 s until a third copy helps | 0 of 818 |
| Kafka and the database are killed | 5 s | 0 of 131 |
| One of the two computers goes away | 75 s | 0 of 849 |

The last one went badly the first time: 1,043 of 1,072 requests got no answer. Kubernetes did its job, but three of my settings were wrong, and each had looked fine on its own. [Kubernetes](docs/kubernetes.md) tells what they were.

Prometheus and Grafana watch the services and the model. An alarm goes off when the feed is late, when the percentages stop matching what happens, or when the city looks different from the training data.

![The Grafana page: age of the newest reading, how honest the percentages are, and which clues differ from the training](docs/images/grafana.png)

## Try it

You need Docker, [uv](https://docs.astral.sh/uv/) and Node 24. The bike data and the models are not in this repository, so the first start downloads 53 MB and trains the models on your computer.

```bash
git clone https://github.com/sahin1994/bike-finder.git
cd bike-finder
make setup data prepare train up
```

| Page | What you see |
|---|---|
| http://localhost:8065 | The app |
| http://localhost:8065/api/docs | The API |
| http://localhost:3070 | Grafana |
| http://localhost:3080 | Dagster |
| http://localhost:5065 | MLflow |

`make` lists all commands, `make status` shows what every service did last, and `make down` stops everything. I have only run it on a Mac with an M5 Pro and 48 GB of memory.

`make test` runs all tests. They use a made-up city, so they need no bike data.

## Find your way around

| Folder | What is in it |
|---|---|
| [`notebooks`](notebooks) | Start here for the data science: exploring, comparing, and the two networks |
| [`src/bike_finder`](src/bike_finder) | Clues, models, retraining, the live services and the API |
| [`web`](web) | The web app |
| [`docker`](docker) and [`k8s`](k8s) | The images, the monitoring, and the files for Kubernetes |
| [`scripts`](scripts) | Dagster and MLflow, the cluster, and the rehearsals |
| [`tests`](tests) | The Python tests. The browser tests are in `web/tests` |
| [`docs`](docs) | [Models](docs/models.md), [decisions](docs/decisions.md) and [Kubernetes](docs/kubernetes.md) |

## The data

The live numbers come from the operator's public feed, under its [data policy](https://citibikenyc.com/data-sharing-policy). The history comes from Max Halford's [bike-sharing-history](https://github.com/MaxHalford/bike-sharing-history), which saves that feed every 12 minutes. The data may not be republished as a dataset, so it is not in this repository, and you download it yourself. This project is not connected to or approved by the operator.

The map is from [OpenFreeMap](https://openfreemap.org), with data from OpenStreetMap.

## License

The code is under the [MIT license](LICENSE). The font Overpass has [its own](web/src/assets/overpass-LICENSE.txt).
