import type { Metadata } from "next";
import { SynthesisView } from "./synthesis-view";

export const metadata: Metadata = { title: "Synthesis" };

export default function SynthesisPage() {
  return <SynthesisView />;
}
