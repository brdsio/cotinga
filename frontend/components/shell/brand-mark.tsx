import { cn } from "cn"

export function BrandMark({
  className,
  compact = false,
}: {
  className?: string
  compact?: boolean
}) {
  return (
    <svg
      viewBox="309 274 660 660"
      aria-hidden="true"
      className={cn("size-6 shrink-0", className)}
    >
      <path
        className="fill-brand-ink"
        fillRule="evenodd"
        d="M429 914C416 876 414 827 417 780c4-69 27-115 66-167 36-47 53-80 52-135-2-56-1-92 29-133 25-34 65-52 106-52 42 0 76 18 94 45 19-2 36 3 48 8-15 18-27 36-38 47 0 25-11 55-11 93-1 41 16 72 39 107 32 51 56 104 59 165 2 54-8 111-12 156H429Z
           M497 656c15-24 43-52 61-80 21-32 24-66 52-91 21-20 49-26 76-41 18-11 27-28 36-38 12 6 33 4 49-10-11 34-20 64-21 92-1 48 26 91 53 178-24 4-37 10-60 23-40 22-80 21-118 14-48-9-94-36-128-47Z"
      />
      {!compact && (
        <path
          className="fill-brand-crest"
          d="M720 391c6-29 22-50 44-53 20-1 36 3 48 8l-92 45Z"
        />
      )}
      <path
        className="fill-brand-wing"
        transform={
          compact ? "translate(659 550) scale(.9) translate(-659 -550)" : undefined
        }
        d="M522 644c19-22 42-47 55-72 15-28 19-58 45-82 20-18 48-22 73-38 14-9 23-17 31-25 11 2 24 0 34-5-11 29-19 58-20 83-1 46 29 83 56 148-23 3-39 13-58 22-32 16-72 19-110 10-36-8-77-30-106-41Z"
      />
      <circle cx="685" cy="367" r={compact ? 24 : 17} className="fill-brand-wing" />
    </svg>
  )
}
