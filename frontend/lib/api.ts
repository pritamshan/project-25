/**
 * API client for the Project 25 backend. Every fetch lives here.
 */

import { useEffect, useState } from "react";

const API_BASE = "http://127.0.0.1:8025";
const POLL_MS = 2000;

export type Part = { name: string; how: string };
export type Card = { reasoning_mode: Part; workflow: Part; strategy: Part };

export type Config = {
  mode: string;
  competitors: string[];
  models: string[];
  deck_size: number;
  planned_calls: number;
  attempt_cap: number;
  local_budget_remaining: number;
};

export type Preview = { seed: number; competitors: { name: string; card: Card }[] };

export type RunStatus = "running" | "completed" | "failed" | "interrupted";

export type RunSummary = {
  id: string;
  task: string;
  status: RunStatus;
  current_round: number;
  champion: string | null;
  created_at: string;
};

export type Run = {
  id: string;
  task: string;
  seed: number;
  model: string;
  status: RunStatus;
  current_round: number;
  bye_agent_id: string | null;
  champion_agent_id: string | null;
  final_response: string | null;
  final_source: "judge_polish" | "winner_revision" | null;
  rubric: Record<string, { weight: number; anchors: string }>;
  failed_phase: string | null;
  error: string | null;
  created_at: string;
};

export type Agent = {
  id: string;
  name: string;
  card: Card;
  status: "active" | "eliminated" | "champion";
  eliminated_round: number | null;
  has_solution?: boolean;
  initial_solution?: string | null;
};

export type MatchScore = {
  total: number;
  criteria: Record<string, number>;
  fatal: boolean;
  standing: number;
};

export type Match = {
  id: string;
  round: number;
  number: number;
  agent_1_id: string;
  agent_2_id: string;
  status: "pending" | "attacking" | "defending" | "judging" | "decided";
  is_championship: boolean;
  winner_id: string | null;
  loser_id: string | null;
  decided_by: string | null;
  judge_reason: string | null;
  scores: Record<string, MatchScore> | null;
  attacks_in?: number;
  defences_in?: number;
  solution_1_in?: string;
  solution_2_in?: string;
};

export type ArenaEvent = {
  id: number;
  type: string;
  round: number | null;
  match_id: string | null;
  agent_id: string | null;
  payload: {
    count?: number;
    conceded?: number;
    rebutted?: number;
    via?: string;
    phase?: string;
    decided_by?: string;
    provider_remaining?: number | null;
  };
  created_at: string;
};

export type Usage = {
  attempts: number;
  succeeded: number;
  failed: number;
  unknown: number;
  in_flight: number;
  prompt_tokens: number;
  completion_tokens: number;
  cost: number;
  planned: number;
  cap: number;
};

export type RunDetail = {
  run: Run;
  agents: Agent[];
  matches: Match[];
  events: ArenaEvent[];
  usage: Usage;
};

export type AttackRecord = {
  id: number;
  category: string;
  severity: "FATAL" | "MAJOR" | "MINOR";
  where: string;
  problem: string;
};

export type ResponseRecord = { id: number; decision: "CONCEDE" | "REBUT"; reason: string };

export type AttackCheck = { id: number; verdict: "FIXED" | "REBUTTED" | "STANDING"; note: string };

export type CandidateVerdict = {
  scores: Record<string, number>;
  fatal_flaw: { description: string; evidence: string } | null;
  attack_checks: AttackCheck[];
};

export type Evaluation = {
  mapping: { A: string; B: string };
  verdict: {
    candidates: { A: CandidateVerdict; B: CandidateVerdict };
    preferred: "A" | "B";
    reason: string;
  };
  preferred_id: string;
};

export type MatchDetail = {
  match: Match;
  agents: Agent[];
  attacks: { attacker_id: string; target_id: string; records: AttackRecord[] }[];
  defences: { defender_id: string; records: ResponseRecord[]; revised_solution: string }[];
  evaluation: Evaluation | null;
};

/** How the backend's decide() rules read on screen. */
export const DECIDED_BY: Record<string, string> = {
  fatal_flaw: "a verified fatal flaw",
  total: "the higher weighted total",
  standing_attacks: "fewer standing attacks",
  correctness: "higher correctness",
  judge_preference: "the judge's preference, after an exact tie",
};

async function request<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, body === undefined
      ? { cache: "no-store" }
      : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch {
    throw new Error("Cannot reach the backend on port 8025. Is it running?");
  }
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw new Error(typeof detail === "string" ? detail : `Request failed (${response.status})`);
  }
  return response.json();
}

export const api = {
  getConfig: () => request<Config>("/api/config"),
  previewCards: () => request<Preview>("/api/preview"),
  startRun: (task: string, seed: number, model: string) =>
    request<{ id: string }>("/api/runs", { task, seed, model, confirmed: true }),
  resumeRun: (id: string) => request<{ id: string }>(`/api/runs/${id}/resume`, { confirmed: true }),
  listRuns: () => request<RunSummary[]>("/api/runs"),
  getRun: (id: string) => request<RunDetail>(`/api/runs/${id}`),
  getMatch: (runId: string, matchId: string) =>
    request<MatchDetail>(`/api/runs/${runId}/matches/${matchId}`),
};

/**
 * Load saved backend state, and keep reloading while `isLive` says it can still change.
 * A failed load is retried, so the page recovers when the backend comes back.
 */
export function usePolled<T>(key: string, load: () => Promise<T>, isLive: (data: T) => boolean) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    let cancelled = false;

    async function tick() {
      let again = true;
      try {
        const next = await load();
        if (cancelled) return;
        setData(next);
        setError(null);
        again = isLive(next);
      } catch (e) {
        if (cancelled) return;
        setError((e as Error).message);
      }
      if (again) timer = setTimeout(tick, POLL_MS);
    }

    tick();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
    // load and isLive are new on every render; `key` says when they really change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, version]);

  return { data, error, reload: () => setVersion((v) => v + 1) };
}
