"use client";

import { useEffect, useRef, useState } from "react";
import gsap from "gsap";
import { AWS_SERVICES, LIFECYCLE_STEPS } from "./about-data";
import styles from "./about.module.css";

const phases = [
  {
    step: "auth",
    routes: [
      ["Amplify frontend", "sign-in and token issuance", "Cognito"],
      ["Browser", "HTTPS upload via Elastic IP and Nginx", "FastAPI on EC2"],
      ["EC2 instance role", "temporary AWS credentials", "IAM permissions"],
    ],
  },
  {
    step: "stage",
    routes: [
      ["FastAPI on EC2", "stage repository ZIP", "Private S3"],
      ["FastAPI on EC2", "record queued scan", "DynamoDB"],
      ["FastAPI on EC2", "enqueue scan identifiers", "SQS"],
    ],
  },
  {
    step: "analyze",
    routes: [
      ["SQS", "deliver job identifiers", "EC2 worker"],
      ["EC2 worker", "claim or renew conditional lease", "DynamoDB"],
      ["Private S3", "supply staged ZIP", "EC2 worker"],
    ],
  },
  {
    step: "persist",
    routes: [
      ["EC2 worker", "publish attempt-scoped reports", "Private S3"],
      ["EC2 worker", "commit results under current lease", "DynamoDB"],
      ["EC2 services", "emit logs and metrics", "CloudWatch"],
    ],
  },
] as const;

export function AwsArchitecture() {
  const [index, setIndex] = useState(0);
  const flow = useRef<HTMLDivElement>(null);
  const phase = phases[index];
  const step = LIFECYCLE_STEPS.find((item) => item.id === phase.step)!;

  useEffect(() => {
    const media = gsap.matchMedia();
    media.add("(prefers-reduced-motion: no-preference)", () => {
      gsap.fromTo("[data-flow-stroke]", { strokeDasharray: 1, strokeDashoffset: 1 }, {
        strokeDashoffset: 0, duration: .62, stagger: .13, ease: "power2.out",
      });
    }, flow);
    return () => media.revert();
  }, [index]);

  return (
    <section id="architecture" className={styles.architecture} aria-labelledby="architecture-title">
      <div className={styles.shell}>
        <p className={styles.sectionIndex}>05 · Engineering</p>
        <h2 id="architecture-title" className={styles.sectionTitle}>Anatomy of a scan.</h2>
        <p className={styles.sectionCopy}>Follow a repository from authenticated upload to published evidence. The diagram shows the AWS runtime path when cloud processing is enabled.</p>
        <div className={styles.phaseNav} role="group" aria-label="Select AWS scan phase">
          {phases.map((item, i) => (
            <button type="button" aria-pressed={index === i} key={item.step} onClick={() => setIndex(i)}>
              <span aria-hidden="true">0{i + 1}</span>
              {["Authenticate", "Stage & queue", "Lease & analyze", "Commit & clean up"][i]}
            </button>
          ))}
        </div>
        <div className={styles.flow} ref={flow} aria-live="polite">
          <h3 className={styles.flowTitle}>{step.title}</h3>
          <ul className={styles.flowRoutes} key={phase.step}>
            {phase.routes.map(([from, label, to]) => (
              <li key={label} className={styles.flowRoute}>
                <span className={styles.flowOrigin}>{from}</span>
                <span className={styles.flowEdge}>
                  {label}
                  <svg viewBox="0 0 200 14" preserveAspectRatio="none" aria-hidden="true">
                    <path d="M0 7H198M192 2L198 7L192 12" pathLength="1" data-flow-stroke="" />
                  </svg>
                </span>
                <span className={styles.flowTarget}>{to}</span>
              </li>
            ))}
          </ul>
          <p className={styles.flowSummary}>{step.summary}</p>
          {phase.step === "persist" && <p className={styles.flowSummary}>The worker acknowledges the SQS message after terminal state is committed. Staged archive versions are cleaned up separately, with retry handling for failures.</p>}
        </div>
        <div className={styles.serviceRegister}>
          {(["operational", "planned"] as const).map((readiness) => (
            <section key={readiness}>
              <h3>{readiness === "operational" ? "Runtime integrations" : "Planned capabilities"}</h3>
              {AWS_SERVICES.filter((service) => service.readiness === readiness).map((service) => (
                <details key={service.id}>
                  <summary><span>{service.name}</span><span>{service.roleSummary}</span></summary>
                  <p>{service.implementationNote}</p>
                  <p>{service.boundaryDetail}</p>
                </details>
              ))}
            </section>
          ))}
        </div>
      </div>
    </section>
  );
}
