import Link from "next/link";

export function Shell({ children, theme }: { children: React.ReactNode; theme?: string }) {
  return <main className="shell" data-theme={theme ?? "midnight_neon"}><header className="topbar"><Link className="brand" href="/"><span className="brand-mark">🍨</span><span>Kulfi House Party</span></Link><span className="chip">A little chaos, together</span></header>{children}<p className="footer-note">Made for good friends, loud answers, and one more round.</p></main>;
}

export function Notice({ children, kind = "error" }: { children: React.ReactNode; kind?: "error" | "success" | "info" }) {
  return <div className={`notice ${kind === "error" ? "error" : kind === "success" ? "success" : ""}`} role={kind === "error" ? "alert" : "status"}>{children}</div>;
}
