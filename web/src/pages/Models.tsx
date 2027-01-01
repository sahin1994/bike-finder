import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  get,
  type Marks,
  type ModelStory,
  post,
  type Run,
  type Studio,
  type Version,
} from "../api/client";
import { ago, days, plural } from "../lib/words";

const NAMES: { [model: string]: string } = {
  arrivals: "Arrivals and departures",
  lightgbm: "LightGBM",
};
const JOBS: { [model: string]: string } = {
  arrivals: "Answers in the app",
  lightgbm: "Checks the answers, hidden",
};
const STEPS = {
  check: "Check the data",
  train: "Train",
  compare: "Compare",
  save: "Save",
};
const STATES = { waiting: "waiting", running: "busy", done: "done", failed: "failed" };
const PATIENCE = 72; // hours a new version should run along before you decide

/** Something the reader can do: it starts a job in Dagster. */
type Act = (path: string) => void;

export function Models({ now }: { now: number }) {
  const queries = useQueryClient();
  const studio = useQuery({
    queryKey: ["studio"],
    queryFn: () => get<Studio>("/api/studio"),
    // While something runs, look more often
    refetchInterval: (query) =>
      query.state.data?.runs.some(busy) || query.state.data?.models.some((m) => m.switching)
        ? 3_000
        : 15_000,
  });
  const action = useMutation({
    mutationFn: (path: string) => post(path),
    onSettled: () => queries.invalidateQueries({ queryKey: ["studio"] }),
  });

  if (!studio.data) {
    return (
      <main className="page text">
        <h1>Every new version has to earn its place</h1>
        <p className="lead">{studio.isError ? studio.error.message : "Looking up the versions."}</p>
      </main>
    );
  }
  const { models, runs, dagster, mlflow } = studio.data;
  const off = [dagster ? "" : "Dagster", mlflow ? "" : "MLflow"].filter(Boolean).join(" and ");
  const working = action.isPending || runs.some((run) => run.job !== "retrain" && busy(run));

  return (
    <main className="page text">
      <h1>Every new version has to earn its place</h1>
      <p className="lead">
        The city changes, so the models learn again from newer days. A new version is tested, then
        runs along without being seen. It only goes live when you say so.
      </p>
      {off && (
        <p className="notice" role="status">
          <b>
            {off} {dagster || mlflow ? "is" : "are"} off.
          </b>{" "}
          The app keeps answering, but you cannot train or switch. Start them with{" "}
          <code>make studio</code>.
        </p>
      )}
      {action.isError && (
        <p className="notice bad" role="alert">
          <b>That did not work.</b> {action.error.message}
        </p>
      )}
      {models
        .filter((model) => model.versions.some((version) => version.state === "next"))
        .map((model) => (
          <Decision key={model.name} model={model} act={action.mutate} working={working} />
        ))}
      {models.length > 0 && (
        <section className="split live-now">
          {models.map((model) => (
            <LiveNow key={model.name} model={model} now={now} />
          ))}
        </section>
      )}
      {dagster && <Training studio={studio.data} now={now} act={action.mutate} />}
      {models.length > 0 && (
        <Versions models={models} act={action.mutate} working={working || !dagster} />
      )}
      {runs.length > 0 && <Diary runs={runs} now={now} />}
      <p className="note doors">
        {dagster && (
          <a href={dagster} target="_blank" rel="noreferrer">
            Open Dagster
          </a>
        )}
        {mlflow && (
          <a href={mlflow} target="_blank" rel="noreferrer">
            Open MLflow
          </a>
        )}
      </p>
    </main>
  );
}

const busy = (run: Run) => run.state === "running" || run.state === "waiting";

function LiveNow({ model, now }: { model: ModelStory; now: number }) {
  const live = model.versions.find((version) => version.state === "live");
  if (!live) return null;
  return (
    <div>
      <h2>{NAMES[model.name]}</h2>
      <p className="job">{JOBS[model.name]}</p>
      <p className="sign">Version {live.number}</p>
      <dl className="facts">
        <dt>Learned from</dt>
        <dd>{days(live.learned_from, live.learned_until)}</dd>
        <dt>Live since</dt>
        <dd>{live.live_since ? ago(live.live_since, now) : "–"}</dd>
        <dt>Its last test</dt>
        <dd>{live.test.new.right.toFixed(1)}% of warnings came true</dd>
      </dl>
      {model.switching && (
        <p className="note" role="status">
          Switching. The next reading, within a minute or two, uses this version.
        </p>
      )}
    </div>
  );
}

