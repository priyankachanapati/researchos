import type { Metadata } from "next";
import { ProjectWorkspace } from "./project-workspace";

export const metadata: Metadata = { title: "Research workspace" };

export default function ProjectPage() {
  return <ProjectWorkspace />;
}
