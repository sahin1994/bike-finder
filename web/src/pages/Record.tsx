import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { get, type Record as RecordAnswer, type Score } from "../api/client";
import { Switch } from "../components/Switch";
import { clock, day, plural } from "../lib/words";

const NAMES: { [model: string]: string } = {
  arrivals: "Arrivals and departures, used in the app",
  lightgbm: "LightGBM, runs along as a check",
};
// From notebook 2, on the same days
const SIMPLE = [
  { name: "Averages of similar moments", right: 29.3, found: 21.2 },
  { name: "“It stays as it is now”", right: 1.4, found: 1.0 },
];
const ENOUGH = 20; // fewer predictions than this in a group say little

export function Record({ now }: { now: number }) {
  const record = useQuery({
    queryKey: ["record"],
    queryFn: () => get<RecordAnswer>("/api/record"),
    refetchInterval: 60_000,
  });
  if (!record.data) {
    return (
      <main className="page text">
        <h1>Does it keep its promises?</h1>
        <p className="lead">{record.isError ? record.error.message : "Adding up the scores."}</p>
      </main>
    );
  }
  const { live, replay, trained, since } = record.data;
  const ours = live.filter((score) => score.model === "arrivals").sort((a, b) => a.wait - b.wait);

  return (
    <main className="page text">
      <h1>Does it keep its promises?</h1>
      <p className="lead">
        When Bike Finder says 80%, it should happen 8 times out of 10. We check our answers as soon
        as the time has passed.
      </p>
      {ours.length > 0 && since ? (
        <Live scores={ours} days={record.data.days} since={since} now={now} />
      ) : (
        <p className="lead">
          <strong>No live answers are checked yet.</strong> The first ones follow about 10 minutes
          after the start.
        </p>
      )}
      {replay && <Replay replay={replay} />}
      <section>
        <h2>The test before it went live</h2>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Model</th>
                <th>Warnings that came true</th>
                <th>Empty stations found</th>
              </tr>
            </thead>
            <tbody>
              {trained.map((model) => (
                <tr key={model.name} className={model.name === "arrivals" ? "ours" : ""}>
                  <td>{NAMES[model.name] ?? model.name}</td>
                  <td>{model.scores["all clues"]?.right?.toFixed(1)}%</td>
                  <td>{model.scores["all clues"]?.found?.toFixed(1)}%</td>
                </tr>
              ))}
              {SIMPLE.map((guess) => (
                <tr key={guess.name}>
                  <td>{guess.name}</td>
                  <td>{guess.right.toFixed(1)}%</td>
                  <td>{guess.found.toFixed(1)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="note">
          On October 11 to 31, 2026, about 30 minutes ahead, for the riskiest 1% of moments. The
          models had not seen these days. The versions in the app then learned from them too.
        </p>
      </section>
    </main>
  );
}

function Live(props: { scores: Score[]; days: RecordAnswer["days"]; since: string; now: number }) {
  const [wait, setWait] = useState("30");
  const score = props.scores.find((one) => `${one.wait}` === wait) ?? (props.scores[0] as Score);
  const options = Object.fromEntries(props.scores.map((one) => [one.wait, `${one.wait} min`]));
  const days = props.days.filter((day) => day.model === "arrivals" && day.warnings > 0);
  const cameTrue = days.reduce((sum, day) => sum + day.came_true, 0);
  const warnings = days.reduce((sum, day) => sum + day.warnings, 0);

  return (
    <section className="split">
      <div>
        <h2>What it said, and what happened</h2>
        <p>Every dot is a group of live predictions. On the line means honest.</p>
        <div className="tools">
          <Switch label="How far ahead" options={options} value={wait} onChange={setWait} dark />
        </div>
        <Promises score={score} />
        <p className="note">
          {plural(score.moments, "prediction")} since {day(props.since)}. Small dots stand for fewer
          than {ENOUGH} predictions.
        </p>
      </div>
      <div>
        <h2>Its strongest warnings</h2>
        <p>The riskiest 1% of moments, 30 minutes ahead. This many came true each day.</p>
        {warnings > 0 ? (
          <>
            <Days days={days} />
            <p className="note">
              {cameTrue.toLocaleString("en-US")} of {plural(warnings, "warning")} came true. People
              are hard to predict, and that is why we show a percentage and not a promise.
            </p>
          </>
        ) : (
          <p className="note">The first ones follow 30 minutes after the start.</p>
        )}
      </div>
    </section>
  );
}

function Promises({ score }: { score: Score }) {
  const [size, left, bottom] = [400, 44, 42];
  const x = (value: number) => left + (value / 100) * (size - left - 10);
  const y = (value: number) => 10 + (1 - value / 100) * (size - 10 - bottom);
  return (
    <svg
      viewBox={`0 0 ${size} ${size}`}
      role="img"
      aria-label={score.promises
        .map(([said, real]) => `It said ${said}%, and it happened ${real}% of the time.`)
        .join(" ")}
    >
      {[0, 25, 50, 75, 100].map((value) => (
        <g key={value}>
          <line x1={left} x2={size - 10} y1={y(value)} y2={y(value)} stroke="#d9dedb" />
          <text x={left - 8} y={y(value) + 5} textAnchor="end">
            {value}%
          </text>
          <text x={x(value)} y={size - 22} textAnchor="middle">
            {value}%
          </text>
        </g>
      ))}
      <line
        x1={x(0)}
        y1={y(0)}
        x2={x(100)}
        y2={y(100)}
        stroke="#9aa39e"
        strokeWidth="2"
        strokeDasharray="6 5"
      />
      {score.promises.map(([said, real, count]) => (
        <circle
          key={said}
          cx={x(said)}
          cy={y(real)}
          r={count < ENOUGH ? 4 : 8}
          fill="#00734c"
          stroke="#fff"
          strokeWidth="2"
        >
          <title>{`It said ${said}%. It happened ${real}% of the time (${plural(count, "prediction")}).`}</title>
        </circle>
      ))}
      <text className="strong" x={left + 10} y={y(100) + 22}>
        How often the station was empty
      </text>
      <text className="strong" x={size - 10} y={size - 2} textAnchor="end">
        Chance it gave for "empty"
      </text>
    </svg>
  );
}

function Days({ days }: { days: RecordAnswer["days"] }) {
  const [width, height] = [480, 330];
  const step = Math.min(90, (width - 30) / days.length);
  const up = (value: number) => 24 + (1 - value / 100) * (height - 60);
  const every = Math.ceil(days.length / 6);
  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={days
        .map((d) => `${day(d.day)}: ${d.came_true} of ${d.warnings} came true.`)
        .join(" ")}
    >
      {[0, 25, 50, 75, 100].map((value) => (
        <g key={value}>
          <line x1="40" x2={width} y1={up(value)} y2={up(value)} stroke="#d9dedb" />
          <text x="34" y={up(value) + 5} textAnchor="end">
            {value}%
          </text>
        </g>
      ))}
      {days.map((one, i) => {
        const share = (100 * one.came_true) / one.warnings;
        return (
          <g key={one.day}>
            <rect
              x={44 + i * step}
              y={up(share)}
              width={step - 8}
              height={up(0) - up(share)}
              rx="3"
              fill="#00734c"
            >
              <title>{`${day(one.day)}: ${one.came_true} of ${one.warnings} came true`}</title>
            </rect>
            {i % every === 0 && (
              <text x={40 + i * step + step / 2} y={height - 12} textAnchor="middle">
                {day(one.day)}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}

function Replay({ replay }: { replay: NonNullable<RecordAnswer["replay"]> }) {
  const [when, setWhen] = useState<"before" | "later">("before");
  const empty = replay.stations.filter((station) => station.later === 0).length;
  const start = clock(replay.made_at);
  return (
    <section>
      <h2>
        The {replay.stations.length} riskiest stations at {start}
      </h2>
      <p>
        All of them still had a bike. {replay.wait} minutes later, {empty} of them were empty.
      </p>
      <div className="tools">
        <Switch
          label="Before or after"
          options={{ before: `${start}, bikes then`, later: `${replay.wait} minutes later` }}
          value={when}
          onChange={setWhen}
          dark
        />
      </div>
      <ol className="replay">
        {replay.stations.map((station) => {
          const bikes = when === "before" ? station.bikes : station.later;
          return (
            <li key={station.name} className={bikes ? "" : "empty"}>
              <span>{station.name}</span>
              <b>{bikes ? plural(bikes, "bike") : "Empty"}</b>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
