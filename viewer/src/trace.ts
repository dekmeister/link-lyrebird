// What lights up where when a budget row is traced (docs/ui/UI-SPEC.md section 6).
import type { Store } from "./store.ts";

export type Feature = "tx" | "rx" | "link" | "edge";
interface Parts { globe: Feature[]; profile: ("tx" | "rx" | "ray" | "edge")[]; lane: boolean; tree: string[]; emphasise: boolean }
const NOTHING: Parts = { globe: [], profile: [], lane: false, tree: [], emphasise: false };

const parts = (globe: Feature[], profile: Parts["profile"], tree: ("tx" | "rx" | "link")[], lane = true): Parts =>
  ({ globe, profile, lane, tree, emphasise: false });
export const TRACE: Record<string, Parts> = {
  tx_power: parts(["tx"], ["tx"], ["tx"]),
  tx_feeder_loss: parts(["tx"], ["tx"], ["tx"]),
  tx_gain: parts(["tx"], [], ["tx"]),
  basic_loss: parts(["link"], ["ray"], ["link"]),
  free_space_loss: parts(["link"], ["ray"], ["link"]),
  model_excess: parts(["link"], ["ray"], ["link"]),
  additive_loss: parts(["edge"], ["edge"], []),
  ground_reflection_loss: parts(["link"], ["ray"], ["link"]),
  polarisation_loss: parts(["tx", "rx"], [], ["tx", "rx"]),
  rx_gain: parts(["rx"], ["rx"], ["rx"]),
  rx_feeder_loss: parts(["rx"], ["rx"], ["rx"]),
  rx_power: { ...parts(["link"], [], ["link"], false), emphasise: true },
  snr: { ...parts(["link"], [], ["link"], false), emphasise: true },
  margin: { ...parts(["link"], [], ["link"], false), emphasise: true },
};

export function tracedParts(store: Store): Parts {
  const found = store.state.traced === null ? undefined : TRACE[store.state.traced];
  if (!found) return NOTHING;
  const link = store.link();
  const ids = { tx: link.tx, rx: link.rx, link: `link:${link.id}` } as Record<string, string>;
  return { ...found, tree: found.tree.map((t) => ids[t]!) };
}

/** The flag id shown for a flag at the cursor that qualifies a row. */
export const rowFlags = (store: Store, key: string) => store.activeFlags().filter((f) => f.term === key);
