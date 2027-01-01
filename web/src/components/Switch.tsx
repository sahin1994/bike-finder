interface Props<Name extends string> {
  label: string;
  options: Record<Name, string>;
  value: Name;
  onChange: (value: Name) => void;
  dark?: boolean;
}

/** A few buttons in a row, of which one is pressed. */
export function Switch<Name extends string>({
  label,
  options,
  value,
  onChange,
  dark,
}: Props<Name>) {
  return (
    // biome-ignore lint/a11y/useSemanticElements: a fieldset cannot be laid out as a row everywhere
    <div className={dark ? "switch dark" : "switch"} role="group" aria-label={label}>
      {(Object.entries(options) as [Name, string][]).map(([name, text]) => (
        <button
          key={name}
          type="button"
          aria-pressed={name === value}
          onClick={() => onChange(name)}
        >
          {text}
        </button>
      ))}
    </div>
  );
}
