"use client";

// Research Home: research input, example prompts, recent runs.

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, type Run } from "@/lib/api";
import { StatusBadge, StatCard } from "@/components/ui";

const EXAMPLES = [
  "What is FastAPI and what license does it use?",
  "Research the FastAPI project on GitHub and what the official web documentation says about it",
  "How many stars does the fastapi GitHub repository have?",
  "What is Pi: the mathematical constant, the Raspberry Pi single-board computer, or the pi command-line coding agent?",
];

export default function Home() {
  const router = useRouter();
  const [question, setQuestion] = useState("");
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [historyAttempt, setHistoryAttempt] = useState(0);
  const [historyError, setHistoryError] = useState(false);

  useEffect(() => {
    let active = true;
    api.listRuns()
      .then((d) => { if (active) setRuns(d.runs); })
      .catch(() => { if (active) setHistoryError(true); });
    return () => { active = false; };
  }, [historyAttempt]);

  async function start(q: string) {
    if (q.trim().length < 3 || starting) return;
    setStarting(true);
    setError(null);
    try {
      const d = await api.startResearch(q.trim());
      router.push(`/runs/${d.run_id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setStarting(false);
    }
  }

  const running = runs?.filter((r) =>
    ["planning", "searching", "processing", "resolving", "verifying", "synthesizing"].includes(r.status)
  ) ?? [];

  return (
    <div className="flex flex-col gap-8">
      <section className="rounded-xl border border-zinc-200 bg-white p-5 sm:p-9">
        <h1 className="max-w-3xl text-balance font-serif text-4xl leading-[1.08] tracking-tight sm:text-6xl">
          Get cited answers about GitHub projects.
        </h1>
        <p className="mt-3 max-w-2xl text-[15px] leading-relaxed text-zinc-600">
          Check a license, compare libraries, or catch up on a release. Every briefing links back to the evidence.
        </p>

        <form
          className="mt-6"
          onSubmit={(e) => {
            e.preventDefault();
            void start(question);
          }}
        >
          <textarea
            value={question}
            onChange={(e) => { setQuestion(e.target.value); setError(null); }}
            aria-label="Research question"
            maxLength={2000}
            placeholder="e.g. What is FastAPI and what license does it use?"
            rows={3}
            className="w-full resize-y rounded-xl border border-zinc-300 bg-zinc-50 px-4 py-3 text-[15px] outline-none transition placeholder:text-zinc-400 focus:border-indigo-500 focus:bg-white focus:ring-2 focus:ring-indigo-100"
          />
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <button
              type="submit"
              disabled={starting || question.trim().length < 3}
              className="rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {starting ? "Starting research…" : "Start research"}
            </button>
            {error && <span role="alert" className="text-[13px] text-red-600">{error}</span>}
          </div>
          <p className="mt-3 text-xs text-zinc-500">Demo history is shared. Use public questions only.</p>
        </form>

        <div className="mt-6">
          <div className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-zinc-500">
            Example research prompts
          </div>
          <div className="flex flex-wrap gap-2">
            {EXAMPLES.map((ex) => (
              <button
                key={ex}
                type="button"
                onClick={() => { setQuestion(ex); setError(null); }}
                className="rounded-full border border-zinc-200 bg-zinc-50 px-3 py-1.5 text-[13px] text-zinc-700 transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-800"
              >
                {ex}
              </button>
            ))}
          </div>
        </div>
      </section>

      {running.length > 0 && (
        <section className="rounded-2xl border border-sky-200 bg-sky-50/60 p-5">
          <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-sky-800">
            Running now
          </h2>
          <div className="flex flex-col gap-2">
            {running.map((r) => (
              <a
                key={r.id}
                href={`/runs/${r.id}`}
                className="flex items-center justify-between gap-3 rounded-xl border border-sky-200 bg-white px-4 py-3 transition hover:border-sky-400"
              >
                <span className="truncate text-[14px] text-zinc-800">{r.question}</span>
                <StatusBadge status={r.status} size="sm" />
              </a>
            ))}
          </div>
        </section>
      )}

      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-zinc-600">
            Recent research runs
          </h2>
          {runs && (
            <span className="text-[11px] text-zinc-400">
              {runs.length} run{runs.length === 1 ? "" : "s"}
            </span>
          )}
        </div>
        {runs === null ? (
          <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-200 bg-white p-6 text-[13px] text-zinc-500">
            {historyError ? "Could not load history. The research server may be waking up." : "Loading recent research…"}
            {historyError && <button type="button" className="rounded-md border border-zinc-300 px-3 py-1.5 font-medium text-zinc-800 hover:bg-zinc-100"
              onClick={() => { setHistoryError(false); setHistoryAttempt((n) => n + 1); }}>Retry history</button>}
          </div>
        ) : runs.length === 0 ? (
          <div className="rounded-xl border border-dashed border-zinc-300 bg-white p-8 text-center text-[13px] text-zinc-500">
            No research runs yet — start your first investigation above.
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {runs.map((r) => {
              const p = r.progress ?? {};
              return (
                <a
                  key={r.id}
                  href={`/runs/${r.id}`}
                  className="flex flex-col gap-3 rounded-xl border border-zinc-200 bg-white p-4 transition hover:border-indigo-300 hover:shadow-sm"
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="line-clamp-2 text-[14px] font-medium leading-snug text-zinc-900">
                      {r.question}
                    </span>
                    <StatusBadge status={r.status} size="sm" />
                  </div>
                  <div className="grid grid-cols-4 gap-2 text-center">
                    <StatCard label="sources" value={p.sources ?? 0} />
                    <StatCard label="claims" value={p.claims ?? 0} />
                    <StatCard label="verified" value={p.verified ?? 0} accent="text-emerald-600" />
                    <StatCard label="conflicts" value={p.contradictions ?? 0} accent="text-red-500" />
                  </div>
                  <div className="text-[11px] text-zinc-400">
                    {new Date(r.created_at).toLocaleString()}
                  </div>
                </a>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}

