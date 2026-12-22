import type { Metadata } from "next";
import { PlanView } from "./plan-view";

export const metadata: Metadata = { title: "Research plan" };

export default function PlanPage() {
  return <PlanView />;
}
