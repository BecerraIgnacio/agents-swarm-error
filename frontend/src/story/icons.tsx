// Small line icons for the story phases, plus the Hypha logo.
const PATHS = {
  run: 'M8 5.5v13l10-6.5z',
  detect: 'M3 12h4l2.5-6 5 12 2.5-6h4',
  origin: 'M12 4a8 8 0 1 0 0 16a8 8 0 1 0 0-16M12 9.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 1 0 0-5',
  trace: 'M6 20V11a4 4 0 0 1 4-4h9M15 3l4 4-4 4',
  fix: 'M5 19L15 9M13 7l4 4M17 3v3M20 6h-3M9 4v2M8 5h2',
  follow: 'M4 12h15M13 6l6 6-6 6',
  compare: 'M4 5h6v14H4zM14 5h6v14h-6z',
  auto: 'M6 8h12v10H6zM12 4v4M9.5 12.5h0M14.5 12.5h0M3 12v3M21 12v3',
} as const

export type IconName = keyof typeof PATHS

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className="ic" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor"
      strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={PATHS[name]} />
    </svg>
  )
}

/** A branching hypha with a yellow bloom at one tip. */
export function Logo() {
  return (
    <svg className="logo" viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="var(--root)"
      strokeWidth="1.6" strokeLinecap="round" aria-hidden>
      <path d="M11 22c0-4 .5-6 1-9M12 13c-1-3-3.5-4-6-7.5M12 13c1.5-2.5 3.5-4 5.5-6M8.6 9.4 4.5 10M9 9.8 8 13.5M14.6 10l2.4 2.2" />
      <circle cx="18" cy="6.4" r="2.8" fill="var(--bloom)" stroke="none" />
    </svg>
  )
}
