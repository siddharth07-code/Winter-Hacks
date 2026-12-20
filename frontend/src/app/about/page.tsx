import type { Metadata } from "next";
import { AboutNarrative } from "@/components/about/about-narrative";
import "lenis/dist/lenis.css";

export const metadata: Metadata = {
  title: "About",
  description:
    "Why Qyphra exists: post-quantum cryptographic discovery, deterministic Policy 1.0 assessment, CycloneDX 1.6 CBOM evidence, and AWS asynchronous architecture.",
};

export default function AboutPage() {
  return <AboutNarrative />;
}
