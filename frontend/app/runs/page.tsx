"use client";

import Link from "next/link";
import type { CSSProperties } from "react";
import { FighterIcon, fighterStyle } from "@/components/TradingCard";
import { api, usePolled, type RunStatus } from "@/lib/api";

const STATUS: Record<RunStatus, string> = {
  running: "Running",
  completed: "Completed",
  failed: "Failed",
  interrupted: "Interrupted",
};

export default function History() {
  const { data: runs, error } = usePolled("runs", api.listRuns, (list) =>
    list.some((run) => run.status === "running"),
  );
  const { data: config } = usePolled("config", api.getConfig, () => false);
  const seatOf = (name: string) => config?.competitors.indexOf(name) ?? -1;

  return (
    <div className="arena" data-theme="arena">
      <h1 className="history-title">Run history</h1>

      {error && <p className="task-error" role="alert">{error}</p>}
      {!runs && !error && <p className="arena-status">Loading…</p>}

      {runs?.length === 0 && (
        <div className="history-empty">
          <p>No tournaments yet.</p>
          <Link href="/" className="btn-start">Start one</Link>
        </div>
      )}

      {runs && runs.length > 0 && (
        <ol className="history">
          {runs.map((run, i) => {
            const seat = run.champion ? seatOf(run.champion) : -1;
            return (
              <li key={run.id} style={{ "--i": Math.min(i, 10) } as CSSProperties}>
                <Link href={`/runs/${run.id}`} className="run-row">
                  <div className="run-meta">
                    <span className="run-status" data-status={run.status}>
                      {run.status === "running" && (
                        <svg className="run-spinner" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={3} strokeLinecap="round" aria-hidden="true">
                          <path d="M21 12a9 9 0 1 1-9-9" />
                        </svg>
                      )}
                      {STATUS[run.status]}
                    </span>
                    <time dateTime={run.created_at}>{new Date(run.created_at).toLocaleString()}</time>
                    <span>Round {run.current_round} of 3</span>
                    {run.champion && (
                      <span className="run-champion" style={seat >= 0 ? fighterStyle(seat) : undefined}>
                        {seat >= 0 && <FighterIcon seat={seat} className="run-champion-icon" />}
                        Champion: {run.champion}
                      </span>
                    )}
                  </div>
                  <p className="run-task">{run.task}</p>
                </Link>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
