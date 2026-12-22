"use client";

import { UserProfile, useUser } from "@clerk/nextjs";
import { useTheme } from "next-themes";
import { useSyncExternalStore } from "react";
import { Check, Monitor, Moon, ShieldCheck, Sun } from "lucide-react";
import { PageHeader } from "@/components/research/page-header";
import { ErrorState } from "@/components/research/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { absoluteTime } from "@/lib/format";
import { useMe } from "@/lib/queries";
import { cn } from "@/lib/utils";

export function SettingsView() {
  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <PageHeader title="Settings" description="Your account, profile and appearance." />
      <Tabs defaultValue="account">
        <TabsList>
          <TabsTrigger value="account">Account</TabsTrigger>
          <TabsTrigger value="profile">Profile & security</TabsTrigger>
          <TabsTrigger value="appearance">Appearance</TabsTrigger>
        </TabsList>
        <TabsContent value="account" className="mt-6">
          <AccountCard />
        </TabsContent>
        <TabsContent value="profile" className="mt-6">
          <UserProfile routing="hash" />
        </TabsContent>
        <TabsContent value="appearance" className="mt-6">
          <AppearanceCard />
        </TabsContent>
      </Tabs>
    </div>
  );
}

function AccountCard() {
  const me = useMe();
  const { user } = useUser();
  // Prefer Clerk's live user data; fall back to the backend copy (synced by webhook / session claims).
  const name = user?.fullName || me.data?.display_name || "—";
  const email = user?.primaryEmailAddress?.emailAddress ?? me.data?.email ?? "—";
  return (
    <Card>
      <CardHeader>
        <CardTitle>ResearchOS account</CardTitle>
        <CardDescription>Your identity comes from your sign-in provider; role and account data come from ResearchOS.</CardDescription>
      </CardHeader>
      <CardContent>
        {me.isError ? (
          <ErrorState error={me.error} onRetry={() => void me.refetch()} />
        ) : me.isPending ? (
          <Skeleton className="h-40" />
        ) : (
          <dl className="divide-y text-sm">
            {[
              ["Name", name],
              ["Email", email],
              [
                "Role",
                <span key="r" className="inline-flex items-center gap-2">
                  <Badge variant={me.data.role === "admin" ? "default" : "secondary"} className="capitalize">
                    {me.data.role}
                  </Badge>
                </span>,
              ],
              ["Member since", absoluteTime(me.data.created_at)],
              ["User ID", <code key="id" className="font-mono text-xs">{me.data.id}</code>],
            ].map(([k, v]) => (
              <div key={String(k)} className="flex flex-col gap-1 py-3 sm:flex-row sm:justify-between">
                <dt className="text-muted-foreground">{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
        )}
        <p className="mt-4 flex gap-2 rounded-lg bg-muted/50 p-3 text-xs leading-relaxed text-muted-foreground">
          <ShieldCheck className="size-4 shrink-0 text-primary" />
          Your projects are visible only to you. They are protected by token verification in the API and by row-level
          security in the database. Your name and email sync from your sign-in provider.
        </p>
      </CardContent>
    </Card>
  );
}

const THEMES = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "System", icon: Monitor },
] as const;

const subscribe = () => () => {};

function AppearanceCard() {
  const { theme, setTheme } = useTheme();
  // The theme is only known on the client; avoid a hydration mismatch.
  const mounted = useSyncExternalStore(subscribe, () => true, () => false);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Theme</CardTitle>
        <CardDescription>Stored in this browser.</CardDescription>
      </CardHeader>
      <CardContent>
        <div role="radiogroup" aria-label="Theme" className="grid max-w-xl grid-cols-3 gap-3">
          {THEMES.map((t) => {
            const selected = mounted && (theme ?? "system") === t.value;
            return (
              <button
                key={t.value}
                type="button"
                role="radio"
                aria-checked={selected}
                onClick={() => setTheme(t.value)}
                className={cn(
                  "relative flex flex-col items-center gap-2 rounded-xl border p-4 text-sm transition-all",
                  selected ? "border-primary ring-1 ring-primary" : "hover:border-foreground/20",
                )}
              >
                {selected && <Check className="absolute top-2 right-2 size-3.5 text-primary" />}
                <t.icon className="size-5" />
                {t.label}
              </button>
            );
          })}
        </div>
      </CardContent>
    </Card>
  );
}
