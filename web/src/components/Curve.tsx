import type { PointerEvent } from "react";
import { clock, level, percent } from "../lib/words";

export const TESTED = 10; // the checker looks at 10, 30 and 60 minutes
const [WIDTH, HEIGHT, LEFT, BOTTOM, TOP] = [372, 150, 38, 24, 12];
const COLORS = { good: "#00734c", maybe: "#f5a800", risky: "#d7263d" };
const x = (minute: number) => LEFT + (minute / 60) * (WIDTH - LEFT - 8);
const y = (chance: number) => TOP + (1 - chance) * (HEIGHT - TOP - BOTTOM);

interface Props {
  chanceAt: (minutes: number) => number;
  minutes: number;
  setMinutes: (minutes: number) => void;
}

/** The chance from now to one hour. Drag along it to change the time. */
export function Curve({ chanceAt, minutes, setMinutes }: Props) {
  const points = Array.from(
    { length: 61 },
    (_, minute) => `${x(minute).toFixed(1)},${y(chanceAt(minute)).toFixed(1)}`,
  );
  const here = chanceAt(minutes);

  function follow(event: PointerEvent<SVGSVGElement>) {
    if (event.pointerType === "mouse" && event.type === "pointermove" && event.buttons === 0)
      return;
    const box = event.currentTarget.getBoundingClientRect();
    const place = ((event.clientX - box.left) / box.width) * WIDTH;
    const minute = Math.round(((place - LEFT) / (WIDTH - LEFT - 8)) * 60);
    setMinutes(Math.min(60, Math.max(1, minute)));
  }

  return (
    <svg
      className="curve"
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      role="img"
      aria-label={`The chance from now to 60 minutes. At ${minutes} minutes it is ${percent(here)}.`}
      onPointerDown={follow}
      onPointerMove={follow}
    >
      {[0, 0.5, 1].map((chance) => (
        <g key={chance}>
          <line x1={LEFT} x2={WIDTH - 8} y1={y(chance)} y2={y(chance)} stroke="#d9dedb" />
          <text x={LEFT - 8} y={y(chance) + 5} textAnchor="end">
            {100 * chance}%
          </text>
        </g>
      ))}
      {[0, 20, 40, 60].map((minute) => (
        <text key={minute} x={x(minute)} y={HEIGHT - 2} textAnchor={minute < 60 ? "middle" : "end"}>
          {minute ? clock(Date.now(), minute) : "Now"}
        </text>
      ))}
      <g fill="none" stroke="#1b1b1b" strokeWidth="2.5" strokeLinejoin="round">
        <polyline points={points.slice(0, TESTED + 1).join(" ")} strokeDasharray="4 4" />
        <polyline points={points.slice(TESTED).join(" ")} />
      </g>
      <line
        x1={x(minutes)}
        x2={x(minutes)}
        y1={TOP - 6}
        y2={y(0)}
        stroke="#1b1b1b"
        strokeDasharray="3 4"
      />
      <circle
        cx={x(minutes)}
        cy={y(here)}
        r="8"
        fill={COLORS[level(here)]}
        stroke="#fff"
        strokeWidth="2.5"
      />
    </svg>
  );
}
