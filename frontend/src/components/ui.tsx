"use client";

// Shared UI components: status badges, source chips, evidence blocks.

import Link from "next/link";
import type { EvidenceCard, RunStatus } from "@/lib/api";

const STATUS_STYLES: Record<RunStatus, string> = {
  planning: "bg-violet-100 text-violet-800 border-violet-300",
  searching: "bg-sky-100 text-sky-800 border-sky-300",
  processing: "bg-blue-100 text-blue-800 border-blue-300",
  resolving: "bg-indigo-100 text-indigo-800 border-indigo-300",
  verifying: "bg-amber-100 text-amber-800 border-amber-300",
  synthesizing: "bg-purple-100 text-purple-800 border-purple-300",
  completed: "bg-emerald-100 text-emerald-800 border-emerald-300",
  partial: "bg-orange-100 text-orange-800 border-orange-300",
  failed: "bg-red-100 text-red-800 border-red-300",
};

const STATUS_LABELS: Record<RunStatus, string> = {
  planning: "Planning",
  searching: "Searching sources",
  processing: "Processing evidence",
  resolving: "Resolving entities",
  verifying: "Verifying claims",
  synthesizing: "Synthesizing briefing",
  completed: "Completed",
  partial: "Partially failed",
  failed: "Failed",
};

const STATUS_ACTIVE: RunStatus[] = [
  "planning", "searching", "processing", "resolving", "verifying", "synthesizing",
];

export function StatusBadge({ status, size = "md" }: { status: RunStatus | string; size?: "sm" | "md" }) {
  const style = STATUS_STYLES[status as RunStatus] ?? "bg-zinc-100 text-zinc-700 border-zinc-300";
  const label = STATUS_LABELS[status as RunStatus] ?? String(status);
  const active = STATUS_ACTIVE.includes(status as RunStatus);
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border font-medium ${style} ${
        size === "sm" ? "px-2 py-0.5 text-[11px]" : "px-2.5 py-1 text-xs"
      }`}
    >
      {active && (
        <span className="relative flex h-2 w-2">
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-current opacity-60" />
          <span className="relative inline-flex h-2 w-2 rounded-full bg-current" />
        </span>
      )}
      {label}
    </span>
  );
}

export function TaskStatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    pending: "bg-zinc-100 text-zinc-600 border-zinc-300",
    running: "bg-sky-100 text-sky-700 border-sky-300",
    completed: "bg-emerald-100 text-emerald-700 border-emerald-300",
    failed: "bg-red-100 text-red-700 border-red-300",
    skipped: "bg-zinc-100 text-zinc-400 border-zinc-200",
  };
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${styles[status] ?? styles.pending}`}>
      {status}
    </span>
  );
}

const VERDICT_STYLES: Record<string, string> = {
  verified: "bg-emerald-50 text-emerald-800 border-emerald-300",
  inference: "bg-sky-50 text-sky-800 border-sky-300",
  opinion: "bg-zinc-50 text-zinc-700 border-zinc-300",
  uncertain: "bg-amber-50 text-amber-800 border-amber-300",
  unsupported: "bg-zinc-50 text-zinc-500 border-zinc-200",
  contradicted: "bg-red-50 text-red-800 border-red-300",
};

export function VerdictBadge({ verdict }: { verdict: string }) {
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${VERDICT_STYLES[verdict] ?? VERDICT_STYLES.unsupported}`}>
      {verdict}
    </span>
  );
}

const KIND_ICONS: Record<string, string> = {
  github_repo: "📦", github_readme: "📄", github_file: "📄",
  github_issue: "🐛", github_release: "🏷️", github_commit: " commit",
  web_page: "🌐", web_search: "🔍", github_search: "🔍",
};

export function SourceChip({ id, title, kind }: { id: string; title?: string | null; kind?: string | null }) {
  return (
    <Link
      href={`/sources/${id}`}
      className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] text-zinc-700 transition hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-800"
      title={title ?? undefined}
    >
      <span>{KIND_ICONS[kind ?? ""] ?? "🔗"}</span>
      <span className="truncate">{title ?? id.slice(0, 8)}</span>
    </Link>
  );
}

export function EvidenceBlock({ evidence }: { evidence: EvidenceCard }) {
  const isRefute = evidence.kind === "refute";
  return (
    <div
      className={`rounded-lg border-l-4 bg-white px-3 py-2 text-[13px] leading-relaxed ${
        isRefute ? "border-red-400 bg-red-50/50" : "border-indigo-300"
      }`}
    >
      <p className="font-mono text-zinc-800">{evidence.quote}</p>
      <div className="mt-1.5 flex flex-wrap items-center gap-2">
        {isRefute && (
          <span className="rounded-full bg-red-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-red-700">
            conflicting
          </span>
        )}
        {evidence.source_id ? (
          <SourceChip id={evidence.source_id} title={evidence.source_title} kind={evidence.source_kind} />
        ) : evidence.source_url ? (
          <a href={evidence.source_url} target="_blank" rel="noreferrer" className="truncate text-[11px] text-indigo-600 hover:underline">
            {evidence.source_url}
          </a>
        ) : null}
      </div>
    </div>
  );
}

export function StatCard({ label, value, accent }: { label: string; value: number | string; accent?: string }) {
  return (
    <div className="rounded-xl border border-zinc-200 bg-white px-4 py-3">
      <div className={`text-xl font-semibold ${accent ?? "text-zinc-900"}`}>{value}</div>
      <div className="text-[11px] uppercase tracking-wide text-zinc-500">{label}</div>
    </div>
  );
}

export function Section({ title, children, actions }: { title: string; children: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-zinc-200 bg-zinc-50/60 p-4 sm:p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-zinc-600">{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}

export function ReliabilityBar({ value }: { value: number }) {
  const pct = Math.round(value * 100);
  const color = pct >= 80 ? "bg-emerald-500" : pct >= 60 ? "bg-sky-500" : "bg-amber-500";
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 w-16 overflow-hidden rounded-full bg-zinc-200">
        <div className={`h-full rounded-full ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-[11px] text-zinc-500">{pct}%</span>
    </div>
  );
}
