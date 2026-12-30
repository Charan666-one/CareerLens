/**
 * Bands three and four, closing the page in the swatch's own order.
 *
 * Orange is a strip with one line and one button on it, both large;
 * brown is the footer beneath, where cream reads at 12:1. Between them
 * they are the bottom third of the image, in sequence.
 */
export default function SiteFooter() {
  return (
    <>
      {/* Band three. Orange cannot be a reading surface — brown on it
          is 4.38:1 and white 3.01:1, both large-text only — so it takes
          its share as one strip with nothing small on it. Kept narrow:
          it is the loudest colour in the palette and the smallest band
          in the swatch, so a tall slab of it would invert the ratio. */}
      <section className="mt-16 bg-orange">
        <div className="mx-auto flex max-w-[1180px] flex-col items-start gap-3
                        px-5 py-5 sm:flex-row sm:items-center sm:justify-between sm:px-8">
          <p className="h-card text-brown">
            Every suggestion here can be traced back to its evidence.
          </p>
          <a
            href="/multiverse"
            className="shrink-0 rounded-full bg-brown px-4 py-2 font-body
                       text-[0.88rem] font-semibold text-cream
                       transition-opacity hover:opacity-90"
          >
            Open the map
          </a>
        </div>
      </section>

      <footer className="bg-footer text-footer-text">
        <div className="mx-auto flex max-w-[1180px] flex-col gap-6 px-5 py-10
                        sm:flex-row sm:items-start sm:justify-between sm:px-8">
        <div className="max-w-sm">
          <p className="h-card">CareerLens</p>
          <p className="prose-serif mt-2 text-[0.95rem] leading-relaxed">
            A career intelligence network built on a public occupational
            taxonomy, real job feeds and journeys people chose to share.
          </p>
        </div>

        <div className="grid grid-cols-2 gap-x-10 gap-y-2 font-body text-[0.84rem]">
          <div>
            <p className="mb-1.5 text-[0.66rem] font-semibold uppercase tracking-[0.16em] opacity-70">
              Built on
            </p>
            {/* Attribution is a licence condition for ESCO, not a
                courtesy, so it sits on every page rather than in a
                document nobody opens. */}
            <p>ESCO v1.2.1 · CC BY 4.0</p>
            <p>Jobicy · Remotive</p>
          </div>
          <div>
            <p className="mb-1.5 text-[0.66rem] font-semibold uppercase tracking-[0.16em] opacity-70">
              Scale
            </p>
            <p>3,039 occupations</p>
            <p>13,939 competencies</p>
          </div>
        </div>
        </div>
      </footer>
    </>
  )
}
