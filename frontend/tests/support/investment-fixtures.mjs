import { createElement } from "react"
import { renderToStaticMarkup as renderMarkup } from "react-dom/server"
import { plainMoney } from "./money-markup.mjs"
import "./tsx-loader.mjs"

const renderToStaticMarkup = (element) => plainMoney(renderMarkup(element))

const { TooltipProvider } = await import("../../components/ui/tooltip.tsx")
const { InvestmentFinancialSummary } =
  await import("../../components/investments/financial-summary.tsx")

export const history = () => ({
  first_purchase_date: "2025-01-02",
  through: "2025-01-10",
  points: [],
  events: [],
  cash_series: [],
  summary: {
    quantity: "100",
    cost: "1000",
    average_price: "10",
    market_value: null,
    unrealized: null,
    unrealized_percentage: null,
    realized: "0",
    net_purchases: "1000",
    net_sales: "0",
    distributions_received: "0",
    economic_result: null,
    economic_result_partial: true,
    has_sales: false,
  },
  limitations: [],
  source: "yahoo",
  updated_at: null,
  sync_status: "pending",
})

export const accountName = () => "Plataforma de teste"

export const walletPosition = (overrides = {}) => ({
  instrument_id: 1,
  ticker: "PETR4",
  currency: "BRL",
  market: "B3",
  quantity: "10",
  acquisition_cost: "100",
  net_purchases: "100",
  economic_result: "22",
  distributions_accounted: "2",
  current_price: "12",
  current_market_value: "120",
  current_price_time: "2025-01-10T14:30:00-03:00",
  last_close: "11",
  last_trading_date: "2025-01-09",
  market_value: "110",
  daily_change: "1",
  daily_change_percentage: "0.0909090909",
  daily_change_applies: true,
  sync: { status: "ready" },
  ...overrides,
})

export function summary(data) {
  return renderToStaticMarkup(
    createElement(
      TooltipProvider,
      null,
      createElement(InvestmentFinancialSummary, {
        data: {
          ticker: "PETR4",
          currency: "BRL",
          position: null,
          history: data,
        },
      })
    )
  )
}
