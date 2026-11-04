import type { AttackCheck, AttackRecord, ResponseRecord } from "@/lib/api";

const SEVERITY = {
  FATAL: "bg-red-100 text-red-800",
  MAJOR: "bg-orange-100 text-orange-800",
  MINOR: "bg-gray-100 text-gray-700",
};

const VERDICT = {
  FIXED: "text-green-700",
  REBUTTED: "text-accent",
  STANDING: "text-red-700",
};

/** Every attack on one competitor, with its answer and the judge's check underneath. */
export default function AttackPanel({ attacker, defender, attacks, responses, checks }: {
  attacker: string;
  defender: string;
  attacks?: AttackRecord[];
  responses?: ResponseRecord[];
  checks?: AttackCheck[];
}) {
  return (
    <div>
      <h3 className="mb-2 text-sm font-semibold">
        {attacker} attacks {defender}
        {attacks && <span className="font-normal text-gray-500"> · {attacks.length}</span>}
      </h3>
      {!attacks && <p className="text-sm text-gray-500">No attacks saved yet.</p>}
      {attacks?.length === 0 && <p className="text-sm text-gray-500">No attacks were raised.</p>}
      <div className="space-y-2">
        {attacks?.map((attack) => {
          const response = responses?.find((r) => r.id === attack.id);
          const check = checks?.find((c) => c.id === attack.id);
          return (
            <div key={attack.id} className="rounded-md border border-gray-200 bg-white p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="text-gray-500">#{attack.id}</span>
                <span className={`rounded px-1.5 py-0.5 font-semibold ${SEVERITY[attack.severity]}`}>
                  {attack.severity}
                </span>
                <span className="font-semibold">{attack.category}</span>
                <span className="text-gray-500">at {attack.where}</span>
              </div>
              <p className="mt-1">{attack.problem}</p>
              {response && (
                <p className="mt-2 border-l-2 border-gray-300 pl-2">
                  <span className="font-semibold">{response.decision === "CONCEDE" ? "Conceded" : "Rebutted"}: </span>
                  {response.reason}
                </p>
              )}
              {check && (
                <p className={`mt-1 border-l-2 border-current pl-2 ${VERDICT[check.verdict]}`}>
                  <span className="font-semibold">Judge: {check.verdict}</span>
                  {check.note && <span> — {check.note}</span>}
                </p>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
