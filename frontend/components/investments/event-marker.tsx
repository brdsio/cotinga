"use client"

import type { ComponentProps } from "react"

export function InvestmentPriceMarker({
  cx = 0,
  cy = 0,
  type,
  count,
  ...props
}: ComponentProps<"g"> & {
  cx?: number
  cy?: number
  type: string
  count: number
}) {
  return (
    <g {...props}>
      <g transform={`translate(${cx},${cy})`}>
        <circle
          r={12}
          fill="transparent"
          stroke="none"
          className="group-focus-visible:stroke-ring group-focus-visible:stroke-2"
        />
        <InvestmentEventSymbol type={type} count={count} />
      </g>
    </g>
  )
}

export function InvestmentEventSymbol({
  type,
  count = 1,
}: {
  type: string
  count?: number
}) {
  return (
    <g
      aria-hidden="true"
      fill="var(--chart-5)"
      stroke="var(--background)"
      strokeWidth={1}
    >
      {type === "buy" || type === "subscription" || type === "contribution" ? (
        <path data-event-symbol="buy" d="M 0 -6 L 6 5 L -6 5 Z" />
      ) : type === "sell" || type === "redemption" || type === "maturity" ? (
        <path data-event-symbol="sell" d="M -6 -5 L 6 -5 L 0 6 Z" />
      ) : type === "distribution" ||
        type === "coupon" ||
        type === "installment" ? (
        <g data-event-symbol="distribution">
          <circle r={8} fill="var(--background)" stroke="var(--chart-5)" />
          <text
            textAnchor="middle"
            y={4}
            stroke="none"
            fontSize={12}
            fontWeight={600}
          >
            $
          </text>
        </g>
      ) : (
        <path data-event-symbol="corporate" d="M 0 -6 L 6 0 L 0 6 L -6 0 Z" />
      )}
      {count > 1 ? (
        <text x={8} y={-7} stroke="none" fontSize={10} fontWeight={600}>
          {count}
        </text>
      ) : null}
    </g>
  )
}
