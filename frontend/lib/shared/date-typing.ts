const PART_LENGTHS = [2, 2, 4]

/** A "dd/mm/aaaa" being edited in place, both slashes still there: what the
 * field reads after the browser's change, and where the caret goes.
 *
 * A digit typed inside a full day, month or year takes the place of the one
 * after the caret, instead of pushing it out of the part. One typed at the end
 * of a full day or month goes to the start of the next part. When a digit
 * fills its part, the caret jumps past the slash, so the date can be typed
 * through to the year. */
export function retypeDate(
  raw: string,
  caret: number,
  inserted: boolean
): { text: string; caret: number } {
  const parts = raw.split("/")
  // Where the caret is: the part and the offset in it.
  let index = 0
  let offset = caret
  while (index < 2 && offset > parts[index].length) {
    offset -= parts[index].length + 1
    index += 1
  }
  // Pasted or typed non-digits leave the part (and the caret before them).
  const digits = parts.map((part, at) => {
    const clean = part.replace(/\D/g, "")
    if (at === index) {
      offset -= part.slice(0, offset).replace(/\d/g, "").length
    }
    return clean
  })
  const limit = PART_LENGTHS[index]
  if (inserted && digits[index].length > limit) {
    const part = digits[index]
    if (offset < part.length) {
      // Overwrite the digit after the caret.
      digits[index] = part.slice(0, offset) + part.slice(offset + 1)
    } else if (index < 2) {
      // Typed at the end of a full part: the digit starts the next one.
      const digit = part.slice(-1)
      digits[index] = part.slice(0, -1)
      index += 1
      digits[index] = digit + digits[index].slice(1)
      offset = 1
    } else {
      digits[index] = part.slice(0, limit)
      offset = limit
    }
  }
  digits.forEach((part, at) => {
    digits[at] = part.slice(0, PART_LENGTHS[at])
  })
  offset = Math.min(offset, digits[index].length)
  // A filled day or month hands the caret to the next part.
  if (inserted && index < 2 && offset === PART_LENGTHS[index]) {
    index += 1
    offset = 0
  }
  const before = digits.slice(0, index).reduce((n, p) => n + p.length + 1, 0)
  return { text: digits.join("/"), caret: before + offset }
}
