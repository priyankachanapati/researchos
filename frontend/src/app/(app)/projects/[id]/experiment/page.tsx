import type { Metadata } from "next";
import { ExperimentView } from "./experiment-view";

export const metadata: Metadata = { title: "Experiment" };

export default function ExperimentPage() {
  return <ExperimentView />;
}