/** The moment that needs a person: both versions, side by side, and two buttons. */
function Decision({ model, act, working }: { model: ModelStory; act: Act; working: boolean }) {
  const [sure, setSure] = useState(false);
  const next = model.versions.find((version) => version.state === "next") as Version;
  const live = model.versions.find((version) => version.state === "live");
  const hidden = model.hidden;
  const waited = hidden?.hours ?? 0;
  const enough = waited >= PATIENCE;

  return (
    <section className="decision">
      <h2>
        {NAMES[model.name]}: version {next.number} is waiting for you
      </h2>
      <p>
        It learned from {days(next.learned_from, next.learned_until)}. {next.test.why}
      </p>
      <div className="split">
        <Duel
          title="The test"
          about={`On ${days(next.test.since, next.test.until)}, which neither version had seen.`}
          fresh={next}
          live={live}
          marks={next.test.live ? { fresh: next.test.new, live: next.test.live } : null}
        />
        <Duel
          title="Running along"
          about={
            hidden
              ? `In the live city, on the same ${plural(hidden.moments, "moment")}.`
              : "Its first live answers can be checked half an hour after it started."
          }
          fresh={next}
          live={live}
          marks={hidden ? { fresh: hidden.new, live: hidden.live } : null}
        />
      </div>
      <Progress
        label="Time it ran along"
        value={waited}
        goal={PATIENCE}
        text={
          enough
            ? `${Math.round(waited)} hours. That is enough to decide.`
            : `${Math.round(waited)} of ${PATIENCE} hours. Better wait: one evening says little.`
        }
      />
      {sure ? (
        <div className="buttons">
          <p>
            <b>Put version {next.number} live?</b> You can always go back
            {live && ` to version ${live.number}`}.
          </p>
          <button
            type="button"
            className="main"
            disabled={working}
            onClick={() => act(`/api/studio/${model.name}/live/${next.number}`)}
          >
            {working ? "Switching" : "Yes, go live"}
          </button>
          <button type="button" className="plain" onClick={() => setSure(false)}>
            Not yet
          </button>
        </div>
      ) : (
        <div className="buttons">
          <button type="button" className="main" disabled={working} onClick={() => setSure(true)}>
            Put version {next.number} live
          </button>
          <button
            type="button"
            className="plain"
            disabled={working}
            onClick={() => act(`/api/studio/${model.name}/stop`)}
          >
            Turn it down
          </button>
        </div>
      )}
    </section>
  );
}

// Smaller differences than `luck` mean nothing, so they are not shown as a win. The same numbers
// decide whether a version passes, see retraining.py
const ROWS: { key: keyof Marks; name: string; unit: string; luck: number; lower?: boolean }[] = [
  { key: "right", name: "Warnings that came true", unit: "%", luck: 1 },
  { key: "found", name: "Empty stations found", unit: "%", luck: 1 },
  { key: "honesty_error", name: "Error in the percentages", unit: "", luck: 0.1, lower: true },
];

