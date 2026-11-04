import Link from "next/link";
import { DECIDED_BY, type Agent, type Match, type Run } from "@/lib/api";

// Seven competitors always give this shape.
const ROUNDS = [
  { round: 1, title: "Round 1", matches: 3 },
  { round: 2, title: "Round 2", matches: 2 },
  { round: 3, title: "Championship", matches: 1 },
];

function matchStatus(match: Match, running: boolean) {
  if (match.status === "decided") return "Decided";
  const phase = {
    pending: "Waiting",
    attacking: `Attack ${match.attacks_in}/2`,
    defending: `Defence ${match.defences_in}/2`,
    judging: "Judging",
  }[match.status];
  return running ? phase : `Stopped · ${phase.toLowerCase()}`;
}

function BracketMatch({ run, match, agents }: { run: Run; match: Match; agents: Map<string, Agent> }) {
  const running = run.status === "running";
  const active = running && match.status !== "decided";

  return (
    <Link
      href={`/runs/${run.id}/matches/${match.id}`}
      className={`block rounded-lg border bg-white p-3 hover:border-accent ${active ? "border-accent" : "border-gray-200"}`}
    >
      <div className="mb-2 flex justify-between text-xs text-gray-500">
        <span>Match {match.number}</span>
        <span className={active ? "font-semibold text-accent" : ""}>{matchStatus(match, running)}</span>
      </div>
      {[match.agent_1_id, match.agent_2_id].map((id) => {
        const agent = agents.get(id)!;
        const won = match.winner_id === id;
        const lost = match.loser_id === id;
        return (
          <div
            key={id}
            className={`mt-1 flex items-center justify-between rounded px-2 py-1 ${won ? "bg-green-100" : "bg-gray-50"}`}
          >
            <span className={lost ? "text-gray-400 line-through" : ""}>
              <span className="text-sm font-semibold">{agent.name}</span>
              <span className="block text-xs text-gray-500">{agent.card.reasoning_mode.name}</span>
            </span>
            {match.scores && <span className="font-mono text-sm">{match.scores[id].total}</span>}
          </div>
        );
      })}
      {match.decided_by && <p className="mt-2 text-xs text-gray-500">Decided by {DECIDED_BY[match.decided_by]}</p>}
    </Link>
  );
}

export default function Bracket({ run, agents, matches }: { run: Run; agents: Agent[]; matches: Match[] }) {
  const byId = new Map(agents.map((agent) => [agent.id, agent]));
  const bye = run.bye_agent_id ? byId.get(run.bye_agent_id) : null;
  const champion = run.champion_agent_id ? byId.get(run.champion_agent_id) : null;

  return (
    <div className="grid gap-4 md:grid-cols-3">
      {ROUNDS.map(({ round, title, matches: expected }) => {
        const played = matches.filter((m) => m.round === round);
        return (
          <section key={round} className="flex flex-col justify-around gap-3">
            <h2 className="text-center text-sm font-semibold tracking-wide text-gray-500 uppercase">{title}</h2>
            {played.map((match) => (
              <BracketMatch key={match.id} run={run} match={match} agents={byId} />
            ))}
            {Array.from({ length: expected - played.length }, (_, i) => (
              <div key={i} className="rounded-lg border border-dashed border-gray-300 p-6 text-center text-xs text-gray-400">
                Not paired yet
              </div>
            ))}
            {round === 1 && bye && (
              <div className="rounded-lg border border-dashed border-gray-300 bg-white p-3 text-sm">
                <span className="font-semibold">{bye.name}</span>
                <span className="block text-xs text-gray-500">Bye: advances without a match</span>
              </div>
            )}
            {round === 3 && champion && (
              <Link href={`/runs/${run.id}/champion`} className="rounded-lg border border-green-300 bg-green-50 p-3 text-center">
                <span className="block text-xs text-green-800">Champion</span>
                <span className="font-bold">{champion.name}</span>
              </Link>
            )}
          </section>
        );
      })}
    </div>
  );
}
