"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import Bracket from "@/components/Bracket";
import CompetitorCard from "@/components/CompetitorCard";
import UsageMeter from "@/components/UsageMeter";
import { api, DECIDED_BY, usePolled, type Agent, type ArenaEvent, type RunDetail } from "@/lib/api";

/** The phase, read from saved state only. */
function currentPhase({ run, agents, matches }: RunDetail) {
  if (agents.some((a) => !a.has_solution)) {
    return `Spawn · ${agents.filter((a) => a.has_solution).length} of ${agents.length} solutions saved`;
  }
  const open = matches.filter((m) => m.status !== "decided");
  if (open.length === 0) return "Pairing the next round";
  const phase = ["pending", "attacking", "defending", "judging"].find((s) => open.some((m) => m.status === s));
  const label = { pending: "pairing", attacking: "attack", defending: "defence and revision", judging: "blind judging" };
  return `Round ${run.current_round} · ${label[phase as keyof typeof label]}`;
}

function describe(event: ArenaEvent, name: string) {
  const { payload } = event;
  switch (event.type) {
    case "run_created": return `Tournament created${allowance(payload.provider_remaining)}`;
    case "solution_submitted": return `${name} submitted a solution`;
    case "round_started": return `Round ${event.round} started`;
    case "bye": return `${name} has a bye in round ${event.round}`;
    case "attack_submitted": return `${name} raised ${payload.count} attacks`;
    case "defence_submitted": return `${name} answered: conceded ${payload.conceded}, rebutted ${payload.rebutted}`;
    case "match_decided": return `${name} wins by ${DECIDED_BY[payload.decided_by!]}`;
    case "eliminated": return `${name} is eliminated`;
    case "advanced": return payload.via === "bye" ? null : `${name} advances`;
    case "champion": return `${name} is the champion`;
    case "synthesis_mismatch":
    case "synthesis_missing": return "The judge’s polish was not used; the champion’s own solution is final";
    case "run_failed": return `Stopped in the ${payload.phase} phase`;
    case "run_interrupted": return "Interrupted";
    case "run_resumed": return `Resumed${allowance(payload.provider_remaining)}`;
    default: return event.type;
  }
}

function allowance(remaining: number | null | undefined) {
  return remaining == null ? "" : ` · OpenRouter allowed ${remaining} more free requests today`;
}

function badge(agent: Agent, running: boolean) {
  if (agent.status === "champion") return "Champion";
  if (agent.status === "eliminated") return `Out in round ${agent.eliminated_round}`;
  if (!agent.has_solution) return running ? "Writing" : "No solution";
  return "Still in";
}

export default function LiveArena() {
  const { id } = useParams<{ id: string }>();
  const { data, error, reload } = usePolled(id, () => api.getRun(id), (d) => d.run.status === "running");
  const [confirmResume, setConfirmResume] = useState(false);
  const [resumeError, setResumeError] = useState<string | null>(null);

  if (!data) {
    return <p className={error ? "text-red-700" : "text-gray-500"}>{error ?? "Loading…"}</p>;
  }
  const { run, agents, matches, events, usage } = data;
  const running = run.status === "running";
  const stopped = run.status === "failed" || run.status === "interrupted";
  const names = new Map(agents.map((a) => [a.id, a.name]));

  async function resume() {
    setConfirmResume(false);
    setResumeError(null);
    try {
      await api.resumeRun(id);
      reload();
    } catch (e) {
      setResumeError((e as Error).message);
    }
  }

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold">
          {running ? currentPhase(data) : run.status === "completed" ? "Tournament complete" : `Tournament ${run.status}`}
        </h1>
        <p className="mt-1 line-clamp-3 text-sm whitespace-pre-wrap text-gray-600">{run.task}</p>
        {error && <p className="mt-1 text-sm text-red-700">{error}</p>}
      </div>

      {run.status === "completed" && (
        <Link href={`/runs/${id}/champion`} className="block rounded-lg border border-green-300 bg-green-50 p-4 font-semibold">
          {names.get(run.champion_agent_id!)} is the champion. See the final response →
        </Link>
      )}

      {stopped && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm">
          <p className="font-semibold">
            {run.status === "failed" ? `Stopped in the ${run.failed_phase} phase` : "Interrupted before it finished"}
          </p>
          {run.error && <p className="break-words">{run.error}</p>}
          <p className="mt-1 text-gray-600">
            Saved work is kept. Resuming repeats none of it and has {usage.cap - usage.attempts} attempts left.
          </p>
          {resumeError && <p className="mt-1 text-red-700">{resumeError}</p>}
          <div className="mt-2 flex gap-2">
            {confirmResume ? (
              <>
                <button className="button" onClick={resume}>Confirm resume</button>
                <button className="button-quiet" onClick={() => setConfirmResume(false)}>Cancel</button>
              </>
            ) : (
              <button className="button" onClick={() => setConfirmResume(true)}>Resume</button>
            )}
          </div>
        </div>
      )}

      <UsageMeter usage={usage} />
      <Bracket run={run} agents={agents} matches={matches} />

      <section>
        <h2 className="mb-2 font-semibold">Competitors <span className="text-sm font-normal text-gray-500">seed {run.seed}</span></h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {agents.map((agent) => (
            <CompetitorCard
              key={agent.id}
              name={agent.name}
              card={agent.card}
              badge={badge(agent, running)}
              tone={agent.status === "champion" ? "winner" : agent.status === "eliminated" ? "out" : "plain"}
            />
          ))}
        </div>
      </section>

      <section className="panel">
        <h2 className="mb-2 font-semibold">History <span className="text-sm font-normal text-gray-500">newest first</span></h2>
        <ol className="max-h-64 space-y-1 overflow-y-auto text-sm">
          {[...events].reverse().map((event) => {
            const text = describe(event, names.get(event.agent_id ?? "") ?? "");
            return text && (
              <li key={event.id} className="flex gap-3">
                <span className="shrink-0 font-mono text-xs text-gray-400">
                  {new Date(event.created_at).toLocaleTimeString()}
                </span>
                <span>{text}</span>
              </li>
            );
          })}
        </ol>
      </section>
    </div>
  );
}
