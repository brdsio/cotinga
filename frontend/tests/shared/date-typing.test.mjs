import assert from "node:assert/strict"
import test from "node:test"
import { retypeDate } from "../../lib/shared/date-typing.ts"

// What the browser hands over after typing `digit` at `caret` in `text`.
const type = (text, caret, digit) =>
  retypeDate(text.slice(0, caret) + digit + text.slice(caret), caret + 1, true)

test("a digit typed inside a full day overwrites the next one", () => {
  assert.deepEqual(type("17/05/2019", 1, "2"), { text: "12/05/2019", caret: 3 })
  assert.deepEqual(type("17/05/2019", 0, "2"), { text: "27/05/2019", caret: 1 })
})

test("the whole date can be retyped from the day through the year", () => {
  let state = { text: "17/05/2019", caret: 0 }
  for (const digit of "23062020") {
    state = type(state.text, state.caret, digit)
  }
  assert.deepEqual(state, { text: "23/06/2020", caret: 10 })
})

test("a digit typed at the end of a full day starts the month", () => {
  assert.deepEqual(type("17/05/2019", 2, "1"), { text: "17/15/2019", caret: 4 })
})

test("a digit typed at the end of a full year is dropped", () => {
  assert.deepEqual(type("17/05/2019", 10, "1"), {
    text: "17/05/2019",
    caret: 10,
  })
})

test("selecting the day and typing replaces it, one digit at a time", () => {
  // "17" selected, "2" typed: the browser leaves "2/05/2019".
  let state = retypeDate("2/05/2019", 1, true)
  assert.deepEqual(state, { text: "2/05/2019", caret: 1 })
  state = type(state.text, state.caret, "3")
  assert.deepEqual(state, { text: "23/05/2019", caret: 3 })
})

test("erasing a digit keeps the caret where it was", () => {
  assert.deepEqual(retypeDate("1/05/2019", 1, false), {
    text: "1/05/2019",
    caret: 1,
  })
})
