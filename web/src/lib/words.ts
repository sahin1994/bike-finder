import type { Want } from "./chain";

export type Level = "good" | "maybe" | "risky";

// Uses the rounded number, so that the color always fits the percentage you see
export const rounded = (chance: number) => Math.round(100 * chance);
export const level = (chance: number): Level =>
  rounded(chance) >= 90 ? "good" : rounded(chance) >= 70 ? "maybe" : "risky";
/** Never promises 0% or 100%. */
export const percent = (chance: number) => `${Math.min(99, Math.max(1, rounded(chance)))}%`;

export const plural = (count: number, word: string) =>
  `${count.toLocaleString("en-US")} ${word}${count === 1 ? "" : "s"}`;
const thing = (want: Want) => (want === "bike" ? "bike" : "free dock");
export const need = (want: Want, many: number) =>
  many === 1 ? `a ${thing(want)}` : `${many} ${thing(want)}s`;

const clockFormat = new Intl.DateTimeFormat("en-US", {
  hour: "numeric",
  minute: "2-digit",
  timeZone: "America/New_York",
});
/** The time in New York, some minutes after this moment. */
export const clock = (from: number | string, minutes = 0) =>
  clockFormat.format(new Date(from).getTime() + minutes * 60_000);

export function verdict(chance: number) {
  if (level(chance) === "good") return "Good bet. Go there.";
  if (level(chance) === "maybe") return "Probably fine, but it could go wrong.";
  return chance >= 0.3 ? "Don't count on it." : "Probably not. Pick another station.";
}

/** "40 seconds ago", "3 minutes ago" */
export function ago(moment: string, now: number) {
  const seconds = Math.max(0, Math.round((now - new Date(moment).getTime()) / 1000));
  if (seconds < 90) return `${plural(seconds, "second")} ago`;
  if (seconds < 90 * 60) return `${plural(Math.round(seconds / 60), "minute")} ago`;
  if (seconds < 36 * 3600) return `${plural(Math.round(seconds / 3600), "hour")} ago`;
  return `${plural(Math.round(seconds / 86400), "day")} ago`;
}

/** "Sep 18 to Oct 31". The dates are days in New York, without a time. */
export const day = (date: string) =>
  new Date(`${date}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });
export const days = (from: string, until: string) =>
  from === until ? day(from) : `${day(from)} to ${day(until)}`;
