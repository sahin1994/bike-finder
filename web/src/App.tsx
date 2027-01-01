import { useQuery } from "@tanstack/react-query";
import { useEffect, useState, useSyncExternalStore } from "react";
import { type City, get } from "./api/client";
import { ago } from "./lib/words";
import { Find } from "./pages/Find";
import { Inside } from "./pages/Inside";
import { Models } from "./pages/Models";
import { Record } from "./pages/Record";

const PAGES = {
  find: "Find a bike",
  record: "Track record",
  models: "Models",
  inside: "How it works",
};
type Page = keyof typeof PAGES;

function usePage(): Page {
  const hash = useSyncExternalStore(
    (changed) => {
      window.addEventListener("hashchange", changed);
      return () => window.removeEventListener("hashchange", changed);
    },
    () => window.location.hash.slice(1),
  );
  return hash in PAGES ? (hash as Page) : "find";
}

/** The time, refreshed every few seconds. */
function useNow() {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 5000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

export function App() {
  const page = usePage();
  const now = useNow();
  const city = useQuery({
    queryKey: ["city"],
    queryFn: () => get<City>("/api/city"),
    refetchInterval: 20_000,
  });

  // A new page starts at the top
  useEffect(() => {
    if (page) window.scrollTo(0, 0);
  }, [page]);

  const age = city.data ? (now - new Date(city.data.reading).getTime()) / 60_000 : 0;
  return (
    <>
      <header className="top">
        <a className="brand" href="#find">
          Bike Finder
        </a>
        <nav aria-label="Pages">
          {Object.entries(PAGES).map(([name, title]) => (
            <a key={name} href={`#${name}`} aria-current={name === page ? "page" : undefined}>
              {title}
            </a>
          ))}
        </nav>
        {city.data && (
          <p className={age > 5 ? "fresh late" : "fresh"}>
            {age > 5 ? "Late: bikes" : "Live: bikes"} counted {ago(city.data.reading, now)}
          </p>
        )}
      </header>
      {page === "find" &&
        (city.data ? (
          <Find city={city.data} age={Math.max(0, age)} />
        ) : (
          <main className="page text">
            <h1>{city.isError ? "No predictions right now" : "Counting bikes"}</h1>
            <p className="lead">
              {city.isError
                ? `${city.error.message} This page tries again by itself.`
                : "One moment, the newest reading is on its way."}
            </p>
          </main>
        ))}
      {page === "record" && <Record now={now} />}
      {page === "models" && <Models now={now} />}
      {page === "inside" && <Inside now={now} />}
    </>
  );
}
