"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import CompetitorCard from "@/components/CompetitorCard";
import { Markdown } from "@/components/SolutionTabs";
import UsageMeter from "@/components/UsageMeter";
import { api, DECIDED_BY, usePolled } from "@/lib/api";

export default function Champion() {
  const { id } = useParams<{ id: string }>();
  const { data, error } = usePolled(
    id,
    async () => {
      const detail = await api.getRun(id);
      const final = detail.matches.find((m) => m.is_championship && m.status === "decided");
      return { ...detail, championship: final ? await api.getMatch(id, final.id) : null };
    },
    (d) => d.run.status === "running",
  );

  if (!data) {
    return <p className={error ? "text-red-700" : "text-gray-500"}>{error ?? "Loading…"}</p>;
  }
  const { run, agents, matches, events, usage, championship } = data;
  const champion = agents.find((a) => a.id === run.champion_agent_id);
  if (!champion || !championship) {
    return (
      <p className="panel text-sm">
        This tournament has no champion yet. <Link href={`/runs/${id}`} className="text-accent underline">See the bracket</Link>.
      </p>
    );
  }
  const names = new Map(agents.map((a) => [a.id, a.name]));
  const final = championship.match;
  const unpolished = championship.defences.find((d) => d.defender_id === champion.id)!.revised_solution;
  const total = (key: "count" | "conceded" | "rebutted", type: string) =>
    events.filter((e) => e.type === type).reduce((sum, e) => sum + (e.payload[key] ?? 0), 0);

  const journey = [1, 2, 3].map((round) => {
    const match = matches.find((m) => m.round === round && m.winner_id === champion.id);
    if (!match) return { round, text: "Bye: advanced without a match", href: null };
    const opponent = match.loser_id!;
    return {
      round,
      text: `Beat ${names.get(opponent)}, ${match.scores![champion.id].total} to ${match.scores![opponent].total}, by ${DECIDED_BY[match.decided_by!]}`,
      href: `/runs/${id}/matches/${match.id}`,
    };
  });

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <section className="rounded-xl border border-green-300 bg-green-50 p-6">
        <p className="text-sm font-semibold tracking-wide text-green-800 uppercase">Champion</p>
        <h1 className="text-4xl font-black tracking-tight">{champion.name}</h1>
        <p className="mt-2 line-clamp-3 text-sm whitespace-pre-wrap text-gray-700">{run.task}</p>
        <div className="mt-4 max-w-sm">
          <CompetitorCard name="Strategy card" card={champion.card} />
        </div>
      </section>

      <section className="panel">
        <h2 className="font-semibold">Final response</h2>
        <p className="mb-3 text-xs text-gray-500">
          {run.final_source === "judge_polish"
            ? "The champion’s revised solution, polished by the championship judge."
            : "The champion’s own revised solution, unchanged. The judge’s polish was not usable."}
        </p>
        <Markdown text={run.final_response!} />
        {run.final_source === "judge_polish" && (
          <details className="mt-4 border-t border-gray-200 pt-3">
            <summary className="cursor-pointer text-sm text-accent">Compare with the unpolished revision</summary>
            <div className="mt-3"><Markdown text={unpolished} /></div>
          </details>
        )}
      </section>

      <div className="grid gap-5 md:grid-cols-2">
        <section className="panel">
          <h2 className="mb-2 font-semibold">Winning journey</h2>
          <ol className="space-y-2 text-sm">
            {journey.map(({ round, text, href }) => (
              <li key={round}>
                <span className="font-semibold">{round === 3 ? "Championship" : `Round ${round}`}: </span>
                {href ? <Link href={href} className="hover:text-accent">{text}</Link> : text}
              </li>
            ))}
          </ol>
        </section>

        <section className="panel">
          <h2 className="mb-2 font-semibold">Championship match</h2>
          {[final.winner_id!, final.loser_id!].map((agentId) => (
            <div key={agentId} className="mb-1 flex justify-between text-sm">
              <span className={agentId === champion.id ? "font-semibold" : "text-gray-600"}>{names.get(agentId)}</span>
              <span className="font-mono">{final.scores![agentId].total} / 100</span>
            </div>
          ))}
          <p className="mt-2 text-sm text-gray-600">{final.judge_reason}</p>
          <Link href={`/runs/${id}/matches/${final.id}`} className="text-sm text-accent">All the evidence →</Link>
        </section>
      </div>

      <section className="panel">
        <h2 className="mb-2 font-semibold">Competition summary</h2>
        <p className="text-sm">
          {agents.length} competitors · {matches.length} matches · {run.current_round} rounds ·{" "}
          {total("count", "attack_submitted")} attacks raised · {total("conceded", "defence_submitted")} conceded ·{" "}
          {total("rebutted", "defence_submitted")} rebutted
        </p>
        <p className="mt-1 text-xs text-gray-500">
          Model {run.model} · seed {run.seed} · {new Date(run.created_at).toLocaleString()}
        </p>
      </section>

      <UsageMeter usage={usage} />
    </div>
  );
}
