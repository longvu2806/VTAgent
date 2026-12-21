// The frame of the sign-in and sign-up pages.
import type { ReactNode } from "react";
import logoDark from "@/assets/logo-dark.png";
import logoLight from "@/assets/logo-light.png";

export function AuthCard({ title, subtitle, children }: { title: string; subtitle: string; children: ReactNode }) {
  return (
    <main className="flex min-h-dvh items-center justify-center bg-muted/40 px-4 py-8">
      <div className="flex w-full max-w-sm flex-col gap-6 rounded-xl border bg-card p-7 shadow-sm">
        <div className="flex flex-col items-start gap-3">
          <img src={logoLight} alt="VTAgent" className="h-8 w-auto dark:hidden" />
          <img src={logoDark} alt="VTAgent" className="hidden h-8 w-auto dark:block" />
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-ink">{title}</h1>
            <p className="text-sm text-muted-foreground">{subtitle}</p>
          </div>
        </div>
        {children}
      </div>
    </main>
  );
}

export function Divider() {
  return (
    <div className="flex items-center gap-3 text-xs text-muted-foreground">
      <span className="h-px flex-1 bg-border" /> hoặc <span className="h-px flex-1 bg-border" />
    </div>
  );
}
