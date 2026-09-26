"use client";

// Research Graph: interactive layered visualization of
// Entity → Claim → Evidence → Source relationships.
// Click a node to inspect it. Simplifies on small screens (horizontal scroll).

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api, type GraphEdge, type GraphNode } from "@/lib/api";

const LAYERS: GraphNode["type"][] = ["entity", "claim", "evidence", "document", "source"];

const LAYER_META: Record<string, { label: string; color: string; fill: string }> = {
  entity: { label: "Entity", color: "#7c3aed", fill: "#f3e8ff" },
  claim: { label: "Claim", color: "#1d4ed8", fill: "#dbeafe" },
  evidence: { label: "Evidence", color: "#0e7490", fill: "#cffafe" },
  document: { label: "Document", color: "#64748b", fill: "#f1f5f9" },
  source: { label: "Source", color: "#059669", fill: "#d1fae5" },
};

const NODE_W = 168;
const NODE_H = 46;
const GAP_X = 90;
const GAP_Y = 14;

interface Positioned {
  node: GraphNode;
  x: number;
  y: number;
  layer: number;
  index: number;
}

export default function GraphPage() {
  const params = useParams<{ id: string }>();
  const runId = params.id;

  const [nodes, setNodes] = useState<GraphNode[]>([]);
  const [edges, setEdges] = useState<GraphEdge[]>([]);
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.getGraph(runId)
      .then((g) => {
        setNodes(g.nodes);
        setEdges(g.edges);
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [runId]);

  const layout = useMemo(() => {
    // layered deterministic layout: layers left→right, nodes top→bottom
    const byLayer = new Map<string, GraphNode[]>();
    for (const layer of LAYERS) byLayer.set(layer, []);
    for (const n of nodes) {
      byLayer.get(n.type)?.push(n);
    }
    const positions = new Map<string, Positioned>();
    const layerCounts = LAYERS.map((l) => byLayer.get(l)!.length);
    const maxPerLayer = Math.max(...layerCounts, 1);
    LAYERS.forEach((layer, li) => {
      const items = byLayer.get(layer)!;
      items.forEach((node, i) => {
        positions.set(node.id, {
          node,
          layer: li,
          index: i,
          x: li * (NODE_W + GAP_X),
          y: i * (NODE_H + GAP_Y),
        });
      });
    });
    const width = (LAYERS.length - 1) * (NODE_W + GAP_X) + NODE_W;
    const height = maxPerLayer * (NODE_H + GAP_Y) + 60;
    return { positions, width, height };
  }, [nodes]);

  const connectedToSelected = useMemo(() => {
    if (!selected) return null;
    const ids = new Set<string>();
    for (const e of edges) {
      if (e.source === selected.id) ids.add(e.target);
      if (e.target === selected.id) ids.add(e.source);
    }
    return ids;
  }, [selected, edges]);

  if (error) {
    return <div className="rounded-xl border border-red-200 bg-red-50 p-6 text-[14px] text-red-800">{error}</div>;
  }

  return (
    <div className="flex flex-col gap-5">
      <div className="rounded-2xl border border-zinc-200 bg-white p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wide text-zinc-400">Research graph</div>
            <h1 className="mt-1 text-xl font-semibold tracking-tight">Entity → Claim → Evidence → Source</h1>
          </div>
          <Link href={`/runs/${runId}`} className="text-[13px] text-indigo-600 hover:underline">← run details</Link>
        </div>
        <div className="mt-3 flex flex-wrap gap-3">
          {LAYERS.map((l) => (
            <span key={l} className="inline-flex items-center gap-1.5 text-[12px] text-zinc-600">
              <span className="h-3 w-3 rounded" style={{ background: LAYER_META[l].fill, border: `1.5px solid ${LAYER_META[l].color}` }} />
              {LAYER_META[l].label} ({nodes.filter((n) => n.type === l).length})
            </span>
          ))}
        </div>
      </div>

      {nodes.length === 0 ? (
        <div className="rounded-xl border border-dashed border-zinc-300 bg-white p-10 text-center text-[13px] text-zinc-500">
          The graph is built from the relationships of this run once evidence is collected.
        </div>
      ) : (
        <div className="overflow-auto rounded-2xl border border-zinc-200 bg-white p-4">
          <svg width={layout.width} height={layout.height} className="min-w-full">
            {/* edges */}
            {edges.map((e) => {
              const a = layout.positions.get(e.source);
              const b = layout.positions.get(e.target);
              if (!a || !b) return null;
              const x1 = a.x + NODE_W, y1 = a.y + NODE_H / 2;
              const x2 = b.x, y2 = b.y + NODE_H / 2;
              const dim = selected && connectedToSelected &&
                !(e.source === selected.id || e.target === selected.id ||
                  (connectedToSelected.has(e.source) && connectedToSelected.has(e.target)));
              const highlight = selected && (e.source === selected.id || e.target === selected.id);
              return (
                <path key={e.id}
                      d={`M ${x1} ${y1} C ${x1 + GAP_X / 2} ${y1}, ${x2 - GAP_X / 2} ${y2}, ${x2} ${y2}`}
                      fill="none"
                      stroke={highlight ? "#4f46e5" : "#cbd5e1"}
                      strokeWidth={highlight ? 2 : 1}
                      opacity={dim ? 0.25 : 1} />
              );
            })}
            {/* nodes */}
            {[...layout.positions.values()].map(({ node, x, y }) => {
              const meta = LAYER_META[node.type];
              const isSel = selected?.id === node.id;
              const dim = selected && connectedToSelected && !isSel && !connectedToSelected.has(node.id);
              const label = node.label ?? node.id.slice(0, 8);
              return (
                <g key={node.id} transform={`translate(${x}, ${y})`}
                   onClick={() => setSelected(isSel ? null : node)}
                   className="cursor-pointer"
                   opacity={dim ? 0.3 : 1}>
                  <rect width={NODE_W} height={NODE_H} rx={8}
                        fill={isSel ? "#eef2ff" : meta.fill}
                        stroke={isSel ? "#4f46e5" : meta.color}
                        strokeWidth={isSel ? 2 : 1.2} />
                  <text x={10} y={17} fontSize={9} fill={meta.color} fontWeight={700}
                        style={{ textTransform: "uppercase", letterSpacing: "0.05em" }}>
                    {meta.label}{node.ambiguous ? " ⚠" : ""}
                  </text>
                  <text x={10} y={32} fontSize={10.5} fill="#334155">
                    {label.length > 26 ? label.slice(0, 26) + "…" : label}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
      )}

      {/* selected node details */}
      {selected && (
        <div className="rounded-2xl border border-indigo-200 bg-indigo-50/60 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="text-[11px] font-semibold uppercase tracking-wide text-indigo-700">
                {LAYER_META[selected.type].label}
                {selected.ambiguous && " · ambiguous (not merged)"}
              </div>
              <div className="mt-1 text-[15px] font-medium text-zinc-900">{selected.label}</div>
            </div>
            <div className="flex items-center gap-2">
              {selected.type === "source" && (
                <>
                  {selected.url && (
                    <a href={selected.url} target="_blank" rel="noreferrer"
                       className="rounded-lg bg-indigo-600 px-3 py-1.5 text-[12px] font-semibold text-white hover:bg-indigo-700">
                      open ↗
                    </a>
                  )}
                  <Link href={`/sources/${selected.id}`}
                        className="rounded-lg border border-indigo-300 bg-white px-3 py-1.5 text-[12px] text-indigo-700 hover:border-indigo-500">
                    inspect source
                  </Link>
                </>
              )}
            </div>
          </div>
          {selected.ambiguity_note && (
            <p className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-[12px] text-amber-900">
              ⚠️ {selected.ambiguity_note}
            </p>
          )}
          <div className="mt-3 text-[12px] text-zinc-500">
            {connectedToSelected?.size ?? 0} connected node(s)
          </div>
        </div>
      )}
    </div>
  );
}
