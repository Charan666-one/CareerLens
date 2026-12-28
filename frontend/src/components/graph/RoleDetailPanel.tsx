import Card from "@/components/ui/Card"
import Pill from "@/components/ui/Pill"
import type { Competency, RelatedRole, RoleDetail } from "@/services/graph"

function CompetencyList({
  items,
  emptyNote,
  showKind = true,
}: {
  items: Competency[]
  emptyNote: string
  /** Off inside a section that is already all one kind, where it is noise. */
  showKind?: boolean
}) {
  if (items.length === 0) return <p className="text-sm text-text-dim">{emptyNote}</p>
  return (
    <ul className="flex flex-wrap gap-2">
      {items.map((c) => (
        <li key={c.id}>
          <Pill variant={c.held_by_candidate ? "matched" : "missing"}>
            {c.held_by_candidate && <span aria-hidden="true">✓ </span>}
            {c.label}
            {showKind && c.kind === "knowledge" && (
              <span className="text-text-dim"> · knowledge</span>
            )}
          </Pill>
        </li>
      ))}
    </ul>
  )
}

function RelatedRoles({
  roles,
  onOpen,
}: {
  roles: RelatedRole[]
  onOpen: (id: string) => void
}) {
  if (roles.length === 0) return null
  return (
    <ul className="flex flex-col gap-1.5">
      {roles.map((r) => (
        <li key={r.id}>
          <button
            type="button"
            onClick={() => onOpen(r.id)}
            className="w-full text-left flex items-baseline justify-between gap-3 py-1.5 px-2 -mx-2 rounded hover:bg-stone transition-colors"
          >
            <span className="text-[0.92rem]">{r.title}</span>
            <span className="font-mono text-xs text-text-dim shrink-0">
              {r.shared_competencies} shared
            </span>
          </button>
        </li>
      ))}
    </ul>
  )
}

export default function RoleDetailPanel({
  role,
  onOpenRole,
}: {
  role: RoleDetail
  onOpenRole: (id: string) => void
}) {
  const heldEssential = role.essential.filter((c) => c.held_by_candidate)
  const essentialKnowledge = role.essential.filter((c) => c.kind === "knowledge")
  const essentialActivities = role.essential.filter((c) => c.kind !== "knowledge")

  return (
    <article className="flex flex-col gap-7">
      <header>
        <span className="block text-[0.7rem] tracking-[0.14em] uppercase text-brass-strong mb-1.5">
          Career role
          {role.isco_group && <span className="text-text-dim"> · ISCO {role.isco_group}</span>}
        </span>
        <h2 className="font-display text-2xl text-balance mb-2">{role.title}</h2>
        {role.description && (
          <p className="text-[0.92rem] leading-relaxed max-w-[62ch]">{role.description}</p>
        )}
      </header>

      {/*
        Two figures rather than one percentage. ESCO essentials are mostly
        activities a resume cannot evidence, so a single number would tell
        someone they are "1.6% ready" for a role they are well suited to.
        The headline counts only the knowledge areas a resume can show, and
        the activity count is stated plainly beside it rather than folded in.
      */}
      <Card className="p-5" accent={heldEssential.length > 0 ? "good" : "warn"}>
        <div className="flex flex-wrap items-baseline gap-x-8 gap-y-3">
          <div>
            <span className="block text-[0.7rem] tracking-[0.12em] uppercase text-text-dim mb-1">
              Knowledge areas you hold
            </span>
            <span className="font-display text-xl">
              {role.knowledge_held}
              <span className="text-text-dim"> of {role.knowledge_total}</span>
            </span>
          </div>
          <div>
            <span className="block text-[0.7rem] tracking-[0.12em] uppercase text-text-dim mb-1">
              Practical activities
            </span>
            <span className="font-display text-xl text-text-dim">{role.activity_total}</span>
          </div>
        </div>
        <p className="text-[0.82rem] text-text-dim mt-3 max-w-[58ch]">
          A resume shows what you know, not what you have done day to day. The{" "}
          {role.activity_total} practical activities this role involves are listed below but
          are not counted for or against you.
        </p>
      </Card>

      {/*
        Essential competencies are split into knowledge and activities rather
        than listed together. A role like `data scientist` has 63 of them, and
        as one list that is a wall of pills nobody reads. The split is not
        cosmetic: the knowledge areas are the ones a resume can evidence and
        that the count above is measured against, while the activities are
        shown for what the job involves. Mixing them makes the count above
        look arbitrary.
      */}
      <section>
        <h3 className="font-display text-lg mb-1">Essential — knowledge</h3>
        <p className="text-[0.84rem] text-text-dim mb-3 max-w-[58ch]">
          Required, and the part a resume can show. This is what the{" "}
          {role.knowledge_held} of {role.knowledge_total} above counts.
        </p>
        <CompetencyList
          items={essentialKnowledge}
          showKind={false}
          emptyNote="The dataset lists no essential knowledge areas for this role."
        />
      </section>

      <section>
        <h3 className="font-display text-lg mb-1">Essential — practical activities</h3>
        <p className="text-[0.84rem] text-text-dim mb-3 max-w-[58ch]">
          Required too, but these describe what the work involves day to day rather than
          what you know. Shown so you can see the job, not scored against you.
        </p>
        <CompetencyList
          items={essentialActivities}
          showKind={false}
          emptyNote="The dataset lists no essential activities for this role."
        />
      </section>

      <section>
        <h3 className="font-display text-lg mb-1">Preferred</h3>
        <p className="text-[0.84rem] text-text-dim mb-3 max-w-[58ch]">
          Marked optional for this role — useful, but not what it turns on.
        </p>
        <CompetencyList
          items={role.preferred}
          emptyNote="The dataset lists no optional competencies for this role."
        />
      </section>

      <section>
        <h3 className="font-display text-lg mb-1">Roles that want the same things</h3>
        <p className="text-[0.84rem] text-text-dim mb-3 max-w-[58ch]">
          Ranked by how many competencies they share with this one. Not a hand-written
          list — this is the graph answering.
        </p>
        <RelatedRoles roles={role.related_roles} onOpen={onOpenRole} />
      </section>

      <footer className="text-[0.78rem] text-text-dim border-t border-stone-line pt-3">
        Role description and competency relationships from{" "}
        <span className="font-mono">{role.source}</span>. Nothing on this panel is
        generated.
      </footer>
    </article>
  )
}
