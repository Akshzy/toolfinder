"use client";

// Source Viewer: source metadata, URL, extracted passages, provenance and
// relationship to claims.

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";
import { ReliabilityBar, Section, VerdictBadge } from "@/components/ui";

interface SourceDetail {
  source: {
    id: string; run_id: string; kind: string; url: string | null; title: string | null;
    metadata: Record<string, unknown>; reliability: number; fetched_at: string | null;
  };
  documents: { id: string; content: string; metadata: Record<string, unknown> }[];
  claims: { id: string; text: string; kind: string; quote: string | null;
            verdict: string | null; confidence: number | null }[];
  evidence: { id: string; kind: string; quote: string; claim_id: string | null;
              claim_text: string | null }[];
}

const KIND_ICONS: Record<string, string> = {
  github_repo: "📦", github_readme: "📄", github_file: "📄",
  github_issue: "🐛", github_release: "🏷️", github_commit: "⌨️", web_page: "🌐",
};

export default function SourceViewerPage() {
  const params = useParams<{ id: string }>();
  const sourceId = params.id;
  const [data, setData] = useState<SourceDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.getSource(sourceId)
      .then(setData)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [sourceId]);

  if (error) {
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
    return <div className="p-10 text-center text-[14px] text-zinc-500">Loading source…</div>;
  }

  const s = data.source;
  const meta = s.metadata ?? {};

  return (
    <div className="flex flex-col gap-5">
      <div className="rounded-2xl border border-zinc-200 bg-white p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="text-[11px] font-semibold uppercase tracking-wide text-zinc-400">
              Source · {s.kind}
            </div>
            <h1 className="mt-1 flex items-center gap-2 text-xl font-semibold tracking-tight">
              <span>{KIND_ICONS[s.kind] ?? "🔗"}</span>
              <span className="min-w-0">{s.title ?? s.url}</span>
            </h1>
            {s.url && (
              <a href={s.url} target="_blank" rel="noreferrer"
                 className="mt-1.5 block truncate text-[13px] text-indigo-600 hover:underline">
                {s.url} ↗
              </a>
            )}
          </div>
          <div className="flex flex-col items-end gap-2">
            <ReliabilityBar value={Number(s.reliability)} />
            <Link href={`/runs/${s.run_id}`} className="text-[13px] text-indigo-600 hover:underline">
              ← research run
            </Link>
          </div>
        </div>

        {/* metadata */}
        <div className="mt-4 grid gap-2 sm:grid-cols-2">
          {Object.entries(meta)
            .filter(([k, v]) => k !== "structure" && v != null && String(v) !== "")
            .slice(0, 12)
            .map(([k, v]) => (
              <div key={k} className="rounded-lg bg-zinc-50 px-3 py-2">
                <div className="text-[10px] font-semibold uppercase tracking-wide text-zinc-400">{k}</div>
                <div className="mt-0.5 truncate text-[13px] text-zinc-800">
                  {Array.isArray(v) ? v.join(", ") : String(v)}
                </div>
              </div>
            ))}
        </div>
        <div className="mt-3 text-[11px] text-zinc-400">
          fetched {s.fetched_at ? new Date(s.fetched_at).toLocaleString() : "—"} ·
          {" "}{data.documents.length} document(s) extracted
        </div>
      </div>

      {/* extracted passages */}
      {data.documents.map((doc) => (
        <Section key={doc.id} title={`Extracted content${doc.metadata?.section ? ` · ${String(doc.metadata.section)}` : ""}`}>
          <div className="max-h-96 overflow-auto rounded-xl border border-zinc-200 bg-white p-4">
            <pre className="whitespace-pre-wrap break-words font-mono text-[12px] leading-relaxed text-zinc-700">
              {doc.content}
            </pre>
          </div>
        </Section>
      ))}

      {/* claims from this source */}
      {data.claims.length > 0 && (
        <Section title={`Claims from this source (${data.claims.length})`}>
          <div className="flex flex-col gap-2">
            {data.claims.slice(0, 12).map((c) => (
              <div key={c.id} className="rounded-xl border border-zinc-200 bg-white px-4 py-3">
                <div className="flex items-start justify-between gap-2">
                  <span className="text-[13px] leading-relaxed text-zinc-800">{c.text}</span>
                  {c.verdict && <VerdictBadge verdict={c.verdict} />}
                </div>
              </div>
            ))}
          </div>
        </Section>
      )}

      {/* evidence linking this source to claims */}
      {data.evidence.length > 0 && (
        <Section title={`Evidence linking to claims (${data.evidence.length})`}>
          <div className="flex flex-col gap-2">
            {data.evidence.slice(0, 12).map((e) => (
              <div key={e.id} className={`rounded-xl border-l-4 px-4 py-3 ${
                e.kind === "refute" ? "border-red-400 bg-red-50/50" : "border-indigo-300 bg-white"
              }`}>
                <p className="font-mono text-[12px] leading-relaxed text-zinc-700">{e.quote}</p>
                {e.claim_text && (
                  <p className="mt-1.5 text-[12px] text-zinc-500">
                    supports claim: <span className="text-zinc-700">{e.claim_text.slice(0, 160)}</span>
                  </p>
                )}
              </div>
            ))}
          </div>
        </Section>
      )}
    </div>
  );
}
