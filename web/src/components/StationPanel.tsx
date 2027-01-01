import type { Station } from "../api/client";
import type { Want } from "../lib/chain";
import { walk } from "../lib/places";
import { clock, level, need, percent, plural, verdict } from "../lib/words";
import { Curve, TESTED } from "./Curve";

interface Props {
  station: Station;
  stations: Station[];
  want: Want;
  many: number;
  minutes: number;
  chance: (station: Station, wait: number) => number;
  setMinutes: (minutes: number) => void;
  choose: (station: Station, wait?: number) => void;
  onBack: () => void;
}

export function StationPanel(props: Props) {
  const { station, stations, want, many, minutes, chance, setMinutes, choose, onBack } = props;
  const found = chance(station, minutes);
  const safer = level(found) === "good" ? undefined : findSafer(station, stations, minutes, chance);
  const docks = station.room - station.bikes;

  return (
    <>
      <button type="button" className="back" onClick={onBack}>
        All stations near you
      </button>
      <h2 className="signs" aria-label={station.name}>
        {station.name.split(" & ").map((street) => (
          <span className="sign" key={street}>
            {street}
          </span>
        ))}
      </h2>
      <div className="verdict">
        <b className={level(found)}>{percent(found)}</b>
        <div>
          <strong>{verdict(found)}</strong>
          <span>
            Chance of {need(want, many)} at {clock(Date.now(), minutes)}
          </span>
        </div>
      </div>
      {safer && (
        <button
          type="button"
          className="better"
          onClick={() => choose(safer.station, safer.minutes)}
        >
          <span>
            <strong>{safer.station.name}</strong>
            <span>Safer, and only {safer.extra} min further</span>
          </span>
          <b>{percent(safer.chance)}</b>
        </button>
      )}
      <div className="block">
        <h3>
          Right now: {plural(station.bikes, "bike")}, {plural(docks, "free dock")}
        </h3>
        <div className="docks" aria-hidden="true">
          {Array.from({ length: station.room }, (_, i) => (
            <i key={i} className={i < station.bikes ? "full" : ""} />
          ))}
        </div>
      </div>
      <div className="block">
        <h3>Your chance over the next hour</h3>
        <Curve chanceAt={(wait) => chance(station, wait)} {...{ minutes, setMinutes }} />
        <p className="sub">
          Dashed: a rough estimate. We only check our answers from {TESTED} minutes on.
        </p>
      </div>
    </>
  );
}

/** The closest good bet within 12 minutes of this station. */
function findSafer(from: Station, stations: Station[], minutes: number, chance: Props["chance"]) {
  const near = stations
    .filter((other) => other.id !== from.id)
    .map((station) => ({ station, extra: walk(from.at, station.at) }))
    .filter(({ extra }) => extra <= 12)
    .sort((a, b) => a.extra - b.extra);
  for (const { station, extra } of near) {
    const wait = Math.min(60, minutes + extra);
    const found = chance(station, wait);
    if (level(found) === "good") return { station, extra, minutes: wait, chance: found };
  }
}
