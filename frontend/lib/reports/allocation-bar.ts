/** A part of the portfolio with less than this share gets no label in the
 *  composition bar: its name and share are in the hint and in the table. */
export const LABEL_MIN_SHARE = 0.05

type Part<K> = { key: K; value: string | number }

export type BarClass<C> = {
  key: C
  /** Of the portfolio. */
  share: number
  /** Of its group: the segment's width inside the group. */
  ofGroup: number
  labeled: boolean
}

export type BarGroup<G, C> = {
  key: G
  share: number
  labeled: boolean
  classes: BarClass<C>[]
}

/** The groups and classes with value, as shares of the total: the groups in
 *  the order they come, the classes inside each from the largest. */
export function allocationBar<G, C>(
  groups: (Part<G> & { classes: Part<C>[] })[],
  total: string | number
): BarGroup<G, C>[] {
  const whole = Number(total)
  if (!(whole > 0)) return []
  return groups
    .filter((group) => Number(group.value) > 0)
    .map((group) => {
      const value = Number(group.value)
      const share = value / whole
      return {
        key: group.key,
        share,
        labeled: share >= LABEL_MIN_SHARE,
        classes: group.classes
          .filter((entry) => Number(entry.value) > 0)
          .map((entry) => ({
            key: entry.key,
            share: Number(entry.value) / whole,
            ofGroup: Number(entry.value) / value,
            labeled: Number(entry.value) / whole >= LABEL_MIN_SHARE,
          }))
          .sort((a, b) => b.share - a.share),
      }
    })
}
