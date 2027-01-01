import {
  type ExpressionSpecification,
  type GeoJSONSource,
  type MapLayerMouseEvent,
  Map as MapLibre,
  Marker,
  NavigationControl,
  setWorkerUrl,
} from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { useEffect, useRef, useState } from "react";
import type { Station } from "../api/client";
import { CITY, inTheCity, type Place } from "../lib/places";
import { level, percent } from "../lib/words";

setWorkerUrl(workerUrl); // the map draws in the background, in its own file

interface Props {
  stations: Station[];
  chosen?: Station;
  you: Place;
  chanceNow: (station: Station) => number;
  onChoose: (station: Station) => void;
  onMove: (place: Place) => void;
}

export function StationMap(props: Props) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibre>(null);
  const pin = useRef<Marker>(null);
  const [ready, setReady] = useState(false);
  // The map outlives every render, so its clicks must find the newest stations
  const latest = useRef(props);
  latest.current = props;
  const { stations, chosen, you, chanceNow } = props;

  // Once: the map, the pin, and what happens on a click
  useEffect(() => {
    const made = new MapLibre({
      container: box.current as HTMLDivElement,
      style: "https://tiles.openfreemap.org/styles/positron",
      center: latest.current.you,
      zoom: 14.1,
      minZoom: 10,
      maxBounds: CITY,
      attributionControl: { compact: true },
    });
    map.current = made;
    made.addControl(new NavigationControl({ showCompass: false }), "top-right");

    const dot = document.createElement("div");
    dot.className = "you";
    const marker = new Marker({ element: dot, draggable: true })
      .setLngLat(latest.current.you)
      .addTo(made);
    marker.on("dragend", () => {
      const { lng, lat } = marker.getLngLat();
      if (inTheCity([lng, lat])) latest.current.onMove([lng, lat]);
    });
    pin.current = marker;

    made.on("load", () => {
      addLayers(made);
      setReady(true);
    });
    made.on("click", "touch", (event) => {
      const station = closest(made, event, latest.current.stations);
      if (station) latest.current.onChoose(station);
    });
    made.on("mouseenter", "touch", () => {
      made.getCanvas().style.cursor = "pointer";
    });
    made.on("mouseleave", "touch", () => {
      made.getCanvas().style.cursor = "";
    });
    return () => made.remove();
  }, []);

  // Every change: new colors and numbers
  useEffect(() => {
    if (!ready) return;
    map.current?.getSource<GeoJSONSource>("stations")?.setData({
      type: "FeatureCollection",
      features: stations.map((station) => {
        const chance = chanceNow(station);
        return {
          type: "Feature",
          id: station.id,
          geometry: { type: "Point", coordinates: station.at },
          properties: {
            level: level(chance),
            label: percent(chance),
            order: 1 - chance, // risky stations are drawn on top
            chosen: station.id === chosen?.id,
          },
        };
      }),
    });
  });

  useEffect(() => {
    pin.current?.setLngLat(you);
  }, [you]);

  const center = chosen?.at ?? you;
  const [longitude, latitude] = center;
  useEffect(() => {
    map.current?.easeTo({ center: [longitude, latitude], duration: 500 });
  }, [longitude, latitude]);

  return (
    <section className="map-box" aria-label="Map of the stations">
      <div id="map" ref={box} />
      <ul className="legend">
        <li>
          <i className="dot good" />
          Good bet
        </li>
        <li>
          <i className="dot maybe" />
          Could go wrong
        </li>
        <li>
          <i className="dot risky" />
          Don't count on it
        </li>
      </ul>
    </section>
  );
}

/** The station closest to your finger, when several are near. */
function closest(map: MapLibre, event: MapLayerMouseEvent, stations: Station[]) {
  const ids = new Set(event.features?.map((feature) => feature.id));
  const far = (station: Station) => {
    const spot = map.project(station.at);
    return Math.hypot(spot.x - event.point.x, spot.y - event.point.y);
  };
  return stations.filter((s) => ids.has(s.id)).sort((a, b) => far(a) - far(b))[0];
}

/** The three levels differ in shape, not only in color: full, ringed, hollow. */
function addLayers(map: MapLibre) {
  const byLevel = <T,>(good: T, maybe: T, risky: T) =>
    ["match", ["get", "level"], "good", good, "maybe", maybe, risky] as ExpressionSpecification;
  const byZoom = (...stops: (number | ExpressionSpecification)[]) =>
    ["interpolate", ["linear"], ["zoom"], ...stops] as ExpressionSpecification;

  map.addSource("stations", {
    type: "geojson",
    data: { type: "FeatureCollection", features: [] },
  });
  map.addLayer({
    id: "chosen",
    type: "circle",
    source: "stations",
    filter: ["get", "chosen"],
    paint: {
      "circle-radius": 25,
      "circle-color": "#1b1b1b",
      "circle-opacity": 0.18,
      "circle-stroke-width": 3,
      "circle-stroke-color": "#1b1b1b",
    },
  });
  map.addLayer({
    id: "dots",
    type: "circle",
    source: "stations",
    layout: { "circle-sort-key": ["get", "order"] },
    paint: {
      "circle-color": byLevel("#00734c", "#f5a800", "#ffffff"),
      "circle-stroke-color": byLevel("#ffffff", "#6b4700", "#d7263d"),
      "circle-radius": byZoom(
        10,
        byLevel(1.6, 2.2, 2.4),
        13,
        byLevel(4, 7, 7),
        14,
        byLevel(8, 15, 15),
        16,
        17,
      ),
      "circle-stroke-width": byZoom(
        10,
        byLevel(0, 0.6, 1.4),
        13,
        byLevel(1, 2, 3),
        14,
        byLevel(2, 2.5, 3.5),
      ),
    },
  });
  map.addLayer({
    id: "labels",
    type: "symbol",
    source: "stations",
    minzoom: 13.6,
    // Good stations stay quiet. Their number appears when you zoom in, or pick one.
    filter: ["any", ["!=", ["get", "level"], "good"], ["get", "chosen"], [">=", ["zoom"], 15.4]],
    layout: {
      "text-field": ["get", "label"],
      "text-font": ["Noto Sans Bold"],
      "text-size": 11.5,
      "text-allow-overlap": true,
      "text-ignore-placement": true,
    },
    paint: { "text-color": byLevel("#ffffff", "#1b1b1b", "#b0162b") },
  });
  map.addLayer({
    id: "touch", // bigger than the dot, for fingers
    type: "circle",
    source: "stations",
    paint: { "circle-radius": 20, "circle-opacity": 0 },
  });
}
