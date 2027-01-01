# Kubernetes

`make up` is all you need to use the app. The same programs also run in a small Kubernetes cluster on your computer, the way a company would run them. It runs next to `make up`, with its own Kafka, database and recordings.

You need [k3d](https://k3d.io) and kubectl (`brew install k3d kubectl`), about 3 GB of free memory in Docker, and `make studio`, because the models come from MLflow.

| Command | What it does |
|---|---|
| `make cluster` | Starts the cluster, or continues after a pause |
| `make release` | Builds your changes and brings them to the cluster. A version that does not work is taken back by itself |
| `make drill` | Breaks things on purpose, and counts the requests that fail (about nine minutes) |
| `make cluster-stop` | Pauses the cluster. The data stays |

The app is at http://localhost:8075, and Grafana at http://grafana.localhost:8075.

```mermaid
flowchart LR
  you([Visitor]) --> door[Front door] --> app1[App] & app2[App]
  subgraph cluster [Cluster of two computers]
    door
    app1
    app2
    pipeline[Collector, recorder, clue maker, predictors, checker]
    storage[(Kafka, Redis, PostgreSQL)]
  end
  app1 & app2 & pipeline --> storage
  mlflow[(MLflow)] -->|the live models| app1 & app2 & pipeline
```

The files are in [`k8s/base`](../k8s/base). What is special about a cluster on one computer is in [`k8s/local`](../k8s/local), so a cloud needs only a small folder of its own.

## The lost computer

In the hardest drill, one of the two computers goes away. The first time, nearly every request failed for 108 seconds: 1,043 of 1,072. Kubernetes did what it should. Three things of mine were wrong:

1. The app said "not ready" when Redis was away, so the healthy copy stopped too. Now it answers with the last city it knows.
2. The front door itself ran on the lost computer. Now each computer has one, and it asks another copy when the first does not answer within half a second.
3. After a release, both copies of the app could end up on the same computer, because the old copies were counted when the new ones were spread. Now they are not.

Since then, the same drill ends with 0 of 849.

## How it is set up

**A stuck service is restarted.** Every service touches a file each second, and Kubernetes looks at the age of that file. A service that hangs without crashing is noticed too.

**Models come from MLflow, not from a shared disk.** A small helper next to each predictor follows the live version, so one click on the page Models reaches the cluster as well.

**No program gets more rights than it needs.** None of them runs as root or can change its own files. Only the project's own programs can reach the database, and its password exists only inside the cluster.

## What this does not show

Both computers are simulated in Docker on one machine. It has not run in a cloud, and if that machine stops, everything stops.
