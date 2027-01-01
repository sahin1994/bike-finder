import { expect, test } from "vitest";
import { chanceOf, type Speeds, type Want } from "./chain";
import cases from "./chances.json"; // written by tests/test_chain.py

test("gives the same chances as the Python code", () => {
  expect(cases.length).toBeGreaterThan(30);
  for (const { want, many, station, minutes, chance } of cases) {
    const found = chanceOf(want as Want, many, station as unknown as Speeds, minutes);
    expect(found).toBeCloseTo(chance, 4);
  }
});

test("with 0 minutes to go, nothing changes", () => {
  const station: Speeds = { bikes: 2, room: 5, speeds: [[4, 1, 1]] };
  expect(chanceOf("bike", 2, station, 0)).toBeCloseTo(1, 3);
  expect(chanceOf("dock", 4, station, 0)).toBeCloseTo(0, 3);
});
