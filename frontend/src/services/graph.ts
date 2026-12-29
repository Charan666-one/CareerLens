import api from "@/services/api"

export interface Competency {
  id: string
  label: string
  /** ESCO skillType: "knowledge" or "skill/competence". */
  kind: string | null
  /** transversal | cross-sector | sector-specific | occupation-specific */
  reuse_level: string | null
  held_by_candidate: boolean
}

export interface RelatedRole {
  id: string
  title: string
  shared_competencies: number
}

export interface RoleSummary {
  id: string
  title: string
  isco_group: string | null
  description: string | null
}

export interface RoleDetail extends RoleSummary {
  definition: string | null
  source: string
  essential: Competency[]
  preferred: Competency[]
  related_roles: RelatedRole[]
  matched_competency_ids: string[]
  /**
   * Two figures, deliberately. `coverage` counts every essential competency
   * and is a floor: most ESCO essentials are activities ("apply for research
   * funding") that no resume evidences. `coverage_knowledge` counts only the
   * knowledge areas a resume can show, and is the one to display.
   */
  coverage: number
  coverage_knowledge: number
  knowledge_held: number
  knowledge_total: number
  activity_total: number
}

export interface CandidateGraph {
  node_id: string
  primary_domain: string | null
  experience_level: string | null
  competencies: Competency[]
  /** Extracted skills with no bridge to the taxonomy — surfaced, not hidden. */
  unmapped_skills: string[]
  /**
   * The profile has changed since this position was built, so every role
   * highlight is answering from an older resume.
   */
  stale: boolean
}

export async function searchRoles(q: string, limit = 20): Promise<RoleSummary[]> {
  const { data } = await api.get<RoleSummary[]>("/api/roles", { params: { q, limit } })
  return data
}

export async function fetchRole(id: string): Promise<RoleDetail> {
  const { data } = await api.get<RoleDetail>(`/api/roles/${id}`)
  return data
}

export async function fetchCandidateGraph(): Promise<CandidateGraph> {
  const { data } = await api.get<CandidateGraph>("/api/graph/candidate")
  return data
}

/** Rebuilds the caller's graph position from their current profile. */
export async function refreshCandidateGraph(): Promise<CandidateGraph> {
  const { data } = await api.post<CandidateGraph>("/api/graph/candidate")
  return data
}

// --- Multiverse (Phase 3) ---------------------------------------------

export interface GraphNode {
  kind: "occupation" | "competency" | "skill" | "candidate"
  id: string
  label: string
  /** Kind-specific: ISCO group, concept kind, skill category. */
  detail: string | null
  /** Total neighbours, so a node can be marked expandable before expanding. */
  degree: number | null
}

export interface GraphNeighbour {
  node: GraphNode
  rel_type: string
  /** imported | curated | llm_inferred | alumni_reported | user_declared */
  provenance: string
  /** verified | unverified — drawn differently, never merged. */
  verification_status: string
  confidence: number
  outgoing: boolean
  /** IDF over occupations; higher means the competency is more distinctive. */
  specificity: number | null
  specificity_note: string | null
}

export interface GraphSecondHop {
  /** The competency this role attaches through — the edge drawn is that one. */
  via_id: string
  node: GraphNode
  rel_type: string
  provenance: string
  verification_status: string
  /** How many of your competencies this role wants. A count, not a score. */
  shared: number
}

export interface GraphExpansion {
  node: GraphNode
  neighbours: GraphNeighbour[]
  /** Real neighbour count, which may exceed what was returned. */
  total: number
  truncated: boolean
  /** Only on the candidate seed: roles one hop beyond your competencies. */
  second_hop: GraphSecondHop[]
  second_hop_total: number
}

export async function searchGraph(
  q: string,
  kinds = "occupation,competency,skill",
  limit = 20
): Promise<GraphNode[]> {
  const { data } = await api.get<GraphNode[]>("/api/graph/search", {
    params: { q, kinds, limit },
  })
  return data
}

export async function expandNode(
  kind: string,
  id: string,
  limit = 12
): Promise<GraphExpansion> {
  const { data } = await api.get<GraphExpansion>("/api/graph/expand", {
    params: { kind, id, limit },
  })
  return data
}

