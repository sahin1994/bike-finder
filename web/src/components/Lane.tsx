import { plural } from "../lib/words";

interface Props {
  minutes: number;
  longest: number;
  onChange: (minutes: number) => void;
}

/** The slider is a painted bike lane, and you are the bike on it. */
export function Lane({ minutes, longest, onChange }: Props) {
  return (
    <>
      <label className="lane-label" htmlFor="time">
        Minutes until I'm there
      </label>
      <div className="lane">
        <input
          id="time"
          type="range"
          min={1}
          max={longest}
          value={minutes}
          aria-valuetext={plural(minutes, "minute")}
          onChange={(event) => onChange(Number(event.target.value))}
        />
        <div className="ticks" aria-hidden="true">
          {[1, 15, 30, 45, 60].map((minute) => (
            <span key={minute}>{minute}</span>
          ))}
        </div>
      </div>
    </>
  );
}
