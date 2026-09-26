"use client";

// Research Timeline: chronological execution history (flight recorder) —
// state transitions, tool calls, research events, retries, errors.

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api, type TimelineEvent } from "@/lib/api";
import { Section } from "@/components/ui";

const KIND_STYLES: Record<string, { bg: string; label: string }> = {
  planning: { bg: "bg-violet-100 text-violet-800", label: "planning" },
  tool_call: { bg: "bg-sky-100 text-sky-800", label: "tool call" },
  research: { bg: "bg-blue-100 text-blue-800", label: "research" },
  state_transition: { bg: "bg-zinc-200 text-zinc-700", label: "state" },
  verification: { bg: "bg-amber-100 text-amber-800", label: "verification" },
  synthesis: { bg: "bg-purple-100 text-purple-800", label: "synthesis" },
  retry: { bg: "bg-orange-100 text-orange-800", label: "retry" },
  error: { bg: "bg-red-100 text-red-800", label: "error" },
};

export default function TimelinePage() {
  const params = useParams<{ id: string }>();
  const runId = params.id;
  const [events, setEvents] = useState<TimelineEvent[] | null>(null);
  const [filter, setFilter] = useState<string>("all");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.getTimeline(runId)
      .then((d) => setEvents(d.events))
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [runId]);

  if (error) {
    return <div className="rounded-xl border border-red-200 bg-red-50 p-6 text-[14px] text-red-800">{error}</div>;
  }

  const kinds = events ? Array.from(new Set(events.map((e) => e.kind))) : [];
  const filtered = events?.filter((e) => filter === "all" || e.kind === filter) ?? [];

  return (
    <div className="flex flex-col gap-5">
      <div className="rounded-2xl border border-zinc-200 bg-white p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wide text-zinc-400">Research timeline</div>
            <h1 className="mt-1 text-xl font-semibold tracking-tight">Execution history</h1>
          </div>
          <Link href={`/runs/${runId}`} className="text-[13px] text-indigo-600 hover:underline">← run details</Link>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <button onClick={() => setFilter("all")}
                  className={`rounded-full px-3 py-1 text-[12px] transition ${
                    filter === "all" ? "bg-indigo-600 text-white" : "bg-zinc-100 text-zinc-600 hover:bg-zinc-200"
                  }`}>
            All ({events?.length ?? 0})
          </button>
          {kinds.map((k) => (
            <button key={k} onClick={() => setFilter(k)}
                    className={`rounded-full px-3 py-1 text-[12px] transition ${
                      filter === k ? "bg-indigo-600 text-white" : "bg-zinc-100 text-zinc-600 hover:bg-zinc-200"
                    }`}>
              {KIND_STYLES[k]?.label ?? k} ({events?.filter((e) => e.kind === k).length})
            </button>
          ))}
        </div>
      </div>

      <Section title={`Chronological events (${filtered.length})`}>
        {filtered.length === 0 ? (
          <div className="text-[13px] text-zinc-500">No events recorded.</div>
        ) : (
          <div className="relative flex flex-col gap-0 pl-4">
            <div className="absolute bottom-2 left-[7px] top-2 w-px bg-zinc-200" />
            {filtered.map((e) => {
              const meta = KIND_STYLES[e.kind] ?? { bg: "bg-zinc-100 text-zinc-600", label: e.kind };
              return (
                <div key={e.id} className="relative py-2 pl-6">
                  <span className="absolute left-[3px] top-[15px] h-2.5 w-2.5 rounded-full border-2 border-white bg-indigo-400 ring-1 ring-indigo-200" />
                  <div className="rounded-xl border border-zinc-200 bg-white px-4 py-2.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${meta.bg}`}>
                        {meta.label}
                      </span>
                      {e.task_title && (
                        <span className="text-[11px] text-zinc-400">{e.task_kind}: {e.task_title}</span>
                      )}
                      {e.latency_ms != null && (
                        <span className="text-[11px] text-zinc-400">{e.latency_ms} ms</span>
                      )}
                      <span className="ml-auto text-[11px] text-zinc-400">
                        {new Date(e.created_at).toLocaleTimeString()}
                      </span>
                    </div>
                    <p className={`mt-1.5 text-[13px] leading-relaxed ${
                      e.kind === "error" ? "text-red-700" : "text-zinc-700"
                    }`}>
                      {e.message}
                    </p>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Section>
    </div>
  );
}
