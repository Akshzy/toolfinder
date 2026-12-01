import type { Metadata } from "next";
import Link from "next/link";
import { ThemeSwitch } from "@/components/theme-switch";
import "./globals.css";

export const metadata: Metadata = {
  title: "Evidence Research Engine",
  description:
    "Evidence-driven AI research engine: plans investigations, gathers sources, resolves entities, verifies claims and produces traceable research briefings.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="h-full antialiased" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: `(()=>{let t;try{t=localStorage.getItem('evidence-theme')}catch{}document.documentElement.dataset.theme=t==='dark'||t==='light'?t:matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'})()` }} />
      </head>
      <body className="min-h-full flex flex-col bg-zinc-50 text-zinc-900">
        <header className="sticky top-0 z-40 border-b border-zinc-200 bg-white">
          <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3 sm:px-6">
            <Link href="/" className="flex items-center gap-2.5" aria-label="Evidence Research Engine home">
              <svg aria-hidden="true" viewBox="0 0 32 32" className="h-8 w-8 shrink-0 text-zinc-900">
                <path d="M12 5H6v22h6m8-22h6v22h-6" fill="none" stroke="currentColor" strokeWidth="2"/>
                <path d="M13 14h6m-6 4h6" fill="none" stroke="var(--color-indigo-600)" strokeWidth="2"/>
              </svg>
              <span className="font-serif text-2xl leading-none tracking-tight">Evidence</span>
            </Link>
            <ThemeSwitch />
          </div>
        </header>
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6">{children}</main>
        <footer className="border-t border-zinc-200 py-4 text-center text-[11px] text-zinc-400">
          Evidence-driven research — every claim traceable to its source
        </footer>
      </body>
    </html>
  );
}

