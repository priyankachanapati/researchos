import type { Metadata } from "next";
import { ClerkProvider } from "@clerk/nextjs";
import { shadcn } from "@clerk/ui/themes";
import { Geist_Mono, Newsreader, Urbanist } from "next/font/google";
import { AppProviders } from "@/components/providers/app-providers";
import "./globals.css";

// Urbanist: interface and headlines. Newsreader: research prose. Geist Mono: code only.
const urbanist = Urbanist({ variable: "--font-urbanist", subsets: ["latin"] });
const newsreader = Newsreader({
  variable: "--font-newsreader",
  subsets: ["latin"],
  axes: ["opsz"],
  style: ["normal", "italic"],
});
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: { default: "ResearchOS: agentic AI for scientific research", template: "%s | ResearchOS" },
  description:
    "Specialised AI agents take a research question from literature review to a reproducible, cited report — with human approval at every critical step.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <ClerkProvider
      // The shadcn theme fills fields with --input (our border tone); paper reads as a recessed field.
      appearance={{ theme: shadcn, variables: { colorInput: "var(--background)" } }}
    >
      <html
        lang="en"
        suppressHydrationWarning
        className={`${urbanist.variable} ${newsreader.variable} ${geistMono.variable} h-full antialiased`}
      >
        <body className="flex min-h-full flex-col">
          <AppProviders>{children}</AppProviders>
        </body>
      </html>
    </ClerkProvider>
  );
}
