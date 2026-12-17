/** A bucket under this share has no label, as in the allocation bar. */
const LABEL_MIN_SHARE = 0.05
/** The width a mark's label takes, as a share of a desktop bar; a phone's
 *  narrower bar asks for more (``PHONE_MARK_WIDTH``). A mark closer than
 *  this to the start reads from its tick to the right; the others end at
 *  it. */
export const MARK_WIDTH = 0.15
export const PHONE_MARK_WIDTH = 0.22

export type LiquiditySegment<K> = {
  key: K
  share: number
  /** Of the portfolio, up to the end of this segment. */
  cumulative: number
  labeled: boolean
}

export type LiquidityMark<K> = {
  key: K
  /** The segment whose end the mark sits on. */
  at: number
  cumulative: number
  align: "start" | "end"
}

/** The buckets with value, in time order, with the running share; and the
 *  cumulative marks ("Até 30 dias") at the end of the last segment each one
 *  sums. A mark with nothing before it is left out; when two would touch,
 *  the longer horizon stays, and the table has the other. */
export function liquidityBar<K>(
  order: readonly K[],
  buckets: { key: K; value: string | number }[],
  total: string | number,
  marks: readonly K[],
  markWidth = MARK_WIDTH
): { segments: LiquiditySegment<K>[]; marks: LiquidityMark<K>[] } {
  const whole = Number(total)
  if (!(whole > 0)) return { segments: [], marks: [] }
  const value = (key: K) =>
    Number(buckets.find((bucket) => bucket.key === key)?.value ?? 0)
  const segments: LiquiditySegment<K>[] = []
  let running = 0
  for (const key of order) {
    const amount = value(key)
    if (!(amount > 0)) continue
    running += amount
    segments.push({
      key,
      share: amount / whole,
      cumulative: running / whole,
      labeled: amount / whole >= LABEL_MIN_SHARE,
    })
  }
  const placed: LiquidityMark<K>[] = []
  for (const key of marks) {
    const limit = order.indexOf(key)
    const at = segments.findLastIndex(
      (segment) => order.indexOf(segment.key) <= limit
    )
    if (at < 0) continue
    const cumulative = segments[at].cumulative
    const mark: LiquidityMark<K> = {
      key,
      at,
      cumulative,
      align: cumulative < markWidth ? "start" : "end",
    }
    const previous = placed.at(-1)
    if (previous) {
      const room = (previous.align === "start" ? markWidth : 0) + markWidth
      if (cumulative - previous.cumulative < room) placed.pop()
    }
    placed.push(mark)
  }
  return { segments, marks: placed }
}
