import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { get, type Pipeline, type Record as RecordAnswer } from "../api/client";
import { ago } from "../lib/words";

type Facts = { [name: string]: number | string };
interface Stop {
  name: string;
  text: string;
  tools: string;
  service?: string; // its name in /api/pipeline
  facts?: (facts: Facts) => string;
}
const count = (value?: number | string) => Number(value ?? 0).toLocaleString("en-US");

const STOPS: Stop[] = [
  {
    name: "Street",
    text: "Every station reports its bikes and free docks. The city's bike share publishes them as an open live feed.",
    tools: "Live feed (GBFS)",
    service: "collector",
    facts: (f) => `${count(f.bikes)} bikes parked at ${count(f.stations)} open stations`,
  },
  {
    name: "Collect",
    text: "A small service fetches the feed every minute, checks it, and puts it in a queue. If a later step stops, its readings wait there.",
    tools: "Python, Kafka, Parquet",
    service: "recorder",
    facts: (f) => `${count(f.waiting)} readings wait for the next file`,
  },
  {
    name: "Clues",
    text: "Turns readings into clues: how many bikes left lately, how it was yesterday, how full the neighbors are.",
    tools: "Python, pandas",
    service: "clue_maker",
    facts: (f) =>
      `${f.clues} clues for ${count(f.stations)} stations, from ${f.days} days of history`,
  },
  {
    name: "Predict",
    text: "The network predicts how fast bikes leave and arrive at every station. A second model runs along as a check.",
    tools: "PyTorch, LightGBM",
    service: "predictor_arrivals",
    facts: (f) =>
      `${count(f.at_risk)} stations with a bike have a 30% risk to have none in half an hour`,
  },
  {
    name: "Check",
    text: "Remembers what the models said. When the time has passed, it looks at what really happened and keeps the score.",
    tools: "PostgreSQL",
    service: "checker",
    facts: (f) => `${count(f.checked)} predictions checked at the last reading`,
  },
  {
    name: "Answer",
    text: "Your browser gets the newest speeds and turns them into the chance of 0, 1, 2 or more bikes, for any walk. No AI model needed here.",
    tools: "Redis, FastAPI",
  },
  {
    name: "You",
    text: "You see one clear percentage, and a safer station nearby if there is one.",
    tools: "React, MapLibre",
  },
];

export function Inside({ now }: { now: number }) {
  const [chosen, setChosen] = useState(3);
  const pipeline = useQuery({
    queryKey: ["pipeline"],
    queryFn: () => get<Pipeline>("/api/pipeline"),
    refetchInterval: 10_000,
  });
  const record = useQuery({
    queryKey: ["record"],
    queryFn: () => get<RecordAnswer>("/api/record"),
  });
  const services = pipeline.data?.services ?? {};
  const late = (stop: Stop) => {
    const service = stop.service && services[stop.service];
    return service ? now - new Date(service.at).getTime() > 5 * 60_000 : false;
  };
  const stop = STOPS[chosen] as Stop;
  const service = stop.service ? services[stop.service] : undefined;
  const right = (model: string) =>
    record.data?.trained.find((one) => one.name === model)?.scores["all clues"]?.right;

  return (
    <main className="page text">
      <h1>From the street to your phone</h1>
      <p className="lead">
        Every minute, a new reading of all stations rides along this route. Pick a stop to see what
        it is doing now.
      </p>
      <ol className="route">
        {STOPS.map((one, i) => (
          <li key={one.name} className={late(one) ? "late" : ""}>
            <button type="button" aria-pressed={i === chosen} onClick={() => setChosen(i)}>
              <i />
              {one.name}
              {late(one) && <small> (late)</small>}
            </button>
          </li>
        ))}
      </ol>
      <section className="stop" aria-live="polite">
        <div>
          <h2>{stop.name}</h2>
          <p>{stop.text}</p>
        </div>
        <dl>
          <dt>Built with</dt>
          <dd>{stop.tools}</dd>
          {service && (
            <>
              <dt>Last reading done {ago(service.at, now)}</dt>
              <dd>{stop.facts?.(service.facts)}</dd>
            </>
          )}
        </dl>
      </section>

      <section className="split">
        <div>
          <h2>Two models, one in charge</h2>
          <p>
            Both predict every minute, but you only see the first. Every answer is checked, so we
            would notice if the second one became clearly better. New versions are trained with
            Dagster and kept in MLflow: see <a href="#models">Models</a>.
          </p>
          <div className="models">
            <div className="model live">
              <h3>Arrivals and departures</h3>
              <p>Shown in the app</p>
              <b>{right("arrivals")?.toFixed(1) ?? "–"}%</b>
              <span>of warnings came true in the test</span>
            </div>
            <div className="model">
              <h3>LightGBM</h3>
              <p>Runs along, not shown</p>
              <b>{right("lightgbm")?.toFixed(1) ?? "–"}%</b>
              <span>of warnings came true in the test</span>
            </div>
          </div>
        </div>
        <div>
          <h2>What wakes us up</h2>
          <ul className="alarms">
            <li>
              <b>The feed is late.</b> No new reading for 5 minutes. The app then says so at the
              top.
            </li>
            <li>
              <b>The percentages drift.</b> It says 80%, but it happens only 60% of the time.
            </li>
            <li>
              <b>The city changes.</b> Winter, or a big event: the clues look different from what
              the model learned.
            </li>
          </ul>
        </div>
      </section>
    </main>
  );
}
