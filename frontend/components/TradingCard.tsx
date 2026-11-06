"use client";

import type { CSSProperties, PointerEvent } from "react";
import type { Card } from "@/lib/api";

const PARTS = [
  ["reasoning_mode", "Reasoning"],
  ["workflow", "Workflow"],
  ["strategy", "Strategy"],
] as const;

// One glyph per seat, in the order the backend lists the competitors. Colours are --fighter-1 to 7.
const ICONS = [
  <path key="bolt" d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z" />,
  <g key="layers"><path d="m12 3 9 5-9 5-9-5 9-5Z" /><path d="m3 13 9 5 9-5" /><path d="m3 17.5 9 5 9-5" /></g>,
  <g key="lens"><circle cx="10.5" cy="10.5" r="6.5" /><path d="m20 20-4.9-4.9" /></g>,
  <g key="proof"><path d="M14 3H6v18h12V7l-4-4Z" /><path d="M14 3v4h4" /><path d="m9 14 2 2 4-4" /></g>,
  <path key="spark" d="M12 3c.6 4.6 2.4 6.4 7 7-4.6.6-6.4 2.4-7 7-.6-4.6-2.4-6.4-7-7 4.6-.6 6.4-2.4 7-7Z" />,
  <g key="nodes"><circle cx="5" cy="6" r="2.5" /><circle cx="19" cy="6" r="2.5" /><circle cx="12" cy="18" r="2.5" /><path d="M7.5 6h9M6.3 8.2l4.4 7.6M17.7 8.2l-4.4 7.6" /></g>,
  <g key="target"><circle cx="12" cy="12" r="8" /><circle cx="12" cy="12" r="3.5" /><path d="M12 2v4M12 18v4M2 12h4M18 12h4" /></g>,
];

/** A competitor's glyph, by seat. Decorative: the name always sits beside it. */
export function FighterIcon({ seat, className }: { seat: number; className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {ICONS[seat % ICONS.length]}
    </svg>
  );
}

/** Sets --fighter to the seat's colour token. */
export function fighterStyle(seat: number) {
  return { "--fighter": `var(--fighter-${(seat % ICONS.length) + 1})` } as CSSProperties;
}

const TILT = 12; // degrees at the card's edge

function tilt(event: PointerEvent<HTMLElement>) {
  if (event.pointerType !== "mouse") return;
  const card = event.currentTarget;
  const box = card.getBoundingClientRect();
  const x = (event.clientX - box.left) / box.width - 0.5;
  const y = (event.clientY - box.top) / box.height - 0.5;
  card.style.setProperty("--ry", `${(x * TILT).toFixed(2)}deg`);
  card.style.setProperty("--rx", `${(-y * TILT).toFixed(2)}deg`);
}

function settle(event: PointerEvent<HTMLElement>) {
  event.currentTarget.style.removeProperty("--rx");
  event.currentTarget.style.removeProperty("--ry");
}

/** A competitor's strategy card as a collectible: its own colour and glyph, tilting under the mouse. */
export default function TradingCard({ name, card, seat }: { name: string; card: Card; seat: number }) {
  return (
    <article
      className="tcard"
      style={fighterStyle(seat)}
      onPointerMove={tilt}
      onPointerLeave={settle}
    >
      <div className="tcard-art">
        <h3 className="tcard-name">{name}</h3>
        <FighterIcon seat={seat} className="tcard-icon" />
      </div>
      <dl className="tcard-stats">
        {PARTS.map(([key, label]) => (
          <div key={key}>
            <dt>{label}</dt>
            <dd>{card[key].name}</dd>
          </div>
        ))}
      </dl>
      <details className="tcard-how">
        <summary>What the card says</summary>
        {PARTS.map(([key]) => (
          <p key={key}>{card[key].how}</p>
        ))}
      </details>
    </article>
  );
}
