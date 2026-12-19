import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Experience } from "@/components/landing/experience";
import { OrbitalCta } from "@/components/landing/orbital-cta";
import { CorePoster } from "@/components/landing/poster";
import styles from "@/components/landing/landing.module.css";

const chapters = [
  {
    id: "discover", title: "Map your cryptography.",
    copy: "Find the algorithms, certificates and TLS settings in your source.",
  },
  {
    id: "assess", title: "Trace the risk.",
    copy: "An example of how risk can travel through a dependency network.",
  },
  {
    id: "evolve", title: "Plan for post‑quantum.",
    copy: "Review alternatives and see which dependencies need to move first.",
  },
] as const;

export default function Landing() {
  return (
    <Experience>
      <section className={`${styles.chapter} ${styles.hero}`} data-slide="core" aria-labelledby="landing-title">
        <CorePoster stage="core" />
        <div className={`shell ${styles.heroCenter}`} data-copy="">
          <h1 id="landing-title" className={styles.title}><span data-core-wordmark="">Qyphra</span></h1>
          <p className={styles.heroDescription}>Discover. Assess. Evolve.</p>
          <p className={styles.heroPromise}>The quantum era awaits.</p>
          <div className={styles.heroActions}>
            <OrbitalCta href="/workspace/new" label="Start a scan" satin />
            <Link className={styles.sampleAuditLink} href="/workspace/sample">
              <span>Explore sample</span>
              <ArrowRight size={16} strokeWidth={1.55} aria-hidden="true" />
            </Link>
          </div>
        </div>
      </section>

      {chapters.map(({ id, title, copy }) => (
        <section className={styles.chapter} data-slide={id} key={id} aria-labelledby={`${id}-title`} aria-hidden="true" inert>
          <CorePoster stage={id} />
          <div className={`shell ${styles.editorial}`}>
            <div className={styles.chapterCopy} data-copy="">
              <h2 id={`${id}-title`}>{title}</h2>
              <p className={styles.chapterDescription}>{copy}</p>
            </div>
          </div>
        </section>
      ))}

      <section className={`${styles.chapter} ${styles.explore}`} data-slide="explore" aria-labelledby="explore-title" aria-hidden="true" inert>
        <CorePoster stage="explore" />
        <div className={`shell ${styles.exploreCopy}`} data-copy="">
          <h2 id="explore-title">Start with<br />your source.</h2>
          <p className={styles.chapterDescription}>Upload a repository ZIP to build your cryptographic inventory.</p>
          <OrbitalCta href="/workspace" label="Open workspace" satin />
        </div>
      </section>
    </Experience>
  );
}
