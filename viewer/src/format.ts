// Every number the viewer shows goes through here (docs/ui/UI-SPEC.md section 8). Values arrive
// in the run's stored units; radians to degrees, metres to kilometres and hertz to megahertz are
// the only conversions in the front end.

/** A value from the API: null is missing, "-inf" is a real null in a pattern. */
export type Value = number | null | string | undefined;

export const MISSING = "—";
const MINUS = "−";
const THIN = " ";

/** Fixed decimals, rounding half away from zero, with a real minus sign and no negative zero. */
export function fixed(value: Value, decimals: number): string {
  if (value === null || value === undefined) return MISSING;
  if (value === "-inf") return `${MINUS}∞`;
  if (value === "inf") return "∞";
  if (typeof value !== "number" || Number.isNaN(value)) return MISSING;
  if (!Number.isFinite(value)) return value < 0 ? `${MINUS}∞` : "∞";
  const size = Math.abs(value);
  // Shifting the decimal text avoids the binary error of size * 10 (1.005 must give 1.01).
  const text = String(size);
  const rounded = text.includes("e") ? size : Number(`${Math.round(Number(`${text}e${decimals}`))}e-${decimals}`);
  const shown = rounded.toFixed(decimals);
  return value < 0 && Number(shown) !== 0 ? MINUS + shown : shown;
}

/** dB, dBm and dBi: one decimal; the unit goes in its own column. */
export const db = (value: Value): string => fixed(value, 1);

/** With an explicit sign, for chips and labels. */
export function signedDb(value: Value): string {
  const text = db(value);
  return typeof value === "number" && Number(fixed(Math.abs(value), 1)) !== 0 && value > 0
    ? `+${text} dB`
    : text === MISSING ? MISSING : `${text} dB`;
}

export const km = (metres: Value): string =>
  typeof metres === "number" ? `${fixed(metres / 1000, 1)} km` : MISSING;
export const metres = (value: Value): string => {
  const text = fixed(value, 1);
  return text === MISSING ? MISSING : `${text} m`;
};
/** Every height in the viewer is ellipsoidal (design doc 12.2), and says so. */
export const height = (value: Value): string => {
  const text = metres(value);
  return text === MISSING ? MISSING : `${text} WGS 84 ellipsoid`;
};
export const degrees = (radians: Value): string =>
  typeof radians === "number" ? `${fixed((radians * 180) / Math.PI, 1)}°` : MISSING;
export const nu = (value: Value): string => fixed(value, 2);
export const megahertz = (hertz: Value): string =>
  typeof hertz === "number" ? `${fixed(hertz / 1e6, 1)} MHz` : MISSING;
export const percent = (value: Value): string => {
  const text = fixed(value, 2);
  return text === MISSING ? MISSING : `${text} %`;
};

/** Four decimals with hemisphere letters, from radians. */
export function coordinates(latRad: Value, lonRad: Value): string {
  if (typeof latRad !== "number" || typeof lonRad !== "number") return MISSING;
  const part = (radians: number, positive: string, negative: string): string => {
    const shown = fixed(Math.abs((radians * 180) / Math.PI), 4);
    return `${shown}°${radians < 0 && Number(shown) !== 0 ? negative : positive}`;
  };
  return `${part(latRad, "N", "S")} ${part(lonRad, "E", "W")}`;
}

export function count(value: Value): string {
  if (typeof value !== "number") return MISSING;
  return fixed(value, 0).replace(/\B(?=(\d{3})+$)/g, THIN);
}

/** hh:mm:ss, with tenths if asked for. */
export function clock(seconds: Value, tenths = false): string {
  if (typeof seconds !== "number") return MISSING;
  const unit = tenths ? 10 : 1;
  const whole = Math.round(Math.abs(seconds) * unit);
  const s = Math.floor(whole / unit);
  const two = (n: number): string => String(n).padStart(2, "0");
  const text = `${two(Math.floor(s / 3600))}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}`;
  return (seconds < 0 && whole ? MINUS : "") + text + (tenths ? `.${whole % 10}` : "");
}
export const elapsed = (seconds: Value, tenths = false): string => {
  const text = clock(seconds, tenths);
  return text === MISSING ? MISSING : text.startsWith(MINUS) ? `T${text}` : `T+${text}`;
};
/** A time from the epoch, to the millisecond. */
export const seconds = (value: Value): string => {
  const text = fixed(value, 3);
  return text === MISSING ? MISSING : `${text} s`;
};
/** A duration in minutes, or in seconds when short. */
export const duration = (seconds: Value): string =>
  typeof seconds !== "number" ? MISSING
    : seconds >= 60 ? `${fixed(seconds / 60, 1)} min` : `${fixed(seconds, 1)} s`;
/** "2026-01-01T00:00:12.600000000Z" as "2026-01-01 00:00:12 UTC" (cut, not rounded). */
export const utc = (text: string | null | undefined): string =>
  text ? `${text.slice(0, 10)} ${text.slice(11, 19)} UTC` : "UTC not known";
/** An axis tick: as many decimals as its step needs. */
export const tick = (value: number, step: number): string =>
  fixed(value, step >= 1 ? 0 : step >= 0.1 ? 1 : 2);
export const degreesTick = (value: number): string => `${fixed(value, 0)}°`;
