"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import Link from "next/link";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { AwsArchitecture } from "./aws-architecture";
import { HeroWave } from "./hero-wave";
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
      <section className={styles.heroBand} aria-labelledby="about-hero-title">
        <div className={styles.shell}>
          <h1 id="about-hero-title" className={styles.heroHeadline}>Know your<br /><em>cryptography.</em></h1>
        </div>
        <HeroWave />
        <div className={`${styles.shell} ${styles.heroNotes}`}>
          <p>Qyphra finds cryptographic operations and certificates in repositories and links findings to source locations so teams can plan post-quantum migration.</p>
        </div>
      </section>

      <section id="threat" className={styles.sectionBand} aria-labelledby="threat-heading">
        <div className={styles.shell}>
          <div className={styles.splitGrid}>
            <div className={styles.stickyColumn} data-reveal="">
              <h2 id="threat-heading" className={styles.sectionTitle}>
                Why post-quantum migration starts now
              </h2>
              <p className={styles.sectionCopy}>
                Shor&apos;s algorithm undermines factoring and discrete-logarithm cryptography across <span className={styles.technicalTerm}>RSA</span>, <span className={styles.technicalTerm}>DSA</span>, <span className={styles.technicalTerm}>ECDSA</span>, and <span className={styles.technicalTerm}>ECDH</span>. Because encrypted traffic intercepted today can be retained until fault-tolerant quantum systems exist, exposure begins at the moment key establishment is deployed.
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

      <section id="evidence" className={styles.sectionBandAlt} aria-labelledby="evidence-heading">
        <div className={styles.shell}>
          <h2 id="evidence-heading" className={styles.sectionTitle}>
            NIST’s post-quantum standards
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
            The local standards index covers <span className={styles.technicalTerm}>{CORPUS_FACTS.publications}</span> NIST and IETF publications. It contains <span className={styles.technicalTerm}>{CORPUS_FACTS.chunks.toLocaleString()}</span> indexed passages and was verified on <span className={styles.technicalTerm}>{CORPUS_FACTS.verifiedDate}</span>. {CORPUS_FACTS.note}
          </p>
        </div>
      </section>

      <section id="audiences" className={styles.sectionBand} aria-labelledby="audiences-heading">
        <div className={styles.shell}>
          <div className={styles.audienceHeader} data-reveal="">
            <div>
              <h2 id="audiences-heading" className={styles.sectionTitle}>
                How teams use a repository audit
              </h2>
            </div>
            <p className={styles.sectionCopy}>
              Select a role to see which evidence it uses and what it needs to verify.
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

      <section id="pipeline" className={styles.sectionBandAlt} aria-labelledby="pipeline-heading">
        <div className={styles.shell}>
          <div className={styles.pipelineLayout}>
            <div className={styles.pipelineSticky} data-reveal="">
              <h2 id="pipeline-heading" className={styles.sectionTitle}>
                From source code to a CycloneDX 1.6 CBOM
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
                    {beat.id}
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

      <section className={styles.closingBand} aria-labelledby="closing-heading">
        <div className={styles.shell}>
          <div className={styles.closingInner}>
            <div data-closing-rule="" className={styles.champagneRuleCenter} aria-hidden="true" />
            <h2 id="closing-heading" className={styles.closingHeadline}>
              Read a sample audit
            </h2>
            <Link href="/workspace/sample" className={styles.panelActionLink}>Open sample findings</Link>
          </div>
        </div>
      </section>
    </div>
  );
}
