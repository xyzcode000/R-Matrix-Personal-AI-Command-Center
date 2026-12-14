/** One place for every query key, so a mutation can invalidate precisely. */

export type DocumentFilters = { limit: number; offset: number };

export const queryKeys = {
  health: () => ["health"] as const,
  documents: {
    all: () => ["documents"] as const,
    list: (filters: DocumentFilters) => ["documents", "list", filters] as const,
    detail: (id: number) => ["documents", "detail", id] as const,
    chunks: (id: number, page: number | null) =>
      ["documents", "chunks", id, page] as const,
    pages: (id: number) => ["documents", "pages", id] as const,
  },
  conversations: {
    all: () => ["conversations"] as const,
    list: (limit: number, offset: number) =>
      ["conversations", "list", limit, offset] as const,
    detail: (id: number) => ["conversations", "detail", id] as const,
    messages: (id: number) => ["conversations", "messages", id] as const,
  },
  memory: {
    all: () => ["memory"] as const,
    list: (approvalState: string | null) =>
      ["memory", "list", approvalState] as const,
    pending: () => ["memory", "pending"] as const,
    search: (query: string) => ["memory", "search", query] as const,
  },
  projects: {
    all: () => ["projects"] as const,
    list: (status: string | null) => ["projects", "list", status] as const,
  },
  tasks: {
    all: () => ["tasks"] as const,
    list: (filters: { status: string | null; projectId: number | null }) =>
      ["tasks", "list", filters] as const,
    dueSoon: (hours: number) => ["tasks", "due-soon", hours] as const,
    history: (id: number) => ["tasks", "history", id] as const,
  },
  system: {
    storage: () => ["system", "storage"] as const,
    jobs: () => ["system", "jobs"] as const,
  },
  agentRun: (id: number) => ["agent-run", id] as const,
} as const;