// --- Discovery (Phase 4) ----------------------------------------------

export interface Suggestion {
  id: string
  occupation_id: string
  title: string
  isco_group: string | null
  band: "closely_related" | "adjacent" | "unexpected"
  rank: number
  /** Specificity-weighted sum over the shared competencies. */
  alignment: number
  /** 1 − overlap with your closest-matching roles. */
  novelty: number
  /** Share of the role's knowledge areas you hold. A floor, not readiness. */
  feasibility: number
  /** The rarest shared competency — what makes a far suggestion meaningful. */
  anchor_label: string | null
  anchor_degree: number
  shared_count: number
  shared_labels: string[]
  knowledge_held: number
  knowledge_total: number
}

export interface DiscoveryResult {
  run_id: string
  /** Ranked from a position built before the current resume. */
  stale: boolean
  closely_related: Suggestion[]
  adjacent: Suggestion[]
  unexpected: Suggestion[]
  considered: number
  /** Cross-field roles rejected for resting only on common competencies. */
  dropped_unanchored: number
}

export interface Explanation {
  suggestion_id: string
  occupation_id: string
  title: string
  band: string
  band_label: string
  headline: string
  reasons: string[]
  caveats: string[]
  shared: { id: string; label: string; kind: string | null; wanted_by_roles: number }[]
  features: Record<string, unknown>
}

export async function runDiscovery(perBand = 5): Promise<DiscoveryResult> {
  const { data } = await api.post<DiscoveryResult>("/api/discovery", null, {
    params: { per_band: perBand },
  })
  return data
}

export async function explainSuggestion(id: string): Promise<Explanation> {
  const { data } = await api.get<Explanation>(`/api/discovery/${id}/explain`)
  return data
}

// --- Opportunities (Phase 5) ------------------------------------------

export interface Opportunity {
  id: string
  title: string
  organisation: string | null
  location: string | null
  job_type: string | null
  seniority: string | null
  salary_text: string | null
  excerpt: string | null
  /** Where the posting lives. Every apply action must lead here. */
  source_url: string
  source: string
  /** Credit line the feed's terms require wherever the posting appears. */
  attribution: string
  posted_at: string | null
  expires_at: string | null
  /** When it was last seen in its feed. */
  verified_at: string | null
  matched: string[]
  gaps: string[]
  graph_score: number
  text_score: number
  score: number
}

export interface OpportunitySearch {
  results: Opportunity[]
  total_stored: number
  stale: boolean
}

export async function searchOpportunities(limit = 10): Promise<OpportunitySearch> {
  const { data } = await api.post<OpportunitySearch>("/api/opportunities/search", null, {
    params: { limit },
  })
  return data
}

export async function roleOpportunities(
  occupationId: string,
  limit = 6
): Promise<OpportunitySearch> {
  const { data } = await api.get<OpportunitySearch>(
    `/api/roles/${occupationId}/opportunities`,
    { params: { limit } }
  )
  return data
}

// --- Pathways (Phase 6) -----------------------------------------------

export interface Effort {
  missing: number
  /** Of those, how many carry a learn-time estimate. */
  estimated: number
  weeks: number
  describe: string
}

export interface PathwayStep {
  occupation_id: string
  title: string
  isco_group: string | null
  effort: Effort
  gained: string[]
  remaining_after: number
}

export interface Route {
  kind: "direct" | "staged"
  total_missing: number
  steps: PathwayStep[]
}

export interface PathwayResult {
  target_id: string
  target_title: string
  direct_missing: string[]
  routes: Route[]
  /** True when computed with competencies you do not actually hold. */
  simulated: boolean
  simulated_competencies: string[]
}

export async function fetchPathways(targetId: string, limit = 3): Promise<PathwayResult> {
  const { data } = await api.get<PathwayResult>("/api/pathways", {
    params: { target_id: targetId, limit },
  })
  return data
}

export async function simulatePathways(
  targetId: string,
  addCompetencyIds: string[],
  limit = 3
): Promise<PathwayResult> {
  const { data } = await api.post<PathwayResult>("/api/pathways/simulate", {
    target_id: targetId,
    add_competency_ids: addCompetencyIds,
    limit,
  })
  return data
}
