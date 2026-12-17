import assert from "node:assert/strict"
import test from "node:test"
import "../support/tsx-loader.mjs"

const { inputMessage, refusedFields } =
  await import("../../lib/shared/field-errors.ts")

const message = (validity, rest = {}) =>
  inputMessage({ validity, validationMessage: "", min: "", step: "", ...rest })

test("what the browser refuses is said in Portuguese", () => {
  assert.equal(message({ valueMissing: true }), "Preencha este campo.")
  assert.equal(message({ badInput: true }), "Digite um número.")
  assert.equal(
    message({ rangeUnderflow: true }, { min: "0.01" }),
    "Use um valor maior que zero."
  )
  assert.equal(
    message({ rangeUnderflow: true }, { min: "0" }),
    "Use um valor a partir de 0."
  )
  assert.equal(
    message({ stepMismatch: true }, { step: "0.01" }),
    "Use até 2 casas decimais."
  )
  assert.equal(
    message({ stepMismatch: true }, { step: "1" }),
    "Use um número inteiro."
  )
  assert.equal(
    message({ customError: true }, { validationMessage: "Data inválida." }),
    "Data inválida."
  )
})

test("the server's refusal goes to each field, by the API's name", () => {
  const { fields, general } = refusedFields({
    detail: [
      {
        type: "value_error",
        loc: ["body", "movement_date"],
        msg: "Value error, A data da operação não pode estar no futuro.",
      },
      { type: "greater_than", loc: ["body", "amount"], msg: "Input…" },
      {
        type: "decimal_max_places",
        loc: ["body", "terms", "rate"],
        msg: "Decimal…",
        ctx: { decimal_places: 4 },
      },
      {
        type: "value_error",
        loc: ["body"],
        msg: "Value error, Informe o valor.",
      },
    ],
  })
  assert.deepEqual(fields, {
    movement_date: "A data da operação não pode estar no futuro.",
    amount: "Use um valor maior que zero.",
    rate: "Use até 4 casas decimais.",
  })
  assert.equal(general, "Informe o valor.")
})

test("a refusal that is a message names no field", () => {
  for (const body of [{ detail: "Sem saldo." }, { detail: {} }, null])
    assert.deepEqual(refusedFields(body), { fields: {}, general: null })
})
