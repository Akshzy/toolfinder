import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "Evidence Research Engine",
  description:
    "Evidence-driven AI research engine: plans investigations, gathers sources, resolves entities, verifies claims and produces traceable research briefings.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col bg-zinc-50 text-zinc-900">
        <header className="border-b border-zinc-200 bg-white/80 backdrop-blur sticky top-0 z-40">
          <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3 sm:px-6">
            <Link href="/" className="flex items-center gap-2.5">
              <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-sm font-bold text-white">
                EV
              </span>
              <span className="text-[15px] font-semibold tracking-tight">
                Evidence Research Engine
              </span>
            </Link>
            <nav className="text-[13px] text-zinc-600">
              <Link href="/" className="transition hover:text-indigo-700">
                Research
              </Link>
            </nav>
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
