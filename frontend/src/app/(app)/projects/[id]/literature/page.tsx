import type { Metadata } from "next";
import { LiteratureView } from "./literature-view";

export const metadata: Metadata = { title: "Literature" };

export default function LiteraturePage() {
  return <LiteratureView />;
}
