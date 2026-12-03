// The one time cursor and the selections. Every view reads this; nothing else holds state that two
// views share.
import type { Display, Flag, Manifest, Platforms, Profile, Statistic, Summary } from "./api.ts";

export interface State {
  time_s: number;
  playing: boolean;
  speed: number;
  link: string;
  statistic: Statistic;
  selected: string | null;
  traced: string | null;
  hidden: ReadonlySet<string>;
  /** What the core says about the step nearest the cursor. All three are of the same step. */
  display: Display | null;
  platforms: Platforms | null;
  profile: Profile | null;
  error: string | null;
  summary: Summary | null;
  from_s: number;
  to_s: number;
}
export const SPEEDS = [1, 10, 60, 300];

export class Store {
  state: State;
  private readonly listeners: ((state: State, changed: ReadonlySet<keyof State>) => void)[] = [];
  readonly manifest: Manifest;
  readonly flags: Flag[];
  readonly first_s: number;
  readonly last_s: number;
  readonly step_s: number;

  constructor(manifest: Manifest, flags: Flag[]) {
    this.manifest = manifest;
    this.flags = flags;
    const { first_step_s, last_step_s, analysis_step_s } = manifest.timeline;
    this.first_s = first_step_s;
    this.last_s = last_step_s;
    this.step_s = analysis_step_s;
    this.state = {
      time_s: first_step_s, playing: false, speed: 1, link: manifest.links[0]!.id,
      statistic: "worst", selected: null, traced: null, hidden: new Set(),
      display: null, platforms: null, profile: null, error: null, summary: null,
      from_s: first_step_s, to_s: last_step_s,
    };
  }

  subscribe(listener: (state: State, changed: ReadonlySet<keyof State>) => void): void {
    this.listeners.push(listener);
  }

  set(changes: Partial<State>): void {
    const changed = new Set(
      (Object.keys(changes) as (keyof State)[]).filter((k) => changes[k] !== this.state[k]),
    );
    if (changed.size === 0) return;
    this.state = { ...this.state, ...changes };
    for (const listener of this.listeners) listener(this.state, changed);
  }

  clamp(time_s: number): number {
    return Math.min(this.last_s, Math.max(this.first_s, time_s));
  }

  /** Put the cursor on the step nearest a time: numbers exist only there (design doc 12.3). */
  go(time_s: number): void {
    const steps = Math.round((this.clamp(time_s) - this.first_s) / this.step_s);
    this.set({ time_s: this.clamp(this.first_s + steps * this.step_s) });
  }

  stepBy(steps: number): void {
    this.set({ playing: false });
    this.go(this.state.time_s + steps * this.step_s);
  }

  zoom(from_s: number, to_s: number): void {
    const least = Math.min(this.last_s - this.first_s, 4 * this.step_s);
    const span = Math.min(this.last_s - this.first_s, Math.max(least, to_s - from_s));
    const from = Math.min(Math.max(this.first_s, from_s), this.last_s - span);
    this.set({ from_s: from, to_s: from + span });
  }

  link() {
    return this.manifest.links.find((l) => l.id === this.state.link)!;
  }

  /** The flags of the active link that hold at the cursor's step, as the core gave them. */
  activeFlags(): Flag[] {
    return this.state.display?.flags ?? [];
  }

  jumpFlag(direction: 1 | -1): void {
    const starts = this.flags.filter((f) => f.link_id === this.state.link).map((f) => this.clamp(f.start_s + this.step_s / 2)).sort((a, b) => a - b);
    const now = this.state.time_s;
    const edge = this.step_s / 4;
    const next = direction > 0
      ? starts.find((s) => s > now + edge)
      : starts.filter((s) => s < now - edge).at(-1);
    if (next !== undefined) {
      this.set({ playing: false });
      this.go(next);
    }
  }
}
