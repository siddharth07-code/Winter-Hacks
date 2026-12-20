"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import Link from "next/link";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import Lenis from "lenis";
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
    media.add("(prefers-reduced-motion: no-preference) and (hover: hover) and (pointer: fine)", () => {
      const lenis = new Lenis({
        autoRaf: false,
        lerp: .15,
        syncTouch: false,
        smoothKeyboard: false,
        anchors: false,
        stopInertiaOnNavigate: true,
      });
      const update = (seconds: number) => lenis.raf(seconds * 1000);
      const unsubscribe = lenis.on("scroll", ScrollTrigger.update);
      const resetInertia = () => lenis.reset();
      // Let the browser handle the fragment jump and cancel any pending wheel motion.
      window.addEventListener("hashchange", resetInertia);
      gsap.ticker.add(update);

      return () => {
        gsap.ticker.remove(update);
        window.removeEventListener("hashchange", resetInertia);
        unsubscribe();
        lenis.destroy();
      };
    });

    media.add("(prefers-reduced-motion: no-preference)", () => {
      const wave = container.querySelector("canvas");
      if (wave) {
        gsap.to(wave, {
          yPercent: 7, ease: "none",
          scrollTrigger: { trigger: wave.parentElement, start: "top top", end: "bottom top", scrub: true },
        });
      }
      container.querySelectorAll<HTMLElement>("[data-reveal]").forEach((section) => {
        gsap.from(section, {
          y: 16, duration: .72, ease: "power3.out",
          scrollTrigger: { trigger: section, start: "top 93%", once: true },
        });
      });
      const exposure = container.querySelector("[data-exposure]");
      if (exposure) {
        gsap.from(exposure, {
          strokeDashoffset: 1, duration: 1.1, ease: "power2.out",
          scrollTrigger: { trigger: exposure, start: "top 90%", once: true },
        });
      }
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
        <div className={`${styles.shell} ${styles.heroCopy}`}>
          <h1 id="about-hero-title" className={styles.heroHeadline}>Know your<br /><em>cryptography.</em></h1>
          <p>Qyphra finds cryptographic operations and certificates in repositories and links findings to source locations so teams can plan post-quantum migration.</p>
        </div>
        <HeroWave />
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
              <figure className={styles.exposureFigure}>
                <svg
                className={styles.horizonCurveSvg}
                viewBox="0 0 440 164"
                role="img"
                aria-label="Illustrative timeline. A message captured today could still need protection when a future quantum computer can decrypt it. A later upgrade cannot protect the captured copy."
              >
                <text x="12" y="20" className={styles.markerLabel}>Required confidentiality</text>
                <path d="M12 42H428" className={styles.curveLineSecondary} />
                <path d="M12 42H428" pathLength="1" strokeDasharray="1" data-exposure="" className={styles.curveLineGold} />
                <path d="M12 106H428" className={styles.curveAxis} />
                <path d="M268 42H428V106H268Z" fill="url(#exposure-hatch)" />
                <defs>
                  <pattern id="exposure-hatch" width="7" height="7" patternUnits="userSpaceOnUse">
                    <path d="M0 7L7 0" stroke="currentColor" opacity=".21" />
                  </pattern>
                </defs>
                <text x="348" y="79" textAnchor="middle" className={styles.markerLabelActive}>At risk</text>
                {[
                  { x: 12, label: "Capture" },
                  { x: 268, label: "Possible decryption" },
                  { x: 126, label: "Upgrade" },
                ].map((marker, idx) => {
                  const selected = activeThreatIndex === idx;
                  return (
                    <g key={marker.label}>
                      <line
                        x1={marker.x}
                        y1={42}
                        x2={marker.x}
                        y2={106}
                        className={selected ? styles.markerStemActive : styles.markerStem}
                      />
                      <circle
                        cx={marker.x}
                        cy={106}
                        r={selected ? 6.5 : 4}
                        className={selected ? styles.markerDotActive : styles.markerDot}
                      />
                      <text
                        x={marker.x}
                        y={135}
                        textAnchor={idx === 0 ? "start" : "middle"}
                        className={selected ? styles.markerLabelActive : styles.markerLabel}
                      >
                        {marker.label}
                      </text>
                    </g>
                  );
                })}
                </svg>
                <figcaption>Illustrative timing. An upgrade protects future traffic. Copies captured earlier may still be at risk.</figcaption>
              </figure>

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
                <pre key={activeBeat.id} className={styles.specimenCode}>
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
