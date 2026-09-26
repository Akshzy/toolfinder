"use client";

// Active Research: goal, plan, task status, discovered sources/entities/
// claims, verification progress, and follow-up questions. Polls while the
// run is in flight.

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api, type RunDetail } from "@/lib/api";
import {
  Section, StatCard, StatusBadge, TaskStatusBadge, SourceChip, ReliabilityBar,
} from "@/components/ui";

const ACTIVE = ["planning", "searching", "processing", "resolving", "verifying", "synthesizing"];

export default function RunPage() {
  const params = useParams<{ id: string }>();
  const runId = params.id;

  const [data, setData] = useState<RunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [followup, setFollowup] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const d = await api.getRun(runId);
      setData(d);
      setError(null);
      return d;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return null;
    }
  }, [runId]);

  useEffect(() => {
    // initial load (deferred to a task so setState is not called directly
    // within the effect)
    const t = setTimeout(() => { void load(); }, 0);
    return () => clearTimeout(t);
  }, [load]);

  useEffect(() => {
    if (!data || !ACTIVE.includes(data.run.status)) return;
    const timer = setInterval(() => void load(), 2000);
    return () => clearInterval(timer);
  }, [data, load]);

  async function doResume() {
    setBusy(true);
    try {
      await api.resume(runId);
      await load();
    } finally {
      setBusy(false);
    }
  }

  async function doRetry(taskId: string) {
    setBusy(true);
    try {
      await api.retryTask(runId, taskId);
      await load();
    } finally {
      setBusy(false);
    }
  }

  async function doFollowup() {
    if (!followup.trim()) return;
    setBusy(true);
    try {
      await api.followup(runId, followup.trim());
      setFollowup("");
      await load();
    } finally {
      setBusy(false);
    }
  }

  if (error && !data) {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 p-6 text-[14px] text-red-800">
        {error}
        <div className="mt-2">
          <Link href="/" className="text-indigo-600 underline">← back to research home</Link>
        </div>
      </div>
    );
  }
  if (!data) {
    return <div className="p-10 text-center text-[14px] text-zinc-500">Loading research run…</div>;
  }

  const run = data.run;
  const p = run.progress ?? {};
  const canResume = run.status === "partial" || run.status === "failed";
  const followups = p.followups ?? [];

  return (
    <div className="flex flex-col gap-5">
      {/* header */}
      <div className="rounded-2xl border border-zinc-200 bg-white p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="text-[11px] font-semibold uppercase tracking-wide text-zinc-400">
              Research run · {run.id.slice(0, 8)}
            </div>
            <h1 className="mt-1 text-xl font-semibold leading-snug tracking-tight sm:text-2xl">
              {run.question}
            </h1>
            {run.goal && (
              <p className="mt-2 max-w-3xl text-[13px] leading-relaxed text-zinc-600">{run.goal}</p>
            )}
          </div>
          <StatusBadge status={run.status} />
        </div>

        {run.error && (
          <div className={`mt-4 rounded-lg border px-3 py-2 text-[13px] ${
            run.status === "partial"
              ? "border-orange-200 bg-orange-50 text-orange-800"
              : "border-red-200 bg-red-50 text-red-800"
          }`}>
            {run.error}
          </div>
        )}

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <Link href={`/runs/${runId}/briefing`}
                className="rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-1.5 text-[13px] transition hover:border-indigo-300 hover:bg-indigo-50">
            📋 Final briefing
          </Link>
          <Link href={`/runs/${runId}/evidence`}
                className="rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-1.5 text-[13px] transition hover:border-indigo-300 hover:bg-indigo-50">
            🔎 Evidence explorer
          </Link>
          <Link href={`/runs/${runId}/graph`}
                className="rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-1.5 text-[13px] transition hover:border-indigo-300 hover:bg-indigo-50">
            🕸️ Research graph
          </Link>
          <Link href={`/runs/${runId}/timeline`}
                className="rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-1.5 text-[13px] transition hover:border-indigo-300 hover:bg-indigo-50">
            ⏱️ Timeline
          </Link>
          {canResume && (
            <button onClick={() => void doResume()} disabled={busy}
                    className="rounded-lg bg-indigo-600 px-3 py-1.5 text-[13px] font-semibold text-white transition hover:bg-indigo-700 disabled:opacity-50">
              ▶ Resume research
            </button>
          )}
        </div>
      </div>

      {/* stats */}
      <div className="grid grid-cols-3 gap-3 sm:grid-cols-6">
        <StatCard label="sources" value={p.sources ?? 0} />
        <StatCard label="documents" value={p.documents ?? 0} />
        <StatCard label="entities" value={p.entities ?? 0} />
        <StatCard label="claims" value={p.claims ?? 0} />
        <StatCard label="verified" value={p.verified ?? 0} accent="text-emerald-600" />
        <StatCard label="conflicts" value={p.contradictions ?? 0} accent="text-red-500" />
      </div>

      {/* plan & tasks */}
      <Section title={`Plan & tasks (${p.tasks_done ?? 0}/${p.tasks_total ?? data.tasks.length} done)`}>
        <div className="flex flex-col gap-2">
          {data.tasks.map((t) => (
            <div key={t.id}
                 className="rounded-xl border border-zinc-200 bg-white px-4 py-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex min-w-0 items-center gap-2">
                  <TaskStatusBadge status={t.status} />
                  <span className="truncate text-[14px] font-medium text-zinc-900">{t.title}</span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-zinc-500">
                    {t.kind}
                  </span>
                  {t.status === "failed" && (
                    <button onClick={() => void doRetry(t.id)} disabled={busy}
                            className="rounded-full bg-red-600 px-2.5 py-0.5 text-[11px] font-semibold text-white transition hover:bg-red-700 disabled:opacity-50">
                      ↻ Retry
                    </button>
                  )}
                </div>
              </div>
              {t.error && (
                <div className="mt-2 rounded-md bg-red-50 px-2.5 py-1.5 font-mono text-[11px] leading-relaxed text-red-700">
                  {t.error}
                </div>
              )}
              {t.attempts > 1 && (
                <div className="mt-1 text-[11px] text-amber-600">
                  attempts: {t.attempts}/{t.max_attempts}
                </div>
              )}
              {t.kind === "web_fetch" && typeof (t.result as { char_count?: number })?.char_count === "number" && (
                <div className="mt-1 text-[11px] text-zinc-500">
                  {(t.result as { char_count?: number }).char_count} characters extracted
                </div>
              )}
            </div>
          ))}
        </div>
      </Section>

      {/* sources */}
      <Section title={`Sources discovered (${data.sources.length})`}>
        {data.sources.length === 0 ? (
          <div className="text-[13px] text-zinc-500">No sources collected yet.</div>
        ) : (
          <div className="grid gap-2 sm:grid-cols-2">
            {data.sources.slice(0, 12).map((s) => (
              <div key={s.id} className="rounded-xl border border-zinc-200 bg-white px-4 py-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <SourceChip id={s.id} title={s.title} kind={s.kind} />
                    {s.url && (
                      <div className="mt-1 truncate text-[11px] text-zinc-400">{s.url}</div>
                    )}
                  </div>
                  <ReliabilityBar value={Number(s.reliability)} />
                </div>
              </div>
            ))}
            {data.sources.length > 12 && (
              <div className="text-[13px] text-zinc-500">
                + {data.sources.length - 12} more — see the evidence explorer
              </div>
            )}
          </div>
        )}
      </Section>

      {/* entities */}
      <Section title={`Entities discovered (${data.entities.length})`}>
        {data.entities.length === 0 ? (
          <div className="text-[13px] text-zinc-500">No entities resolved yet.</div>
        ) : (
          <div className="flex flex-wrap gap-2">
            {data.entities.slice(0, 24).map((e) => (
              <span key={e.id}
                    title={e.ambiguity_note ?? `${e.mention_count} mention(s)${e.type ? ` · ${e.type}` : ""}`}
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12px] ${
                      e.ambiguous
                        ? "border-amber-300 bg-amber-50 text-amber-800"
                        : "border-zinc-200 bg-white text-zinc-700"
                    }`}>
                {e.ambiguous && <span title="ambiguous — not merged">⚠️</span>}
                {e.canonical_name}
                <span className="text-[10px] text-zinc-400">{e.mention_count}</span>
              </span>
            ))}
            {data.entities.length > 24 && (
              <span className="text-[13px] text-zinc-500">+ {data.entities.length - 24} more</span>
            )}
          </div>
        )}
      </Section>

      {/* claims preview */}
      <Section title={`Claims extracted (${data.claims.length})`}>
        {data.claims.length === 0 ? (
          <div className="text-[13px] text-zinc-500">No claims extracted yet.</div>
        ) : (
          <div className="flex flex-col gap-2">
            {data.claims.slice(0, 6).map((c) => (
              <div key={c.id} className="rounded-xl border border-zinc-200 bg-white px-4 py-3">
                <div className="flex items-start justify-between gap-2">
                  <span className="text-[13px] leading-relaxed text-zinc-800">{c.text}</span>
                  {c.verdict && (
                    <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                      c.verdict === "verified" ? "border-emerald-300 bg-emerald-50 text-emerald-700"
                      : c.verdict === "contradicted" ? "border-red-300 bg-red-50 text-red-700"
                      : "border-zinc-300 bg-zinc-50 text-zinc-600"
                    }`}>
                      {c.verdict}
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </Section>

      {/* follow-up */}
      <Section title="Continue this research">
        {followups.length > 0 && (
          <div className="mb-3 text-[12px] text-zinc-500">
            Follow-ups asked: {followups.map((f, i) => (
              <span key={i} className="mr-2 rounded-full bg-zinc-100 px-2 py-0.5 text-[11px] text-zinc-600">{f}</span>
            ))}
          </div>
        )}
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            value={followup}
            onChange={(e) => setFollowup(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") void doFollowup(); }}
            placeholder="Ask a follow-up question — existing evidence is reused where relevant"
            className="flex-1 rounded-xl border border-zinc-300 bg-white px-4 py-2.5 text-[14px] outline-none transition placeholder:text-zinc-400 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
          />
          <button onClick={() => void doFollowup()} disabled={busy || !followup.trim()}
                  className="rounded-xl bg-indigo-600 px-4 py-2.5 text-[13px] font-semibold text-white transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50">
            Ask follow-up
          </button>
        </div>
      </Section>
    </div>
  );
}
