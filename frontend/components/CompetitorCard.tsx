import type { Card } from "@/lib/api";

const PARTS = [
  ["reasoning_mode", "Reasoning"],
  ["workflow", "Workflow"],
  ["strategy", "Strategy"],
] as const;

const TONES = {
  plain: "border-gray-200 bg-white",
  winner: "border-green-300 bg-green-50",
  out: "border-gray-200 bg-gray-100 text-gray-500",
};

export default function CompetitorCard({ name, card, badge, tone = "plain" }: {
  name: string;
  card: Card;
  badge?: string;
  tone?: keyof typeof TONES;
}) {
  return (
    <div className={`rounded-lg border p-3 ${TONES[tone]}`}>
      <div className="flex items-start justify-between gap-2">
        <h3 className="font-semibold">{name}</h3>
        {badge && <span className="shrink-0 rounded bg-black/5 px-2 py-0.5 text-xs">{badge}</span>}
      </div>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-2 text-xs">
        {PARTS.map(([key, label]) => (
          <div key={key} className="contents">
            <dt className="text-gray-500">{label}</dt>
            <dd className="font-medium">{card[key].name}</dd>
          </div>
        ))}
      </dl>
      <details className="mt-2 text-xs text-gray-600">
        <summary className="cursor-pointer text-accent">What the card says</summary>
        {PARTS.map(([key]) => (
          <p key={key} className="mt-1">{card[key].how}</p>
        ))}
      </details>
    </div>
  );
}
