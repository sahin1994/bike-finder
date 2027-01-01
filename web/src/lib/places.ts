export type Place = [longitude: number, latitude: number];

/** Where the app starts, until you tell it where you are. */
export const PENN_STATION: Place = [-73.9905, 40.7499];
export const CITY: [Place, Place] = [
  [-74.3, 40.5],
  [-73.65, 41.0],
];

export const inTheCity = ([x, y]: Place) =>
  x > CITY[0][0] && x < CITY[1][0] && y > CITY[0][1] && y < CITY[1][1];

/** Minutes on foot: 80 meters a minute, and streets are 1.3 times longer than a straight line. */
export function walk(a: Place, b: Place) {
  const north = (a[1] - b[1]) * 111_200;
  const east = (a[0] - b[0]) * 84_240;
  return Math.max(1, Math.round((Math.hypot(north, east) * 1.3) / 80));
}
