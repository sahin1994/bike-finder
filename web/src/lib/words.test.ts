import { expect, test } from "vitest";
import { walk } from "./places";
import { ago, clock, level, need, percent, plural } from "./words";

test("the color always fits the number you see", () => {
  expect([percent(0.896), level(0.896)]).toEqual(["90%", "good"]);
  expect([percent(0.694), level(0.694)]).toEqual(["69%", "risky"]);
});

test("never promises 0% or 100%", () => {
  expect([percent(0), percent(1)]).toEqual(["1%", "99%"]);
});

test("words fit the numbers", () => {
  expect(plural(1, "bike")).toBe("1 bike");
  expect(plural(2442, "station")).toBe("2,442 stations");
  expect(need("dock", 1)).toBe("a free dock");
  expect(need("bike", 3)).toBe("3 bikes");
});

test("shows the time in New York, wherever you are", () => {
  expect(clock("2026-12-31T15:00:00Z", 12)).toBe("10:12 AM");
});

test("says how long ago", () => {
  const now = Date.parse("2026-12-31T12:00:00Z");
  expect(ago("2026-12-31T11:59:20Z", now)).toBe("40 seconds ago");
  expect(ago("2026-12-31T11:53:00Z", now)).toBe("7 minutes ago");
});

test("half a mile takes about 13 minutes on foot", () => {
  expect(walk([-73.99, 40.75], [-73.99, 40.7572])).toBe(13);
});
