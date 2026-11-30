// Typed API client for the Evidence-Driven AI Research Engine backend.

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE ??
  (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "");

export type RunStatus =
  | "planning"
  | "searching"
  | "processing"
  | "resolving"
  | "verifying"
  | "synthesizing"
  | "completed"
  | "partial"
  | "failed";

export interface Progress {
  sources?: number;
  documents?: number;
  entities?: number;
  claims?: number;
  evidence?: number;
  verified?: number;
  contradictions?: number;
  tasks_done?: number;
  tasks_total?: number;
  followups?: string[];
}

export interface Run {
  id: string;
  question: string;
  goal: string | null;
  status: RunStatus;
  progress: Progress;
  briefing: Briefing | null;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface Task {
  id: string;
  run_id: string;
  kind: string;
  title: string;
  detail: Record<string, unknown>;
  status: "pending" | "running" | "completed" | "failed" | "skipped";
  result: Record<string, unknown> | null;
  error: string | null;
  attempts: number;
  max_attempts: number;
  started_at: string | null;
  finished_at: string | null;
}

export interface Source {
  id: string;
  run_id: string;
  kind: string;
  url: string | null;
  title: string | null;
  metadata: Record<string, unknown>;
  reliability: number;
  document_count?: number;
  fetched_at: string | null;
  created_at: string;
}

export interface Entity {
  id: string;
  run_id: string;
  canonical_name: string;
  norm?: string;
  type: string | null;
  aliases: string[];
  ambiguous: boolean;
  ambiguity_note: string | null;
  mention_count: number;
}

export interface EvidenceCard {
  evidence_id?: string;
  quote: string;
  kind: string;
  source_id: string | null;
  source_title: string | null;
  source_url: string | null;
  source_kind: string | null;
}

export interface Claim {
  id: string;
  run_id: string;
  text: string;
  kind: string;
  source_id: string | null;
  document_id: string | null;
  quote: string | null;
  topic: string | null;
  section: string | null;
  verdict?: string;
  confidence?: number;
  rationale?: string;
  supporting_evidence?: string[];
  contradicting_evidence?: string[];
  source_title?: string | null;
  source_url?: string | null;
  source_kind?: string | null;
}

export interface Contradiction {
  claim_id: string;
  claim: string;
  rationale: string;
  supporting_sources: EvidenceCard[];
  conflicting_sources: EvidenceCard[];
}

export interface Uncertainty {
  claim_id: string;
  claim: string;
  verdict: string | null;
  rationale: string;
}

export interface Citation {
  source_id: string;
  title: string | null;
  url: string | null;
  kind: string | null;
  reliability: number;
}

export interface Briefing {
  summary: string;
  sections: { title: string; claims: {
    claim_id: string; text: string; verdict: string; confidence: number;
    rationale: string; evidence: EvidenceCard[];
  }[] }[];
  contradictions: Contradiction[];
  uncertainties: Uncertainty[];
  citations?: Citation[];
  excluded_unsupported?: number;
  verified_only?: boolean;
  generated_by: string;
}

export interface TimelineEvent {
  id: string;
  run_id: string;
  task_id: string | null;
  kind: string;
  message: string;
  data: Record<string, unknown>;
  latency_ms: number | null;
  created_at: string;
  task_title?: string | null;
  task_kind?: string | null;
}

export interface GraphNode {
  id: string;
  type: "entity" | "claim" | "evidence" | "document" | "source";
  label: string;
  kind?: string | null;
  ambiguous?: boolean;
  ambiguity_note?: string | null;
  url?: string | null;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  predicate: string;
  confidence: number;
}

export interface RunDetail {
  run: Run;
  tasks: Task[];
  sources: Source[];
  entities: Entity[];
  claims: Claim[];
  verification: {
    id: string; claim_id: string; verdict: string; confidence: number;
    supporting_evidence: string[]; contradicting_evidence: string[];
    rationale: string | null;
  }[];
  briefing: Briefing | null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    cache: "no-store",
  });
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(`API ${resp.status}: ${text.slice(0, 300)}`);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  health: () => request<{ status: string; database: string }>("/api/health"),

  startResearch: (question: string) =>
    request<{ run_id: string; run: Run; tasks: Task[] }>("/api/research", {
      method: "POST",
      body: JSON.stringify({ question }),
    }),

  listRuns: () => request<{ runs: Run[] }>("/api/runs"),

  getRun: (id: string) => request<RunDetail>(`/api/runs/${id}`),

  getTimeline: (id: string) =>
    request<{ events: TimelineEvent[] }>(`/api/runs/${id}/timeline`),

  getEntities: (id: string) =>
    request<{ entities: Entity[] }>(`/api/runs/${id}/entities`),

  getGraph: (id: string) =>
    request<{ nodes: GraphNode[]; edges: GraphEdge[] }>(`/api/runs/${id}/graph`),

  getSource: (id: string) =>
    request<{
      source: Source;
      documents: { id: string; content: string; metadata: Record<string, unknown> }[];
      claims: { id: string; text: string; kind: string; quote: string | null;
                verdict: string | null; confidence: number | null }[];
      evidence: { id: string; kind: string; quote: string; claim_id: string | null;
                  claim_text: string | null }[];
    }>(`/api/sources/${id}`),

  resume: (id: string) =>
    request<{ status: string; message?: string }>(`/api/runs/${id}/resume`, {
      method: "POST",
    }),

  retryTask: (runId: string, taskId: string) =>
    request<{ status: string; message?: string }>(
      `/api/runs/${runId}/tasks/${taskId}/retry`, { method: "POST" }),

  followup: (id: string, question: string) =>
    request<{ status: string; reused_existing_evidence?: boolean }>(
      `/api/runs/${id}/followup`, {
        method: "POST",
        body: JSON.stringify({ question }),
      }),
};

