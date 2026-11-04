import type { Usage } from "@/lib/api";

export default function UsageMeter({ usage }: { usage: Usage }) {
  const lost = usage.failed + usage.unknown;
  const width = (count: number) => ({ width: `${(count / usage.cap) * 100}%` });

  return (
    <div className="panel">
      <div className="flex flex-wrap justify-between gap-2 text-sm">
        <span className="font-semibold">
          API requests: {usage.succeeded} of {usage.planned} successful
        </span>
        <span className="text-gray-600">
          {usage.attempts} of {usage.cap} attempts used · {lost} failed
          {usage.in_flight > 0 && ` · ${usage.in_flight} in flight`}
        </span>
      </div>
      <div className="mt-2 flex h-2 overflow-hidden rounded bg-gray-200">
        <div className="bg-accent" style={width(usage.succeeded)} />
        <div className="bg-red-400" style={width(lost)} />
        <div className="bg-accent/40" style={width(usage.in_flight)} />
      </div>
      <p className="mt-2 text-xs text-gray-500">
        {usage.prompt_tokens.toLocaleString()} prompt tokens · {usage.completion_tokens.toLocaleString()} reply
        tokens · cost ${usage.cost.toFixed(2)}
      </p>
    </div>
  );
}
