"use client";
import { CLS_COLOR, Zone } from "@/lib/api";

export interface MapMarker { id: string; cls: string; x: number; y: number; alert?: boolean; label: string }

const KIND_FILL: Record<string, string> = {
  building: "#1c2633", entry: "#16262a", open: "#121a22", restricted: "#2a1a1f", perimeter: "#1a1d14", dock: "#123130",
};

/** Top-down site plan. Site coordinates have y pointing north, so they are flipped for SVG. */
export function SiteMap({ zones, size, drone, trail = [], markers = [], highlight, route, ghost }: {
  zones: Zone[]; size: { w: number; h: number }; drone?: { x: number; y: number; heading: number } | null;
  trail?: { x: number; y: number }[]; markers?: MapMarker[]; highlight?: string | null;
  /** A planned response flight: outbound path, then the leg home to the dock. */
  route?: { path: { x: number; y: number; kind?: string }[]; home: { x: number; y: number }[]; approved?: boolean } | null;
  /** Position of the simulated response drone. */
  ghost?: { x: number; y: number; heading: number } | null;
}) {
  const H = size.h;
  const fy = (y: number) => H - y;
  return (
    <svg viewBox={`-6 -6 ${size.w + 12} ${size.h + 12}`} className="h-full w-full" role="img" aria-label="Site map">
      <defs>
        <pattern id="grid" width="10" height="10" patternUnits="userSpaceOnUse">
          <path d="M10 0H0V10" fill="none" stroke="#18212c" strokeWidth="0.4" />
        </pattern>
      </defs>
      <rect x={0} y={0} width={size.w} height={size.h} fill="url(#grid)" stroke="#2a3644" strokeWidth="0.8" rx="2" />
      {zones.map((z) => {
        const on = highlight === z.id;
        return (
          <g key={z.id}>
            <rect x={z.x} y={fy(z.y + z.h)} width={z.w} height={z.h} rx="1.5"
              fill={KIND_FILL[z.kind] ?? "#121a22"}
              stroke={on ? "#2dd4bf" : z.kind === "restricted" ? "#7f1d1d" : "#2a3644"}
              strokeWidth={on ? 1.2 : 0.6} strokeDasharray={z.kind === "perimeter" ? "2 1.5" : undefined} />
            <text x={z.x + 2} y={fy(z.y + z.h) + 5.5} fontSize="4" fill={on ? "#99f6e4" : "#64748b"}
              fontFamily="var(--font-geist-sans)">{z.name}</text>
          </g>
        );
      })}
      {trail.length > 1 && (
        <polyline points={trail.map((p) => `${p.x},${fy(p.y)}`).join(" ")} fill="none"
          stroke="#2dd4bf" strokeOpacity="0.35" strokeWidth="0.8" strokeDasharray="1.5 1.5" />
      )}
      {route && route.path.length > 1 && (
        <g>
          <polyline points={route.home.map((p) => `${p.x},${fy(p.y)}`).join(" ")} fill="none"
            stroke="#fbbf24" strokeOpacity="0.3" strokeWidth="0.6" strokeDasharray="1 2" />
          <polyline points={route.path.map((p) => `${p.x},${fy(p.y)}`).join(" ")} fill="none"
            stroke="#fbbf24" strokeOpacity={route.approved ? 0.9 : 0.6} strokeWidth="0.9" strokeDasharray={route.approved ? undefined : "2.5 1.5"}
            strokeLinejoin="round" />
          {route.path.filter((p) => p.kind === "transit" || p.kind === "follow").map((p, i) => (
            <rect key={i} x={p.x - 1.6} y={fy(p.y) - 1.6} width="3.2" height="3.2" transform={`rotate(45 ${p.x} ${fy(p.y)})`}
              fill="#0b0f14" stroke="#fbbf24" strokeWidth="0.7" />
          ))}
        </g>
      )}
      {markers.map((m, i) => {
        const x = m.x + (i % 3) * 5 - 5, y = fy(m.y) - Math.floor(i / 3) * 5;
        return (
          <g key={m.id + i}>
            {m.alert && <circle cx={x} cy={y} r="3.2" fill="none" stroke="#f43f5e" strokeWidth="0.8" className="pulse-ring" />}
            <circle cx={x} cy={y} r="2.4" fill={CLS_COLOR[m.cls] ?? "#94a3b8"} stroke="#070a0e" strokeWidth="0.6" />
            <text x={x + 3.2} y={y + 1.3} fontSize="3.4" fill="#cbd5e1" fontFamily="var(--font-geist-mono)">{m.id}</text>
          </g>
        );
      })}
      {drone && (
        <g transform={`translate(${drone.x} ${fy(drone.y)}) rotate(${drone.heading})`}>
          <circle r="7" fill="#2dd4bf" fillOpacity="0.08" stroke="#2dd4bf" strokeOpacity="0.4" strokeWidth="0.5" />
          <path d="M0 -4.2 L3 3.2 L0 1.6 L-3 3.2 Z" fill="#2dd4bf" />
        </g>
      )}
      {ghost && (
        <g transform={`translate(${ghost.x} ${fy(ghost.y)})`}>
          <circle r="6" fill="#fbbf24" fillOpacity="0.12" stroke="#fbbf24" strokeOpacity="0.6" strokeWidth="0.5" className="pulse-ring" />
          <path d="M0 -4.2 L3 3.2 L0 1.6 L-3 3.2 Z" fill="#fbbf24" transform={`rotate(${ghost.heading})`} />
          <text x="5" y="-4" fontSize="3.4" fill="#fde68a" fontFamily="var(--font-geist-mono)">SIM</text>
        </g>
      )}
    </svg>
  );
}
