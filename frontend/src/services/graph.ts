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
