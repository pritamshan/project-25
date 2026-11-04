"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type CSSProperties } from "react";
import TradingCard from "@/components/TradingCard";
import { api, usePolled } from "@/lib/api";

const MAX_TASK = 20_000;

export default function NewArena() {
  const router = useRouter();
  const [deal, setDeal] = useState(0);
  const { data: config, error: configError } = usePolled("config", api.getConfig, () => false);
  const { data: preview, error: previewError } = usePolled(`cards-${deal}`, api.previewCards, () => false);
  const [task, setTask] = useState("");
  const [model, setModel] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function start() {
    setStarting(true);
    setError(null);
    try {
      const { id } = await api.startRun(task, preview!.seed, model || config!.models[0]);
      router.push(`/runs/${id}`);
    } catch (e) {
      setError((e as Error).message);
      setStarting(false);
      setConfirming(false);
    }
  }

  if (!config || !preview) {
    const loadError = configError ?? previewError;
    return (
      <p className="arena arena-status" data-theme="arena" data-state={loadError ? "error" : "loading"}>
        {loadError ?? "Loading…"}
      </p>
    );
  }
  const entrants = config.competitors.length;

  return (
    <div className="arena" data-theme="arena">
      <section className="arena-intro">
        <h1 className="arena-title">
          {["Seven competitors. ", "Six battles. ", "One champion."].map((line, i) => (
            <span key={line} className="arena-title-line" style={{ "--i": i } as CSSProperties}>{line}</span>
          ))}
        </h1>
        <p className="arena-lede">
          Seven strategies solve your task, attack each other, defend, revise and get judged blind in a knockout
          bracket until one survives.
        </p>
      </section>

      <section className="arena-stage" aria-label="Your task and the request budget">
        <div className="task">
          <label htmlFor="task" className="task-label">Your task</label>
          <textarea
            id="task"
            name="task"
            rows={6}
            maxLength={MAX_TASK}
            value={task}
            onChange={(e) => {
              setTask(e.target.value);
              setConfirming(false);
            }}
            placeholder="Describe one task. All seven competitors receive exactly this text."
            className="task-input"
          />
          <div className="task-meta">
            <label className="task-model">
              Model
              <select name="model" value={model} onChange={(e) => setModel(e.target.value)} className="task-select">
                {config.models.map((m) => (
                  <option key={m}>{m}</option>
                ))}
              </select>
            </label>
            <span className="task-count">
              {task.length.toLocaleString()} / {MAX_TASK.toLocaleString()} characters
            </span>
          </div>

          {error && (
            <p className="task-error" role="alert">
              {error} <Link href="/runs">See history</Link>
            </p>
          )}

          {!confirming ? (
            <button type="button" className="btn-start" disabled={!task.trim()} onClick={() => setConfirming(true)}>
              Start Arena
            </button>
          ) : (
            <div className="confirm">
              <p className="confirm-title">
                Seven competitors are ready. This tournament requires {config.planned_calls} successful API requests.
                The application attempt cap is {config.attempt_cap}.
              </p>
              <p className="confirm-note">
                {config.mode === "live"
                  ? `Live: real requests go to OpenRouter using ${model || config.models[0]}. First the backend checks that at least ${config.attempt_cap} free requests are left today; if not, nothing is sent.`
                  : "Mock mode: nothing is sent to a real model."}
              </p>
              <div className="confirm-actions">
                <button type="button" className="btn-start" disabled={starting} aria-busy={starting} onClick={start}>
                  {starting ? "Starting…" : "Confirm and start"}
                </button>
                <button type="button" className="btn-quiet" disabled={starting} onClick={() => setConfirming(false)}>
                  Cancel
                </button>
              </div>
            </div>
          )}
        </div>

        <div className="board">
          <div className="tally-block">
            <ul className="tally">
              {[
                [entrants, "solutions"],
                [2 * (entrants - 1), "attacks"],
                [2 * (entrants - 1), "defences"],
                [entrants - 1, "judgements"],
              ].map(([count, label]) => (
                <li key={label}>
                  <span className="tally-figure">{count}</span>
                  <span className="tally-label">{label}</span>
                </li>
              ))}
            </ul>
            <p className="board-note">Cap: {config.attempt_cap} attempts, retries included.</p>
          </div>
          <dl className="board-budget">
            <dt>Remaining known budget</dt>
            <dd className="board-figure">
              {config.local_budget_remaining} <span className="board-of">of {config.attempt_cap} today</span>
            </dd>
            <dd className="board-note">
              {config.mode === "live"
                ? `Counts this app's live attempts. OpenRouter's own free allowance is checked when you start; at least ${config.attempt_cap} must be left.`
                : "Counts live runs only. No key is set, so OpenRouter is never contacted."}
            </dd>
          </dl>
        </div>
      </section>

      <section aria-labelledby="roster-title">
        <div className="roster-head">
          <div>
            <h2 id="roster-title" className="roster-title">The competitors and their strategy cards</h2>
            <p className="roster-meta">
              Seed {preview.seed}. {entrants} of {config.deck_size} cards dealt.
            </p>
          </div>
          <div className="roster-actions">
            <button type="button" className="btn-quiet" onClick={() => setDeal(deal + 1)}>
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5" />
              </svg>
              Deal different cards
            </button>
          </div>
        </div>
        <ul className="roster">
          {preview.competitors.map(({ name, card }, i) => (
            // The seed in the key replays the deal animation each time new cards arrive.
            <li key={`${preview.seed}-${name}`} style={{ "--i": i } as CSSProperties}>
              <div className="roster-float">
                <TradingCard name={name} card={card} seat={i} />
              </div>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
