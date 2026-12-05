import type { SVGProps } from "react";

// Minimal line-icon set (24x24, stroke based) so the UI has no external font/image dependency.
const PATHS: Record<string, string> = {
  mail: "M3 7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Zm0 0 9 6 9-6",
  shield: "M12 3 5 6v5c0 4.5 3 8.2 7 10 4-1.8 7-5.5 7-10V6l-7-3Zm-3 9 2.2 2.2L15.5 10",
  clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0-13v5l3 2",
  undo: "M9 14 4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3",
  settings: "M4 6h9m4 0h3M4 12h3m4 0h9M4 18h11m4 0h1M15 4v4M9 10v4M17 16v4",
  help: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm-2.500-12a2.700 2.700 0 1 1 3.700 2.500c-.8.400-1.200 1-1.200 1.800M12 17h.01",
  search: "m21 21-4.300-4.300M17 10.500a6.500 6.500 0 1 1-13 0 6.500 6.500 0 0 1 13 0Z",
  check: "m5 12.500 4.500 4.500L19 7.500",
  alert: "M12 4 2.500 20h19L12 4Zm0 6v4m0 3h.01",
  trash: "M4 7h16M10 11v6m4-6v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3",
  archive: "M3 5h18v4H3V5Zm1 4v10a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V9M10 13h4",
  tag: "M3 12V4h8l10 10-8 8L3 12Zm5-4h.01",
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 9a7 7 0 0 1 14 0",
  sparkle: "M12 3v4m0 10v4M3 12h4m10 0h4M6 6l2.500 2.500M15.500 15.500 18 18M18 6l-2.500 2.500M8.500 15.500 6 18",
  plug: "M9 3v5m6-5v5M6 8h12v3a6 6 0 0 1-12 0V8Zm6 9v4",
  chevron: "m9 6 6 6-6 6",
  size: "M4 4h6v6H4V4Zm10 0h6v6h-6V4ZM4 14h6v6H4v-6Zm10 3h6m-3-3v6",
  filter: "M4 5h16l-6 7v6l-4 2v-8L4 5Z",
  download: "M12 4v11m0 0-4-4m4 4 4-4M5 20h14",
  upload: "M12 16V5m0 0-4 4m4-4 4 4M5 20h14",
  x: "M6 6l12 12M18 6 6 18",
  inbox: "M4 13l2-8h12l2 8M4 13v6h16v-6M4 13h5l1 2h4l1-2h5",
  external: "M14 4h6v6m0-6-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5",
};

export type IconName = keyof typeof PATHS;

export default function Icon({ name, size = 18, ...rest }: { name: IconName; size?: number } & SVGProps<SVGSVGElement>) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false" {...rest}>
      <path d={PATHS[name]} />
    </svg>
  );
}

export function Logo({ size = 38 }: { size?: number }) {
  return (
    <span className="logo" style={{ width: size, height: size }} aria-hidden="true">
      <Icon name="mail" size={Math.round(size * 0.55)} />
    </span>
  );
}
