import Card from "@/components/ui/Card"
import Pill from "@/components/ui/Pill"
import type { GraphExpansion, GraphNode } from "@/services/graph"

const KIND_LABEL: Record<string, string> = {
  candidate: "Your position",
  occupation: "Career role",
  competency: "Competency",
  skill: "Your skill",
}

export default function NodeInspector({
  node,
  expansion,
  loading,
  onExpand,
  onOpenRole,
}: {
  node: GraphNode | null
  expansion: GraphExpansion | null
  loading: boolean
  onExpand: (node: GraphNode) => void
  onOpenRole: (id: string) => void
}) {
  if (!node) {
    return (
      <Card className="p-5">
        <p className="text-[0.88rem] text-text-dim">
          Select a node to see what it is and how it connects. Double-click one to
          expand its neighbours onto the map.
        </p>
      </Card>
    )
  }

  const shown = expansion?.neighbours.length ?? 0

  return (
    <Card className="p-5 flex flex-col gap-4">
      <div>
        <span className="block text-[0.68rem] tracking-[0.14em] uppercase text-brass-strong mb-1">
          {KIND_LABEL[node.kind] ?? node.kind}
        </span>
        <h3 className="font-display text-lg leading-snug">{node.label}</h3>
        {node.detail && (
          <p className="text-[0.8rem] text-text-dim mt-0.5">{node.detail}</p>
        )}
      </div>

      {node.kind === "occupation" && (
        <button
          type="button"
          onClick={() => onOpenRole(node.id)}
          className="self-start font-mono text-xs text-brass-strong hover:underline"
        >
          Open full role detail →
        </button>
      )}

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => onExpand(node)}
          disabled={loading}
          className="font-mono text-xs px-3 py-1.5 rounded border border-stone-line hover:bg-stone disabled:opacity-50"
        >
          {loading ? "Expanding…" : "Expand on the map"}
        </button>
      </div>

      {expansion && (
        <div>
          {/*
            The count is stated rather than implied. A neighbourhood of 97
            drawn as 12 nodes looks complete unless it says otherwise, and
            a map that silently omits five sixths of a role's competencies
            is misleading in exactly the way the product must not be.
          */}
          <p className="text-[0.78rem] text-text-dim mb-2">
            {expansion.truncated
              ? `Showing the ${shown} most distinctive of ${expansion.total} connections.`
              : `All ${expansion.total} connections shown.`}
          </p>
          {expansion.second_hop_total > 0 && (
            <p className="text-[0.78rem] text-text-dim mb-2">
              Plus {new Set(expansion.second_hop.map((h) => h.node.id)).size} of{" "}
              {expansion.second_hop_total} roles these competencies lead to, chosen by
              how many of them each role wants.
            </p>
          )}
          <ul className="flex flex-col gap-1.5 max-h-[320px] overflow-y-auto pr-1">
            {expansion.neighbours.map((n) => (
              <li key={`${n.node.kind}:${n.node.id}:${n.rel_type}`}
                  className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <span className="text-[0.86rem] block truncate">{n.node.label}</span>
                  {n.specificity_note && (
                    <span className="text-[0.72rem] text-text-dim">
                      {n.specificity_note}
                    </span>
                  )}
                </div>
                <Pill variant={n.verification_status === "verified" ? "neutral" : "missing"}>
                  {n.rel_type === "REQUIRES_SKILL"
                    ? "essential"
                    : n.rel_type === "PREFERS_SKILL"
                      ? "optional"
                      : n.rel_type.toLowerCase().replace(/_/g, " ")}
                </Pill>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  )
}
