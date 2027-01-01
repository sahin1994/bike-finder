import type { Page } from "@playwright/test";
import type { City, Pipeline, Record, Run, Studio, Version } from "../src/api/client";

/** A made-up city around Penn Station: the real bike data may not be shared. */
export function city(minutesOld = 1): City {
  const calm: [number, number, number][] = [[0.5, 0.5, 1]];
  const busy: [number, number, number][] = [[9, 0.5, 1]];
  const station = (id: number, name: string, north: number, bikes: number, speeds = calm) => ({
    id,
    name,
    at: [-73.9905, 40.7499 + north] as [number, number],
    bikes,
    room: 20,
    speeds,
  });
  return {
    reading: new Date(Date.now() - minutesOld * 60_000).toISOString(),
    version: "test",
    stations: [
      station(1, "First Ave & A St", 0.001, 0),
      station(2, "Second Ave & B St", 0.002, 2, busy),
      station(3, "Third Ave & C St", 0.003, 12),
      ...Array.from({ length: 6 }, (_, i) => station(10 + i, `Far St ${i}`, 0.02 + i / 500, 10)),
    ],
  };
}

const at = () => new Date(Date.now() - 20_000).toISOString();
export const pipeline = (): Pipeline => ({
  services: {
    collector: { at: at(), reading: at(), facts: { stations: 2442, bikes: 36040 } },
    recorder: { at: at(), reading: at(), facts: { waiting: 4 } },
    clue_maker: { at: at(), reading: at(), facts: { stations: 2442, clues: 27, days: 3.5 } },
    predictor_arrivals: { at: at(), reading: at(), facts: { stations: 2442, at_risk: 31 } },
    checker: { at: new Date(Date.now() - 900_000).toISOString(), reading: at(), facts: {} },
  },
});

export const record = (): Record => {
  const score = {
    model: "arrivals",
    moments: 24000,
    warnings: 200,
    came_true: 70,
    ran_out: 300,
    honesty_error: 18,
    promises: [
      [2, 2.2, 23000],
      [35, 33, 900],
      [92, 80, 10],
    ] as [number, number, number][],
  };
  return {
    since: "2026-12-30",
    live: [10, 30, 60].map((wait) => ({ ...score, wait })),
    days: [
      { day: "2026-12-30", model: "arrivals", warnings: 100, came_true: 30 },
      { day: "2026-12-31", model: "arrivals", warnings: 100, came_true: 40 },
    ],
    replay: {
      made_at: "2026-12-31T15:00:00Z",
      wait: 30,
      stations: [
        { name: "First Ave & A St", risk: 0.9, bikes: 1, later: 0 },
        { name: "Second Ave & B St", risk: 0.8, bikes: 2, later: 3 },
      ],
    },
    trained: ["arrivals", "lightgbm"].map((name) => ({
      name,
      version: "test",
      learned_from: "2026-09-18",
      learned_until: "2026-10-31",
      scores: { "all clues": { right: 37.7, found: 27.5 } },
    })),
  };
};

const version = (number: number, state: Version["state"], right: number): Version => ({
  number,
  state,
  made_at: at(),
  learned_from: "2026-09-18",
  learned_until: `2026-10-${10 + number}`,
  examples: 12_000_000,
  live_since: state === "live" || state === "was live" ? at() : null,
  test: {
    new: { right, found: 27.5, honesty_error: 17.7 },
    live: number === 1 ? null : { right: 36.1, found: 26, honesty_error: 17.9 },
    since: "2026-10-28",
    until: "2026-10-31",
    passed: state !== "did not pass",
    why: "It did about as well as the live version.",
  },
  link: `http://localhost:5065/${number}`,
});

export const run = (more: Partial<Run> = {}): Run => ({
  id: "abc",
  job: "retrain",
  about: null,
  state: "done",
  started: at(),
  ended: at(),
  steps: { check: "done", train: "done", compare: "done", save: "done" },
  problem: null,
  link: "http://localhost:3080/runs/abc",
  ...more,
});

export const studio = (more: Partial<Studio> = {}): Studio => ({
  dagster: "http://localhost:3080",
  mlflow: "http://localhost:5065",
  hours: 60,
  hours_needed: 168,
  models: [
    {
      name: "arrivals",
      in_use: "id-2",
      switching: false,
      versions: [
        version(4, "next", 38.4),
        version(3, "did not pass", 30.1),
        version(2, "live", 37.2),
        version(1, "was live", 36.5),
      ],
      hidden: {
        hours: 30,
        moments: 360_000,
        new: { right: 35.2, found: 24.1, honesty_error: 16.2 },
        live: { right: 33.9, found: 23.8, honesty_error: 16.2 },
      },
    },
    {
      name: "lightgbm",
      in_use: "id-1",
      switching: false,
      versions: [version(1, "live", 38.2)],
      hidden: null,
    },
  ],
  runs: [run()],
  ...more,
});

/** Answers for the API, and keeps the tests away from the internet. */
export async function pretend(page: Page, answers: { [path: string]: unknown } = {}) {
  const all: { [path: string]: unknown } = {
    "/api/city": city(),
    "/api/record": record(),
    "/api/pipeline": pipeline(),
    "/api/studio": studio(),
    ...answers,
  };
  await page.route("**/api/*", (route) => {
    const answer = all[new URL(route.request().url()).pathname];
    return answer
      ? route.fulfill({ json: answer })
      : route.fulfill({ status: 503, json: { detail: "There is no prediction yet." } });
  });
  await page.route("https://tiles.openfreemap.org/**", (route) =>
    route.fulfill({
      json: {
        version: 8,
        sources: {},
        layers: [],
        glyphs: "https://tiles.openfreemap.org/{fontstack}/{range}.pbf",
      },
    }),
  );
}
