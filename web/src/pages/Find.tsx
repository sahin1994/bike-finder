import { useMemo, useState } from "react";
import type { City, Station } from "../api/client";
import { Lane } from "../components/Lane";
import { StationMap } from "../components/StationMap";
import { StationPanel } from "../components/StationPanel";
import { Switch } from "../components/Switch";
import { chanceOf, type Want } from "../lib/chain";
import { inTheCity, PENN_STATION, type Place, walk } from "../lib/places";
import { level, need, percent, plural } from "../lib/words";

const LONGEST = 60;

export function Find({ city, age }: { city: City; age: number }) {
  const [want, setWant] = useState<Want>("bike");
  const [many, setMany] = useState(1);
  const [minutes, setMinutes] = useState(10);
  const [chosenId, setChosen] = useState<number | null>(null);
  const [you, setYou] = useState<Place>(PENN_STATION);

  // The bikes were counted a moment ago, so the model has to look that much further ahead
  const late = Math.round(age);
  const chance = useMemo(
    () => (station: Station, wait: number) => chanceOf(want, many, station, wait + late),
    [want, many, late],
  );
  const chosen = city.stations.find((station) => station.id === chosenId);

  /** Opens a station. The slider jumps to your walking time, because that is what you want to know. */
  function choose(station: Station, wait = walk(you, station.at)) {
    setChosen(station.id);
    if (wait <= LONGEST) setMinutes(wait);
    // On a phone the answer is below the map: show both
    if (window.matchMedia("(max-width: 800px)").matches) {
      const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const top = (document.querySelector<HTMLElement>(".map-box")?.offsetTop ?? 0) - 50;
      window.scrollTo({ top, behavior: calm ? "auto" : "smooth" });
    }
  }

  return (
    <main className="page find">
      <section className="ask" aria-label="What you need">
        <h1>
          I need {need(want, many)} in {plural(minutes, "minute")}
        </h1>
        <div className="choices">
          <Switch
            label="Bike or free dock"
            options={{ bike: "Bike", dock: "Free dock" }}
            value={want}
            onChange={setWant}
          />
          <Switch
            label="How many"
            options={{ "1": "1", "2": "2", "3": "3" }}
            value={`${many}` as "1" | "2" | "3"}
            onChange={(value) => setMany(Number(value))}
          />
        </div>
        <Lane minutes={minutes} longest={LONGEST} onChange={setMinutes} />
      </section>

      <section className="answer" aria-live="polite" key={chosen?.id ?? "near"}>
        {chosen ? (
          <StationPanel
            station={chosen}
            stations={city.stations}
            {...{ want, many, minutes, chance, setMinutes, choose }}
            onBack={() => setChosen(null)}
          />
        ) : (
          <Near stations={city.stations} {...{ you, setYou, want, many, chance, choose }} />
        )}
      </section>

      <StationMap
        stations={city.stations}
        chosen={chosen}
        you={you}
        chanceNow={(station) => chance(station, minutes)}
        onChoose={choose}
        onMove={setYou}
      />
    </main>
  );
}

interface NearProps {
  stations: Station[];
  you: Place;
  setYou: (place: Place) => void;
  want: Want;
  many: number;
  chance: (station: Station, wait: number) => number;
  choose: (station: Station) => void;
}

/** The six closest stations, each with the chance at the moment you would get there. */
function Near({ stations, you, setYou, want, many, chance, choose }: NearProps) {
  const [problem, setProblem] = useState("");
  const rows = stations
    .map((station) => ({ station, minutes: walk(you, station.at) }))
    .sort((a, b) => a.minutes - b.minutes)
    .slice(0, 6)
    .map((row) => ({ ...row, chance: chance(row.station, row.minutes) }));
  const best = rows.find((row) => level(row.chance) === "good");

  function locate() {
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        const here: Place = [coords.longitude, coords.latitude];
        if (inTheCity(here)) setYou(here);
        setProblem(inTheCity(here) ? "" : "You are not in New York. Drag the pin instead.");
      },
      () => setProblem("Your browser did not share where you are. Drag the pin instead."),
    );
  }

  return (
    <>
      <h2>{best ? `Go to ${best.station.name}` : "Nothing close is a safe bet"}</h2>
      <p className="sub">
        {best
          ? `The closest good bet for ${need(want, many)}, ${best.minutes} min on foot.`
          : "Move the slider or look at the map."}
      </p>
      <ul className="near">
        {rows.map(({ station, minutes, chance: found }) => (
          <li key={station.id}>
            <button type="button" onClick={() => choose(station)}>
              <i className={`dot ${level(found)}`} />
              <strong>{station.name}</strong>
              <span className="chance">{percent(found)}</span>
              <small>
                {minutes} min walk,{" "}
                {want === "bike"
                  ? plural(station.bikes, "bike")
                  : plural(station.room - station.bikes, "free dock")}{" "}
                now
              </small>
            </button>
          </li>
        ))}
      </ul>
      <p className="sub after">
        Each percentage is for the moment you would arrive on foot. Drag the pin on the map, or{" "}
        <button type="button" className="link" onClick={locate}>
          use my location
        </button>
        . Your location stays in your browser.
      </p>
      {problem && <p className="sub after">{problem}</p>}
    </>
  );
}
