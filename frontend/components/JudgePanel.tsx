import { DECIDED_BY, type Agent, type Evaluation, type Match, type Run } from "@/lib/api";

/** The blind verdict, then what Python decided from it. */
export default function JudgePanel({ run, match, agents, evaluation }: {
  run: Run;
  match: Match;
  agents: Agent[];
  evaluation: Evaluation | null;
}) {
  if (!evaluation || !match.scores) {
    return <p className="text-sm text-gray-500">No verdict saved yet.</p>;
  }
  const scores = match.scores;
  const name = (id: string) => agents.find((a) => a.id === id)!.name;
  const labelOf = (id: string) => (evaluation.mapping.A === id ? "A" : "B");
  const ids = agents.map((a) => a.id);

  return (
    <div className="space-y-4">
      <p className="text-sm text-gray-600">
        The judge saw only “Candidate A” and “Candidate B”: no names, cards or model.
      </p>

      <table className="w-full table-fixed text-sm">
        <thead>
          <tr className="border-b border-gray-200 text-left">
            <th className="w-40 py-2">Criterion (weight)</th>
            {ids.map((id) => (
              <th key={id} className="py-2">
                {name(id)} <span className="font-normal text-gray-500">· seen as {labelOf(id)}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Object.entries(run.rubric).map(([criterion, { weight }]) => (
            <tr key={criterion} className="border-b border-gray-100">
              <td className="py-2 capitalize">{criterion} <span className="text-gray-500">({weight})</span></td>
              {ids.map((id) => (
                <td key={id} className="py-2 pr-4">
                  <div className="flex items-center gap-2">
                    <div className="h-2 flex-1 rounded bg-gray-200">
                      <div className="h-2 rounded bg-accent" style={{ width: `${scores[id].criteria[criterion] * 10}%` }} />
                    </div>
                    <span className="w-8 text-right font-mono">{scores[id].criteria[criterion]}</span>
                  </div>
                </td>
              ))}
            </tr>
          ))}
          <tr className="font-semibold">
            <td className="py-2">Weighted total</td>
            {ids.map((id) => (
              <td key={id} className="py-2">
                {scores[id].total} / 100
                <span className="block text-xs font-normal text-gray-500">{scores[id].standing} attacks standing</span>
              </td>
            ))}
          </tr>
        </tbody>
      </table>

      {ids.map((id) => {
        const flaw = evaluation.verdict.candidates[labelOf(id)].fatal_flaw;
        return flaw && (
          <div key={id} className="rounded-md border border-red-200 bg-red-50 p-3 text-sm">
            <p className="font-semibold text-red-800">Fatal flaw in {name(id)}: {flaw.description}</p>
            <p>Evidence: {flaw.evidence}</p>
          </div>
        );
      })}

      <div className="rounded-md bg-gray-50 p-3 text-sm">
        <p className="font-semibold">Judge’s reasoning</p>
        <p>{evaluation.verdict.reason}</p>
        <p className="mt-1 text-gray-500">The judge preferred {name(evaluation.preferred_id)}.</p>
      </div>

      <div className="rounded-md border border-green-300 bg-green-50 p-3 text-sm">
        <p className="font-semibold">
          Backend decision: {name(match.winner_id!)} wins, by {DECIDED_BY[match.decided_by!]}.
        </p>
        <p className="text-gray-600">
          Python applied the rules to the judge’s numbers
          {evaluation.preferred_id !== match.winner_id && ", overriding the judge’s preference"}.
        </p>
      </div>
    </div>
  );
}
