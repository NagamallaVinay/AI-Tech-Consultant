/** Typed API client for Knowledge Brain (Module 1). */
import { z } from "zod";
import { config } from "./config.js";

// Knowledge Brain API schemas
export const IngestResponseSchema = z.object({
  job_id: z.string().uuid(),
  document_id: z.string().uuid(),
  status: z.literal("pending"),
});

export const IngestJobStatusSchema = z.object({
  job_id: z.string().uuid(),
  document_id: z.string().uuid(),
  stage: z.string(),
  status: z.enum(["pending", "running", "completed", "failed", "retry"]),
  progress: z.number().int().min(0).max(100),
  error_message: z.string().nullable(),
  created_at: z.string().datetime(),
  completed_at: z.string().datetime().nullable(),
});

const chunkIdentifier = z.union([z.string().uuid(), z.string().regex(/^image:[a-f0-9]{64}$/)]);

export const SearchResultSchema = z.object({
  chunk_id: chunkIdentifier,
  document_id: z.string().uuid(),
  content: z.string(),
  score: z.number().min(0).max(1),
  citation: z.object({
    title: z.string(),
    source_uri: z.string(),
    locator: z.string(),
  }),
});

export const SearchResponseSchema = z.object({
  results: z.array(SearchResultSchema),
  query: z.string(),
  search_mode: z.string(),
  latency_ms: z.number().nonnegative(),
});

export const AnswerResponseSchema = z.object({
  answer: z.string(),
  citations: z.array(SearchResultSchema),
  abstained: z.boolean(),
  confidence: z.number().min(0).max(1),
  latency_ms: z.number().nonnegative(),
});

export const FeedbackRequestSchema = z.object({
  query: z.string(),
  answer: z.string(),
  citations: z.array(z.object({
    chunk_id: chunkIdentifier,
    relevance_score: z.number().min(0).max(1),
  })),
  rating: z.number().int().min(1).max(5),
  correction: z.string().nullable().optional(),
  tags: z.array(z.string()).optional(),
  created_by: z.string(),
});

export type IngestResponse = z.infer<typeof IngestResponseSchema>;
export type IngestJobStatus = z.infer<typeof IngestJobStatusSchema>;
export type SearchResult = z.infer<typeof SearchResultSchema>;
export type SearchResponse = z.infer<typeof SearchResponseSchema>;
export type AnswerResponse = z.infer<typeof AnswerResponseSchema>;
export type FeedbackRequest = z.infer<typeof FeedbackRequestSchema>;

const BASE_URL = config.KNOWLEDGE_BRAIN_URL;

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    signal: AbortSignal.timeout(30000),
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...options.headers,
    },
  });

  if (!response.ok) {
    const error = await response.text();
    throw new Error(`API error ${response.status}: ${error}`);
  }

  return response.json() as Promise<T>;
}

export const knowledgeBrainApi = {
  async ingest(file: File, sourceType: string, sourceId?: string, metadata?: Record<string, unknown>): Promise<IngestResponse> {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("source_type", sourceType);
    if (sourceId) formData.append("source_id", sourceId);
    if (metadata) formData.append("metadata", JSON.stringify(metadata));

    const response = await fetch(`${BASE_URL}/api/v1/ingest`, {
      method: "POST",
      body: formData,
    });

    if (!response.ok) {
      const error = await response.text();
      throw new Error(`Ingest failed: ${error}`);
    }

    return IngestResponseSchema.parse(await response.json());
  },

  async ingestUrl(url: string, sourceType: string, sourceId?: string, metadata?: Record<string, unknown>): Promise<IngestResponse> {
    return request<IngestResponse>("/api/v1/ingest/url", {
      method: "POST",
      body: JSON.stringify({ url, source_type: sourceType, source_id: sourceId, metadata }),
    });
  },

  async getIngestStatus(jobId: string): Promise<IngestJobStatus> {
    return request<IngestJobStatus>(`/api/v1/ingest/${jobId}`);
  },

  async search(
    query: string,
    topK: number = 10,
    filters?: Record<string, unknown>,
    searchMode: "hybrid" | "vector" | "keyword" = "hybrid",
    rerank: boolean = true
  ): Promise<SearchResponse> {
    return request<SearchResponse>("/api/v1/search", {
      method: "POST",
      body: JSON.stringify({ query, top_k: topK, filters, search_mode: searchMode, rerank }),
    });
  },

  async answer(query: string, topK: number = 5): Promise<AnswerResponse> {
    return request<AnswerResponse>("/api/v1/answer", {
      method: "POST",
      body: JSON.stringify({ query, top_k: topK }),
    });
  },

  async submitFeedback(feedback: FeedbackRequest): Promise<void> {
    await request("/api/v1/feedback", {
      method: "POST",
      body: JSON.stringify(feedback),
    });
  },

  async healthCheck(): Promise<{ status: string; version: string }> {
    return request("/health");
  },
};