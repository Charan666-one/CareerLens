import ParallaxHero from "@/components/motion/ParallaxHero"
import { useReveal } from "@/components/motion/useReveal"
import ProfileSection from "@/components/pipeline/ProfileSection"
import RecommendationsSection from "@/components/pipeline/RecommendationsSection"
import ResumeScoreCard from "@/components/pipeline/ResumeScoreCard"
import RoadmapPath from "@/components/pipeline/RoadmapPath"
import SkillGapSection from "@/components/pipeline/SkillGapSection"
import StatStrip from "@/components/pipeline/StatStrip"
import StrengthsSection from "@/components/pipeline/StrengthsSection"
import SuitabilitySection from "@/components/pipeline/SuitabilitySection"

export default function Dashboard() {
  useReveal()

  return (
    <div className="-mx-5 -mt-10 sm:-mx-8">
      {/* Overview was the one page without a hero, and at nought of
          seven almost every section below renders nothing — so the
          page was two dashed rectangles on an empty field. */}
      {/* Five, not seven. `runProfile` chains strengths, suitability,
          skill-gap and roadmap; the resume score takes its own file,
          and recommendations wait until both halves are in. Claiming
          seven from one upload was wrong on a page that shows a second
          upload box directly beneath the claim. */}
      <ParallaxHero eyebrow="Analysis pipeline" title="Start with your resume">
        One upload runs five of the seven stages: your skills are
        extracted and matched against a public occupational taxonomy,
        roles are scored, the gaps are ranked, and the learning is put
        in an order. The resume score reads the document itself and
        takes its own file; the recommendations arrive once both are
        done.
      </ParallaxHero>

      <div className="reveal-group mx-auto max-w-6xl px-5 py-10 sm:px-8">
        <ProfileSection />
        <StatStrip />
        <StrengthsSection />
        <SuitabilitySection />
        <SkillGapSection />
        <RoadmapPath />
        <ResumeScoreCard />
        <RecommendationsSection />
      </div>
    </div>
  )
}
