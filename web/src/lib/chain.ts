// From speeds to chances: the same math as src/bike_finder/chain.py, so the slider answers at once.
// A test compares both.

export interface Speeds {
  bikes: number;
  room: number;
  /** For each scenario: bikes leaving and arriving per 30 minutes, and its share. */
  speeds: [number, number, number][];
}
export type Want = "bike" | "dock";

const REACH = 20; // follows changes of up to 20 bikes

/** The chance of every bike count, `minutes` from now. The first number in the list is `first`. */
function outcome({ bikes, room, speeds }: Speeds, minutes: number) {
  const first = Math.max(0, bikes - REACH);
  const size = Math.min(room, bikes + REACH) - first + 1;
  const total = new Float64Array(size);

  for (const [leave, arrive, share] of speeds) {
    const events = Math.max(((leave + arrive) * minutes) / 30, 1e-4);
    const down = leave / (leave + arrive);
    let now = new Float64Array(size);
    now[bikes - first] = 1;
    let logWeight = -events;
    const steps = Math.floor(events + 4.5 * Math.sqrt(events) + 7);
    for (let step = 0; step < steps; step++) {
      const weight = Math.exp(logWeight) * share;
      const next = new Float64Array(size);
      for (let i = 0; i < size; i++) {
        const here = now[i] as number;
        const lower = i > 0 ? i - 1 : i; // a bike leaves, if there is one
        const higher = i < size - 1 ? i + 1 : i; // a bike arrives, if there is room
        total[i] = (total[i] as number) + weight * here;
        next[lower] = (next[lower] as number) + here * down;
        next[higher] = (next[higher] as number) + here * (1 - down);
      }
      now = next;
      logWeight += Math.log(events) - Math.log(step + 1);
    }
  }
  return { first, chances: total };
}

/** The chance to find at least `many` bikes or free docks. */
export function chanceOf(want: Want, many: number, station: Speeds, minutes: number): number {
  const { first, chances } = outcome(station, minutes);
  let sum = 0;
  chances.forEach((chance, i) => {
    const bikes = first + i;
    if ((want === "bike" ? bikes : station.room - bikes) >= many) sum += chance;
  });
  return Math.min(sum, 1);
}
