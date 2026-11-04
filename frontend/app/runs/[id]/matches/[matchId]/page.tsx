"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import AttackPanel from "@/components/AttackPanel";
import CompetitorCard from "@/components/CompetitorCard";
import JudgePanel from "@/components/JudgePanel";
import SolutionTabs from "@/components/SolutionTabs";
import { api, usePolled, type Agent } from "@/lib/api";

export default function MatchDetail() {
  const { id, matchId } = useParams<{ id: string; matchId: string }>();
  const { data, error } = usePolled(
    matchId,
    async () => {
      const [{ run }, detail] = await Promise.all([api.getRun(id), api.getMatch(id, matchId)]);
      return { run, ...detail };
    },
    (d) => d.run.status === "running" && d.match.status !== "decided",
  );

  if (!data) {
    return <p className={error ? "text-red-700" : "text-gray-500"}>{error ?? "Loading…"}</p>;
  }
  const { run, match, agents, attacks, defences, evaluation } = data;
  const [first, second] = agents;

  const solutions = (agent: Agent) => {
    const entered = agent.id === match.agent_1_id ? match.solution_1_in : match.solution_2_in;
    const revised = defences.find((d) => d.defender_id === agent.id)?.revised_solution;
    return [
      { label: "Initial solution", content: agent.initial_solution },
      // From round 2 on, a competitor enters with its last revision rather than its first draft.
      { label: "Entered this match", content: entered !== agent.initial_solution ? entered : undefined },
      { label: "Revised solution", content: revised },
    ].filter((tab): tab is { label: string; content: string } => Boolean(tab.content));
  };

  const checksFor = (agentId: string) => {
    if (!evaluation) return undefined;
    const label = evaluation.mapping.A === agentId ? "A" : "B";
    return evaluation.verdict.candidates[label].attack_checks;
  };

  return (
    <div className="space-y-6">
      <div>
        <Link href={`/runs/${id}`} className="text-sm text-accent">← Bracket</Link>
        <h1 className="text-2xl font-bold">
          {match.is_championship ? "Championship match" : `Round ${match.round} · Match ${match.number}`}
        </h1>
        {error && <p className="text-sm text-red-700">{error}</p>}
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        {agents.map((agent) => (
          <CompetitorCard
            key={agent.id}
            name={agent.name}
            card={agent.card}
            badge={match.winner_id === agent.id ? "Winner" : match.loser_id === agent.id ? "Eliminated" : undefined}
            tone={match.winner_id === agent.id ? "winner" : match.loser_id === agent.id ? "out" : "plain"}
          />
        ))}
      </div>

      <section>
        <h2 className="mb-2 font-semibold">1 · Solutions</h2>
        <div className="grid gap-4 md:grid-cols-2">
          {agents.map((agent) => (
            <div key={agent.id} className="min-w-0">
              <p className="mb-1 text-sm font-semibold">{agent.name}</p>
              <SolutionTabs tabs={solutions(agent)} />
            </div>
          ))}
        </div>
      </section>

      <section>
        <h2 className="mb-2 font-semibold">2 · Attacks, defence and verification</h2>
        <div className="grid gap-4 md:grid-cols-2">
          {[[first, second], [second, first]].map(([defender, attacker]) => (
            <AttackPanel
              key={defender.id}
              attacker={attacker.name}
              defender={defender.name}
              attacks={attacks.find((a) => a.target_id === defender.id)?.records}
              responses={defences.find((d) => d.defender_id === defender.id)?.records}
              checks={checksFor(defender.id)}
            />
          ))}
        </div>
      </section>

      <section className="panel">
        <h2 className="mb-2 font-semibold">3 · Blind judging and decision</h2>
        <JudgePanel run={run} match={match} agents={agents} evaluation={evaluation} />
      </section>
    </div>
  );
}
