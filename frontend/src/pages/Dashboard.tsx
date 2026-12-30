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
      <ParallaxHero eyebrow="Analysis pipeline" title="Start with your resume">
        Seven stages run from one upload: your skills are extracted and
        matched against a public occupational taxonomy, roles are scored,
        the gaps are ranked, and the learning is put in an order.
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
