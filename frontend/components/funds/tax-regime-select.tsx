"use client"

import { useState } from "react"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import type { FundRegime } from "@/lib/api"
import { fundRegimes, regimeLabels } from "@/lib/funds/format"
import { apiErrorMessage } from "@/lib/api-error"
import { apiResult } from "@/lib/client"

/** The fund's income tax table: the registry's, or the investor's when the
 * registry got it wrong. Changing it recalculates the position. */
export function FundTaxRegimeSelect({
  instrumentId,
  value,
  registry,
  onSaved,
  onError,
}: {
  instrumentId: number
  value: FundRegime
  registry: FundRegime | null
  onSaved: () => Promise<void>
  onError: (message: string | null) => void
}) {
  const [saving, setSaving] = useState(false)
  const items = fundRegimes.map((regime) => ({
    value: regime,
    label: regimeLabels[regime],
  }))
  async function change(next: FundRegime) {
    if (next === value || saving) return
    setSaving(true)
    onError(null)
    try {
      const response = await apiResult(
        `/api/funds/${instrumentId}/tax-regime`,
        {
          method: "PUT",
          body: { tax_regime: next },
        }
      )
      if (!response.ok) {
        onError(
          apiErrorMessage(
            response.body,
            "Não foi possível mudar a tributação. Tente novamente."
          )
        )
        return
      }
      await onSaved()
    } catch {
      onError("Não foi possível mudar a tributação. Tente novamente.")
    } finally {
      setSaving(false)
    }
  }
  return (
    <Select
      value={value}
      items={items}
      disabled={saving}
      onValueChange={(next) => {
        if (next) void change(next as FundRegime)
      }}
    >
      <SelectTrigger aria-label="Tributação">
        <span className="text-muted-foreground">Tributação</span>
        <SelectValue>
          {(selected: FundRegime) => regimeLabels[selected]}
        </SelectValue>
      </SelectTrigger>
      {/* Below the trigger, as wide as the longest option: over it, the
          popup would cover "Registrar movimentação". */}
      <SelectContent
        align="end"
        alignItemWithTrigger={false}
        className="w-max min-w-(--anchor-width)"
      >
        {fundRegimes.map((regime) => (
          <SelectItem key={regime} value={regime} className="pr-8">
            {regimeLabels[regime]}
            {regime === registry ? (
              <span className="text-muted-foreground">cadastro da CVM</span>
            ) : null}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
