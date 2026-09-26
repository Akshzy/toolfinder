"use client";

// Evidence Explorer: inspect claims -> evidence -> sources, entities and
// relationships. Filters by source type, verdict and text search.

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api, type Claim, type Entity, type Source } from "@/lib/api";
import { EvidenceBlock, Section, VerdictBadge } from "@/components/ui";

type SourceFilter = "all" | "github" | "web";
type VerdictFilter = "all" | "verified" | "inference" | "uncertain" | "opinion" | "contradicted";

export default function EvidenceExplorerPage() {
  const params = useParams<{ id: string }>();
  const runId = params.id;

  const [claims, setClaims] = useState<Claim[]>([]);
  const [entities, setEntities] = useState<Entity[]>([]);
  const [sources, setSources] = useState<Source[]>([]);
  const [error, setError] = useState<string | null>(null);

  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [sourceFilter, setSourceFilter] = useState<SourceFilter>("all");
  const [verdictFilter, setVerdictFilter] = useState<VerdictFilter>("all");
  const [query, setQuery] = useState("");

  useEffect(() => {
    Promise.all([
      api.getRun(runId),
      api.getEntities(runId),
    ])
      .then(([run, ents]) => {
        setClaims(run.claims);
        setSources(run.sources);
        setEntities(ents.entities);
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [runId]);

  const filtered = useMemo(() => {
    return claims.filter((c) => {
      const sKind = (c.source_kind ?? "").toLowerCase();
      if (sourceFilter === "github" && !sKind.startsWith("github")) return false;
      if (sourceFilter === "web" && sKind !== "web_page") return false;
      if (verdictFilter !== "all" && c.verdict !== verdictFilter) return false;
      if (query && !c.text.toLowerCase().includes(query.toLowerCase())) return false;
      return true;
    });
  }, [claims, sourceFilter, verdictFilter, query]);

  function toggle(id: string) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  if (error) {
    return <div className="rounded-xl border border-red-200 bg-red-50 p-6 text-[14px] text-red-800">{error}</div>;
  }

  return (
    <div className="flex flex-col gap-5">
      <div className="rounded-2xl border border-zinc-200 bg-white p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wide text-zinc-400">Evidence explorer</div>
            <h1 className="mt-1 text-xl font-semibold tracking-tight">Claims, evidence & sources</h1>
          </div>
          <Link href={`/runs/${runId}`} className="text-[13px] text-indigo-600 hover:underline">← run details</Link>
        </div>

        {/* filters */}
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter claims by text…"
            className="w-56 rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-[13px] outline-none focus:border-indigo-500"
          />
          <div className="flex overflow-hidden rounded-lg border border-zinc-300">
            {(["all", "github", "web"] as SourceFilter[]).map((f) => (
              <button key={f} onClick={() => setSourceFilter(f)}
                      className={`px-3 py-1.5 text-[12px] transition ${
                        sourceFilter === f ? "bg-indigo-600 text-white" : "bg-white text-zinc-600 hover:bg-zinc-50"
                      }`}>
                {f === "all" ? "All sources" : f === "github" ? "GitHub" : "Web"}
              </button>
            ))}
          </div>
          <select value={verdictFilter} onChange={(e) => setVerdictFilter(e.target.value as VerdictFilter)}
                  className="rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-[13px] outline-none focus:border-indigo-500">
            <option value="all">All verdicts</option>
            <option value="verified">Verified</option>
            <option value="inference">Inference</option>
            <option value="uncertain">Uncertain</option>
            <option value="opinion">Opinion</option>
            <option value="contradicted">Contradicted</option>
          </select>
          <span className="text-[12px] text-zinc-500">
            {filtered.length} of {claims.length} claims
          </span>
        </div>
      </div>

      {/* claims with evidence */}
      <Section title={`Claims (${filtered.length})`}>
        {filtered.length === 0 ? (
          <div className="text-[13px] text-zinc-500">No claims match the filters.</div>
        ) : (
          <div className="flex flex-col gap-2">
            {filtered.map((c) => {
              const isOpen = expanded.has(c.id);
              const support = c.supporting_evidence?.length ?? 0;
              const conflicts = c.contradicting_evidence?.length ?? 0;
              return (
                <div key={c.id} className="rounded-xl border border-zinc-200 bg-white">
                  <button onClick={() => toggle(c.id)}
                          className="w-full px-4 py-3 text-left">
                    <div className="flex items-start justify-between gap-3">
                      <span className="text-[13px] leading-relaxed text-zinc-800">{c.text}</span>
                      <div className="flex shrink-0 items-center gap-2">
                        {c.verdict && <VerdictBadge verdict={c.verdict} />}
                        <span className="text-[11px] text-zinc-400">{isOpen ? "▲" : "▼"}</span>
                      </div>
                    </div>
                    <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px] text-zinc-400">
                      {c.source_title && <span>from: {c.source_title}</span>}
                      {support > 0 && <span className="text-emerald-600">{support} supporting evidence</span>}
                      {conflicts > 0 && <span className="text-red-500">{conflicts} conflicting</span>}
                      {c.confidence != null && <span>{Math.round(c.confidence * 100)}%</span>}
                    </div>
                  </button>
                  {isOpen && (
                    <div className="border-t border-zinc-100 px-4 py-3">
                      {c.quote && (
                        <div className="mb-3">
                          <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-zinc-400">
                            Claim provenance (exact quote from source)
                          </div>
                          <EvidenceBlock evidence={{
                            evidence_id: undefined,
                            quote: c.quote,
                            kind: "support",
                            source_id: c.source_id ?? null,
                            source_title: c.source_title ?? null,
                            source_url: c.source_url ?? null,
                            source_kind: c.source_kind ?? null,
                          }} />
                        </div>
                      )}
                      {c.rationale && (
                        <div className="mb-3 text-[12px] leading-relaxed text-zinc-600">
                          <span className="font-semibold">Verification: </span>{c.rationale}
                        </div>
                      )}
                      <div className="flex flex-wrap gap-2 text-[12px]">
                        {c.source_id && (
                          <Link href={`/sources/${c.source_id}`}
                                className="rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-indigo-700 transition hover:border-indigo-400">
                            Inspect source →
                          </Link>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </Section>

      {/* entities */}
      <Section title={`Entities (${entities.length}) — ambiguous entities are flagged, never merged`}>
        <div className="flex flex-wrap gap-2">
          {entities.slice(0, 40).map((e) => (
            <span key={e.id}
                  title={e.ambiguity_note ?? `${e.mention_count} mention(s)${e.type ? ` · ${e.type}` : ""}`}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12px] ${
                    e.ambiguous ? "border-amber-300 bg-amber-50 text-amber-800" : "border-zinc-200 bg-white text-zinc-700"
                  }`}>
              {e.ambiguous && <span>⚠️</span>}
              {e.canonical_name}
              <span className="text-[10px] text-zinc-400">{e.mention_count}</span>
            </span>
          ))}
          {entities.length > 40 && <span className="text-[13px] text-zinc-500">+ {entities.length - 40} more</span>}
        </div>
        {entities.some((e) => e.ambiguous) && (
          <div className="mt-3 flex flex-col gap-1.5">
            {entities.filter((e) => e.ambiguous).slice(0, 5).map((e) => (
              <div key={e.id} className="rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-[12px] text-amber-900">
                <span className="font-semibold">{e.canonical_name}: </span>{e.ambiguity_note}
              </div>
            ))}
          </div>
        )}
      </Section>

      {/* sources overview */}
      <Section title={`Sources (${sources.length})`}>
        <div className="grid gap-2 sm:grid-cols-2">
          {sources.slice(0, 20).map((s) => (
            <Link key={s.id} href={`/sources/${s.id}`}
                  className="rounded-xl border border-zinc-200 bg-white px-4 py-2.5 transition hover:border-indigo-300">
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-[13px] text-zinc-800">{s.title ?? s.url}</span>
                <span className="shrink-0 rounded-full bg-zinc-100 px-2 py-0.5 text-[10px] uppercase text-zinc-500">
                  {s.kind}
                </span>
              </div>
            </Link>
          ))}
        </div>
      </Section>
    </div>
  );
}
