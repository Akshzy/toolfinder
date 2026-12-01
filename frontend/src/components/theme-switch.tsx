"use client";

export function ThemeSwitch() {
  function toggle() {
    const root = document.documentElement;
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    root.dataset.theme = next;
    try {
      localStorage.setItem("evidence-theme", next);
    } catch {
      // The switch still works when browser storage is unavailable.
    }
  }

  return (
    <button type="button" className="rounded-md border border-zinc-300 px-3 py-1.5 text-sm text-zinc-700 hover:bg-zinc-100"
      aria-label="Toggle light and dark appearance" onClick={toggle}>
      <span className="[[data-theme=dark]_&]:hidden">Dark mode</span>
      <span className="hidden [[data-theme=dark]_&]:inline">Light mode</span>
    </button>
  );
}