function Duel(props: {
  title: string;
  about: string;
  fresh: Version;
  live?: Version;
  marks: { fresh: Marks; live: Marks } | null;
}) {
  const { marks, fresh, live } = props;
  return (
    <div>
      <h3>{props.title}</h3>
      <p className="note">{props.about}</p>
      {marks && (
        <table className="duel">
          <thead>
            <tr>
              <th>
                <span className="unseen">Score</span>
              </th>
              <th>Version {fresh.number}, new</th>
              <th>{live ? `Version ${live.number}, live` : "Live"}</th>
            </tr>
          </thead>
          <tbody>
            {ROWS.map(({ key, name, unit, luck, lower }) => {
              const gain = (marks.fresh[key] - marks.live[key]) * (lower ? -1 : 1);
              const [wins, loses] = [gain > luck, gain < -luck];
              return (
                <tr key={key}>
                  <td>
                    {name}
                    {lower && <small> (lower is better)</small>}
                  </td>
                  <td className={wins ? "wins" : ""}>
                    {marks.fresh[key].toFixed(1)}
                    {unit}
                    {wins && <span className="unseen"> (better)</span>}
                  </td>
                  <td className={loses ? "wins" : ""}>
                    {marks.live[key].toFixed(1)}
                    {unit}
                    {loses && <span className="unseen"> (better)</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {marks && (
        <p className="note">
          Bold means clearly better. Smaller differences than {ROWS[0]?.luck} point are luck.
        </p>
      )}
    </div>
  );
}

function Training({ studio, now, act }: { studio: Studio; now: number; act: Act }) {
  const last = studio.runs.find((run) => run.job === "retrain");
  const training = last && busy(last);
  const { hours, hours_needed: needed } = studio;
  const elsewhere = hours === null; // the app in Kubernetes has no readings to train on
  const ready = !elsewhere && hours >= needed;
  const left = elsewhere ? 0 : Math.ceil((needed - hours) / 24);
  return (
    <section>
      <h2>{training ? "A training is running" : "The next training"}</h2>
      <p>
        {training
          ? `Started ${ago(last.started, now)}. Both models learn, one after the other.`
          : elsewhere
            ? "This copy of the app has no readings to learn from. It gets every new version from the computer where the training runs."
            : "It starts by itself after a week of new readings. Only the hours this computer was awake count."}
      </p>
      {!training && !elsewhere && (
        <Progress
          label="New readings"
          value={hours}
          goal={needed}
          text={
            ready
              ? `${Math.floor(hours)} hours are recorded. That is enough.`
              : `${Math.floor(hours)} of ${needed} hours are recorded. About ${plural(left, "day")} to go.`
          }
        />
      )}
      {last && !training && <h3 className="last">The last training, {ago(last.started, now)}</h3>}
      {last && (
        <ol className="route four">
          {Object.entries(STEPS).map(([key, name]) => {
            const state = last.steps[key] ?? "waiting";
            return (
              <li key={key} className={state}>
                <i />
                <b>{name}</b>
                <small>{STATES[state]}</small>
              </li>
            );
          })}
        </ol>
      )}
      {last?.problem && (
        <p className="notice bad">
          <b>The last training stopped.</b> {last.problem}{" "}
          <a href={last.link} target="_blank" rel="noreferrer">
            See every step in Dagster
          </a>
        </p>
      )}
      {!training && ready && (
        <div className="buttons">
          <button type="button" className="main" onClick={() => act("/api/studio/train")}>
            {last?.problem ? "Try again" : "Train now"}
          </button>
        </div>
      )}
    </section>
  );
}

function Progress(props: { label: string; value: number; goal: number; text: string }) {
  const share = Math.min(100, (100 * props.value) / props.goal);
  return (
    <div className="progress">
      <div
        className="track"
        role="progressbar"
        aria-label={props.label}
        aria-valuenow={Math.round(share)}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <span style={{ width: `${share}%` }} />
      </div>
      <p>{props.text}</p>
    </div>
  );
}

const FATE: { [state in Version["state"]]: string } = {
  live: "Live",
  next: "Runs along",
  "was live": "Was live before",
  "did not pass": "Did not pass the test",
  "not used": "Passed, not used",
};

function Versions({ models, act, working }: { models: ModelStory[]; act: Act; working: boolean }) {
  const [asked, setAsked] = useState("");
  return (
    <section>
      <h2>All versions</h2>
      <div className="scroll">
        <table className="versions">
          <thead>
            <tr>
              <th>Version</th>
              <th>Learned from</th>
              <th>Warnings right in its test</th>
              <th>What became of it</th>
            </tr>
          </thead>
          {models.map((model) => (
            <tbody key={model.name}>
              <tr>
                <th colSpan={4} scope="rowgroup">
                  {NAMES[model.name]}
                </th>
              </tr>
              {model.versions.map((version) => {
                const key = `${model.name} ${version.number}`;
                return (
                  <tr key={key} className={version.state === "live" ? "ours" : ""}>
                    <td>
                      <a href={version.link} target="_blank" rel="noreferrer">
                        Version {version.number}
                      </a>
                    </td>
                    <td>{days(version.learned_from, version.learned_until)}</td>
                    <td>
                      {version.test.new.right.toFixed(1)}%
                      {version.test.live && (
                        <small> (live then: {version.test.live.right.toFixed(1)}%)</small>
                      )}
                    </td>
                    <td>
                      {FATE[version.state]}
                      {version.state === "was live" && (
                        <button
                          type="button"
                          className="link"
                          disabled={working}
                          onClick={() => {
                            if (asked !== key) return setAsked(key);
                            setAsked("");
                            act(`/api/studio/${model.name}/live/${version.number}`);
                          }}
                        >
                          {asked === key ? "Sure? Put it live" : "Go back to it"}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          ))}
        </table>
      </div>
      <p className="note">
        Tests are on different days, so only compare the two numbers in one row. Every version is
        kept in MLflow with its files and scores.
      </p>
    </section>
  );
}

const WORDS: { [job: string]: string } = {
  retrain: "Training of both models",
  go_live: "Put live",
  stop_running_along: "Turned down",
};

function Diary({ runs, now }: { runs: Run[]; now: number }) {
  return (
    <section>
      <h2>What happened lately</h2>
      <ul className="alarms diary">
        {runs.map((run) => (
          <li key={run.id}>
            <a href={run.link} target="_blank" rel="noreferrer">
              {WORDS[run.job] ?? run.job}
              {run.about && `: ${NAMES[run.about.split(" ")[0] as string] ?? ""}`}
              {run.about?.includes("version") && `, ${run.about.split(" ").slice(1).join(" ")}`}
            </a>
            <span className={run.state}>
              {STATES[run.state]}, {ago(run.started, now)}
              {run.ended && `, took ${took(run)}`}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function took(run: Run) {
  const seconds = (new Date(run.ended as string).getTime() - new Date(run.started).getTime()) / 1e3;
  return seconds < 90
    ? plural(Math.round(seconds), "second")
    : plural(Math.round(seconds / 60), "minute");
}
