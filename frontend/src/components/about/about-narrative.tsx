"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import Link from "next/link";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { AwsArchitecture } from "./aws-architecture";
import {
  AUDIENCE_PERSPECTIVES,
  CORPUS_FACTS,
  NIST_STANDARDS,
  PIPELINE_BEATS,
  PRINCE_COMMENTARY,
  THREAT_HORIZONS,
} from "./about-data";
import styles from "./about.module.css";

gsap.registerPlugin(ScrollTrigger);

// Sample a single parametric surface as longitudinal sections.
const waveSections = Array.from({ length: 29 }, (_, section) =>
  Array.from({ length: 101 }, (_, point) => {
    const u = point / 100;
    const v = section / 28;
    const x = -40 + u * 1280;
    const envelope = Math.sin(Math.PI * u);
    const y = 170 + 190 * v + 125 * envelope * Math.sin(u * 7.5 + v * 3.4)
      + 105 * envelope * Math.sin(u * 3.1 - v * 4.8);
    return `${point ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" "),
);

export function AboutNarrative() {
  const rootRef = useRef<HTMLDivElement>(null);
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const [activeThreatIndex, setActiveThreatIndex] = useState(0);
  const [activeRoleIndex, setActiveRoleIndex] = useState(0);
  const [activeBeatIndex, setActiveBeatIndex] = useState(0);
  const baseId = useId();

  const activeThreat = THREAT_HORIZONS[activeThreatIndex];
  const activeRole = AUDIENCE_PERSPECTIVES[activeRoleIndex];
  const activeBeat = PIPELINE_BEATS[activeBeatIndex];

  useEffect(() => {
    const container = rootRef.current;
    if (!container) return;

    const media = gsap.matchMedia();
    media.add("(prefers-reduced-motion: no-preference)", () => {
      const lines = container.querySelectorAll("[data-wave-section]");
      gsap.fromTo(lines, { strokeDasharray: 1, strokeDashoffset: 1 }, {
        strokeDashoffset: 0, duration: 1.65, stagger: 0.038, ease: "power2.inOut",
      });

      // Synchronize sticky pipeline showcase with scroll progress across the three editorial beats.
      const beatTriggers = container.querySelectorAll<HTMLElement>("[data-pipeline-beat]");
      beatTriggers.forEach((node, index) => {
        ScrollTrigger.create({
          trigger: node,
          start: "top 52%",
          end: "bottom 48%",
          onEnter: () => setActiveBeatIndex(index),
          onEnterBack: () => setActiveBeatIndex(index),
        });
      });

      // Animate the hairline quantum rupture bar across the closing rule.
      const closingRule = container.querySelector<HTMLElement>("[data-closing-rule]");
      if (closingRule) {
        gsap.from(closingRule, {
          scaleX: 0.15,
          transformOrigin: "left center",
          duration: 0.9,
          ease: "power2.out",
          immediateRender: false,
          scrollTrigger: {
            trigger: closingRule,
            start: "top 88%",
            once: true,
          },
        });
      }
    });

    return () => {
      media.revert();
    };
  }, []);

  const handleRoleKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    let nextIndex = index;
    if (event.key === "ArrowRight" || event.key === "ArrowDown") {
      nextIndex = (index + 1) % AUDIENCE_PERSPECTIVES.length;
    } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
      nextIndex = (index - 1 + AUDIENCE_PERSPECTIVES.length) % AUDIENCE_PERSPECTIVES.length;
    } else if (event.key === "Home") {
      nextIndex = 0;
    } else if (event.key === "End") {
      nextIndex = AUDIENCE_PERSPECTIVES.length - 1;
    } else {
      return;
    }
    event.preventDefault();
    setActiveRoleIndex(nextIndex);
    tabRefs.current[nextIndex]?.focus();
  };

  return (
    <div ref={rootRef} className={styles.aboutPage}>
      {/* Band 1: Opening Typographic Horizon + Mathematical Lattice Canvas */}
      <section className={styles.heroBand} aria-labelledby="about-hero-title">
        <div className={styles.shell}>
          <h1 id="about-hero-title" className={styles.heroHeadline}>Know your<br /><em>cryptography.</em></h1>
        </div>
        <svg className={styles.heroWave} viewBox="0 0 1200 465" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
          {waveSections.map((path, index) => (
            <path key={index} d={path} pathLength="1" data-wave-section=""
              opacity={index % 7 === 0 ? .85 : .34} />
          ))}
        </svg>
        <div className={`${styles.shell} ${styles.heroNotes}`}>
          <p>For decades, cryptography has protected our identities, infrastructure, and most sensitive information. How do you protect what you have yet to discover?</p>
          <p>Qyphra maps cryptographic dependencies and turns source evidence into an audit trail for the post-quantum transition.</p>
        </div>
      </section>

      {/* Band 2: Quantum Threat, Shor's Algorithm & Harvest-Now-Decrypt-Later */}
      <section id="threat" className={styles.sectionBand} aria-labelledby="threat-heading">
        <div className={styles.shell}>
          <div className={styles.splitGrid}>
            <div className={styles.stickyColumn} data-reveal="">
              <p className={styles.sectionIndex}>01 · The Mathematics</p>
              <h2 id="threat-heading" className={styles.sectionTitle}>
                The mathematics is established. Migration is the bottleneck.
              </h2>
              <p className={styles.sectionCopy}>
                Shor&apos;s algorithm undermines factoring and discrete-logarithm cryptography across RSA, DSA, ECDSA, and ECDH. Because encrypted traffic intercepted today can be retained until fault-tolerant quantum systems exist, exposure begins at the moment key establishment is deployed.
              </p>

              <div className={styles.horizonTabs} role="group" aria-label="Select quantum threat horizon">
                {THREAT_HORIZONS.map((stage, idx) => (
                  <button
                    key={stage.id}
                    type="button"
                    className={activeThreatIndex === idx ? `${styles.horizonBtn} ${styles.horizonBtnActive}` : styles.horizonBtn}
                    aria-pressed={activeThreatIndex === idx}
                    onClick={() => setActiveThreatIndex(idx)}
                  >
                    <span className={styles.horizonIdx}>{stage.index}</span>
                    <span>{stage.label}</span>
                  </button>
                ))}
              </div>
            </div>

            <div className={styles.threatStagePanel} data-reveal="">
              <svg
                className={styles.horizonCurveSvg}
                viewBox="0 0 640 210"
                role="img"
                aria-label="Timeline curve illustrating data harvest lifetime versus cryptographic transition runway"
              >
                <line x1="28" y1="168" x2="612" y2="168" className={styles.curveAxis} />
                <path
                  d="M 28 152 C 170 146, 260 112, 345 78 C 430 44, 520 34, 612 30"
                  className={styles.curveLineSecondary}
                />
                <path
                  d="M 28 164 C 190 162, 320 144, 415 102 C 500 64, 560 44, 612 40"
                  className={styles.curveLineGold}
                />
                {[
                  { x: 108, y: 158, label: "01 CAPTURE" },
                  { x: 345, y: 78, label: "02 BREAK HORIZON" },
                  { x: 545, y: 36, label: "03 PQC CUTOVER" },
                ].map((marker, idx) => {
                  const selected = activeThreatIndex === idx;
                  return (
                    <g key={marker.label}>
                      <line
                        x1={marker.x}
                        y1={marker.y}
                        x2={marker.x}
                        y2={168}
                        className={selected ? styles.markerStemActive : styles.markerStem}
                      />
                      <circle
                        cx={marker.x}
                        cy={marker.y}
                        r={selected ? 6.5 : 4}
                        className={selected ? styles.markerDotActive : styles.markerDot}
                      />
                      <text
                        x={marker.x}
                        y={192}
                        textAnchor="middle"
                        className={selected ? styles.markerLabelActive : styles.markerLabel}
                      >
                        {marker.label}
                      </text>
                    </g>
                  );
                })}
              </svg>

              <div className={styles.threatDetail} aria-live="polite">
                <div className={styles.threatMetaRow}>
                  <span className={styles.monoLabel}>{activeThreat.window}</span>
                  <span className={styles.severityTag} data-level={activeThreat.exposureLevel}>
                    {activeThreat.exposureLevel}
                  </span>
                </div>
                <h3 className={styles.threatHeadline}>{activeThreat.headline}</h3>
                <p className={styles.threatBody}>{activeThreat.summary}</p>
                <p className={styles.threatBodyMuted}>{activeThreat.mechanics}</p>
                <p className={styles.evidenceFootnote}>{activeThreat.evidenceNote}</p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Band 3: Industry Urgency & Verified NIST Standards Ledger */}
      <section id="evidence" className={styles.sectionBandAlt} aria-labelledby="evidence-heading">
        <div className={styles.shell}>
          <p className={styles.sectionIndex}>02 · Industry Response & Standards</p>
          <h2 id="evidence-heading" className={styles.sectionTitle}>
            The industry is responding. The standards are finalized.
          </h2>

          <figure className={styles.quoteMonolith} data-reveal="">
            <div className={styles.champagneRule} aria-hidden="true" />
            <blockquote className={styles.quoteBody}>
              &ldquo;{PRINCE_COMMENTARY.quote}&rdquo;
            </blockquote>
            <figcaption className={styles.quoteAttribution}>
              <span>{PRINCE_COMMENTARY.author} ({PRINCE_COMMENTARY.handle})</span>
              <span>{PRINCE_COMMENTARY.title} · {PRINCE_COMMENTARY.date}</span>
            </figcaption>
            <div className={styles.jointStatement}>
              <p className={styles.jointPrefix}>{PRINCE_COMMENTARY.jointStatementPrefix}</p>
              <p className={styles.jointText}>&ldquo;{PRINCE_COMMENTARY.jointStatementQuote}&rdquo;</p>
            </div>
          </figure>

          <div className={styles.standardsLedger} data-reveal="">
            {NIST_STANDARDS.map((spec) => (
              <article key={spec.fips} className={styles.standardColumn}>
                <div className={styles.standardHead}>
                  <span className={styles.monoLabel}>{spec.fips}</span>
                  <span className={styles.publishedLabel}>{spec.published}</span>
                </div>
                <h3 className={styles.standardAlg}>{spec.algorithm}</h3>
                <p className={styles.standardRole}>{spec.role}</p>
                <p className={styles.standardReplaces}>{spec.replaces}</p>
                <a
                  href={spec.url}
                  target="_blank"
                  rel="noreferrer"
                  className={styles.standardLink}
                >
                  NIST CSRC specification
                </a>
              </article>
            ))}
          </div>

          <p className={styles.corpusVerification}>
            <strong>Local evidence grounding:</strong> Qyphra ships a local, SHA-256 verified retrieval index spanning {CORPUS_FACTS.publications} NIST and IETF publications ({CORPUS_FACTS.chunks.toLocaleString()} indexed chunks, verified {CORPUS_FACTS.verifiedDate}). {CORPUS_FACTS.note}
          </p>
        </div>
      </section>

      {/* Band 4: Target Audiences: One Workspace */}
      <section id="audiences" className={styles.sectionBand} aria-labelledby="audiences-heading">
        <div className={styles.shell}>
          <div className={styles.audienceHeader} data-reveal="">
            <div>
              <p className={styles.sectionIndex}>03 · Who Qyphra Serves</p>
              <h2 id="audiences-heading" className={styles.sectionTitle}>
                One workspace. A unified view of cryptographic risk across engineering and audit teams.
              </h2>
            </div>
            <p className={styles.sectionCopy}>
              Security, engineering, compliance, and architecture teams interrogate different layers of the same repository audit without conflicting spreadsheets or unverified guidance.
            </p>
          </div>

          <div className={styles.audienceWorkspace} data-reveal="">
            <div className={styles.roleList} role="tablist" aria-label="Target practitioner perspectives">
              {AUDIENCE_PERSPECTIVES.map((perspective, idx) => {
                const selected = idx === activeRoleIndex;
                return (
                  <button
                    key={perspective.id}
                    ref={(node) => {
                      tabRefs.current[idx] = node;
                    }}
                    type="button"
                    role="tab"
                    id={`${baseId}-tab-${perspective.id}`}
                    aria-selected={selected}
                    aria-controls={`${baseId}-panel`}
                    tabIndex={selected ? 0 : -1}
                    className={selected ? `${styles.roleTab} ${styles.roleTabActive}` : styles.roleTab}
                    onClick={() => setActiveRoleIndex(idx)}
                    onKeyDown={(event) => handleRoleKeyDown(event, idx)}
                  >
                    <span className={styles.roleTabName}>{perspective.role}</span>
                    <span className={styles.roleTabQuestion}>{perspective.question}</span>
                  </button>
                );
              })}
            </div>

            <div
              role="tabpanel"
              id={`${baseId}-panel`}
              aria-labelledby={`${baseId}-tab-${activeRole.id}`}
              className={styles.rolePanel}
              tabIndex={0}
            >
              <p className={styles.monoLabel}>{activeRole.focus}</p>
              <h3 className={styles.rolePanelTitle}>{activeRole.deliverableTitle}</h3>
              <p className={styles.rolePanelBody}>{activeRole.deliverableSummary}</p>

              <dl className={styles.roleFieldList}>
                {activeRole.fields.map((field) => (
                  <div key={field.label} className={styles.roleFieldItem}>
                    <dt>{field.label}</dt>
                    <dd>{field.value}</dd>
                  </div>
                ))}
              </dl>

              <Link href={activeRole.href} className={styles.panelActionLink}>
                {activeRole.actionLabel}
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Band 5: Discover. Assess. Evolve. Scroll Choreography */}
      <section id="pipeline" className={styles.sectionBandAlt} aria-labelledby="pipeline-heading">
        <div className={styles.shell}>
          <div className={styles.pipelineLayout}>
            <div className={styles.pipelineSticky} data-reveal="">
              <p className={styles.sectionIndex}>04 · Discover. Assess. Evolve.</p>
              <h2 id="pipeline-heading" className={styles.sectionTitle}>
                From raw repository bytes to CycloneDX 1.6 evidence.
              </h2>

              <div className={styles.beatSelector} role="group" aria-label="Select pipeline phase">
                {PIPELINE_BEATS.map((beat, idx) => (
                  <button
                    key={beat.id}
                    type="button"
                    className={activeBeatIndex === idx ? `${styles.beatPill} ${styles.beatPillActive}` : styles.beatPill}
                    aria-pressed={activeBeatIndex === idx}
                    onClick={() => setActiveBeatIndex(idx)}
                  >
                    {beat.step} · {beat.id}
                  </button>
                ))}
              </div>

              <div
                className={styles.specimenBox}
                role="region"
                aria-label={activeBeat.specimenTitle}
                tabIndex={0}
                aria-live="polite"
              >
                <div className={styles.specimenHeader}>
                  <span>{activeBeat.specimenTitle}</span>
                  <span>Phase {activeBeat.step}</span>
                </div>
                <pre className={styles.specimenCode}>
                  <code>
                    {activeBeat.specimenLines.map((line, i) => (
                      <span key={i} className={styles.specimenLine} data-tone={line.highlight ?? "default"}>
                        {line.code}
                        {"\n"}
                      </span>
                    ))}
                  </code>
                </pre>
              </div>
            </div>

            <div className={styles.pipelineBeats}>
              {PIPELINE_BEATS.map((beat, idx) => (
                <article
                  key={beat.id}
                  data-pipeline-beat=""
                  className={
                    activeBeatIndex === idx
                      ? `${styles.beatArticle} ${styles.beatArticleActive}`
                      : styles.beatArticle
                  }
                >
                  <p className={styles.beatIndex}>Stage {beat.step}</p>
                  <h3 className={styles.beatTitle}>{beat.title}</h3>
                  <p className={styles.beatSubtitle}>{beat.subtitle}</p>
                  <p className={styles.beatBody}>{beat.summary}</p>
                  <ul className={styles.beatList}>
                    {beat.capabilities.map((cap) => (
                      <li key={cap}>{cap}</li>
                    ))}
                  </ul>
                </article>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Band 6: Signature Animated AWS Architecture Visualization */}
      <AwsArchitecture />

      {/* Band 7: Closing Statement & Workspace CTA */}
      <section className={styles.closingBand} aria-labelledby="closing-heading">
        <div className={styles.shell}>
          <div className={styles.closingInner}>
            <div data-closing-rule="" className={styles.champagneRuleCenter} aria-hidden="true" />
            <p className={styles.closingPrelude}>
              Because preparing for tomorrow is not simply about adopting new algorithms. It is about understanding the systems we depend on today.
            </p>
            <h2 id="closing-heading" className={styles.closingHeadline}>
              The quantum transition starts with awareness.
            </h2>
            <Link href="/workspace/sample" className={styles.panelActionLink}>View a sample audit</Link>
          </div>
        </div>
      </section>
    </div>
  );
}
