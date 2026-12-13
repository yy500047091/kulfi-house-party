"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Notice, Shell } from "@/components/shell";
import { api } from "@/lib/api";
import { useBrowserStorage } from "@/lib/use-browser-storage";

type UserAuth = { user: { display_name: string; email: string }; access_token: string };
type Couple = { status: string; couple_name: string | null; invite_code: string | null; partner_a: { display_name: string }; partner_b: { display_name: string } | null };
type Room = { room_code: string; host_reconnect_token: string; couple_name: string | null };
type Deck = { deck_id: string; provider: string; cache_tier: string; excluded_themes_count: number; questions: { prompt: string; round_type: string; options: string[]; correct_option: number | null; explanation: string; theme_tag: string }[]; attached_room_code: string | null };

export default function HomePage() {
  const router = useRouter();
  const [token, setToken] = useBrowserStorage("kulfi:access_token");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [mode, setMode] = useState<"register" | "login">("register");
  const [couple, setCouple] = useState<Couple | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [roomCode, setRoomCode] = useState("");
  const [deck, setDeck] = useState<Deck | null>(null);
  const [attaching, setAttaching] = useState(false);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    void api<Couple>("/couples/me", {}, token)
      .then((result) => { if (!cancelled) setCouple(result); })
      .catch(() => { if (!cancelled) setCouple(null); });
    return () => { cancelled = true; };
  }, [token]);

  async function handleAuth(event: FormEvent) {
    event.preventDefault(); setError(""); setMessage(""); setBusy(true);
    try {
      const path = mode === "register" ? "/users" : "/users/session";
      const body = mode === "register" ? { display_name: name, email } : { email };
      const auth = await api<UserAuth>(path, { method: "POST", body: JSON.stringify(body) });
      setToken(auth.access_token);
      setMessage(`Welcome, ${auth.user.display_name}.`);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not sign in."); }
    finally { setBusy(false); }
  }

  async function createInvite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!token) return; setError(""); setBusy(true);
    const data = new FormData(event.currentTarget);
    try {
      const result = await api<Couple>("/couples/invite", { method: "POST", body: JSON.stringify({ couple_name: String(data.get("couple_name") || ""), profile_traits: { humor_style: "witty", spice_level: "mild", shared_topics: [], indian_pop_culture: true } }) }, token);
      setCouple(result); setMessage(`Invite code: ${result.invite_code}. Share it with your partner.`);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not create invite."); }
    finally { setBusy(false); }
  }

  async function joinInvite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!token) return; setError(""); setBusy(true);
    const data = new FormData(event.currentTarget);
    try {
      const result = await api<Couple>("/couples/join", { method: "POST", body: JSON.stringify({ invite_code: String(data.get("invite_code")).trim().toUpperCase() }) }, token);
      setCouple(result); setMessage(`Paired as ${result.couple_name ?? "a couple"}. You can create your room now.`);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not join invite."); }
    finally { setBusy(false); }
  }

  async function createRoom(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!token) return; setError(""); setBusy(true);
    const data = new FormData(event.currentTarget);
    try {
      const room = await api<Room>("/rooms", { method: "POST", body: JSON.stringify({ theme: String(data.get("theme")), host_pass_enabled: data.get("host_pass") === "on" }) }, token);
      localStorage.setItem(`kulfi:host:${room.room_code}`, room.host_reconnect_token);
      router.push(`/host/${room.room_code}`);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not create room."); }
    finally { setBusy(false); }
  }

  async function generateDeck(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!token) return; setError(""); setBusy(true);
    const data = new FormData(event.currentTarget);
    const topics = String(data.get("topics") ?? "").split(",").map((item) => item.trim()).filter(Boolean).slice(0, 15);
    const lore = String(data.get("couple_lore") ?? "").split("\n").map((item) => item.trim()).filter(Boolean);
    if (lore.length > 12) { setError("Use up to 12 short stories or past answers in one deck."); setBusy(false); return; }
    try {
      const generated = await api<Deck>("/decks/generate", { method: "POST", body: JSON.stringify({ traits: { humor_style: String(data.get("humor_style")), spice_level: String(data.get("spice_level")), shared_topics: topics, indian_pop_culture: data.get("indian_pop_culture") === "on" }, past_answers: lore, round_count: Number(data.get("round_count")) }) }, token);
      setDeck(generated); setMessage(`Deck ready via ${generated.provider}; cache: ${generated.cache_tier}.`);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not generate a deck."); }
    finally { setBusy(false); }
  }

  async function attachReviewedDeck(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!token || !deck) return; setError(""); setAttaching(true);
    const data = new FormData(event.currentTarget);
    const code = String(data.get("attach_room_code") ?? "").trim().toUpperCase();
    try {
      await api(`/decks/${deck.deck_id}/attach/${encodeURIComponent(code)}`, { method: "POST" }, token);
      setDeck({ ...deck, attached_room_code: code });
      setMessage(`Your reviewed Couple Lore Pack is ready in room ${code}.`);
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not attach this deck."); }
    finally { setAttaching(false); }
  }

  return <Shell>
    <section className="hero"><div className="hero-copy"><span className="eyebrow">Your living room, game-show edition</span><h1>Good friends.<br />Bold answers.<br /><span style={{ color: "var(--pink)" }}>One more round.</span></h1><p>Pair up as co-hosts, invite your friends with a room code, and see who knows the group best. Guests join without creating an account.</p></div><div className="hero-art" aria-hidden="true"><span className="scoop">🍨</span></div></section>
    {(error || message) && <div style={{ marginBottom: 16 }}><Notice kind={error ? "error" : "success"}>{error || message}</Notice></div>}
    <div className="grid">
      <section className="panel"><div className="panel-head"><div><span className="eyebrow">Step 1</span><h2>{token ? "Host account" : "Get your host pass"}</h2><p>Create your host account or return with your email.</p></div><span className="chip">🔐 Hosts only</span></div>
        {token ? <div className="form"><div className="notice success">Signed in. Guests do not need accounts.</div><button className="btn ghost" onClick={() => { setToken(null); setCouple(null); setMessage("Signed out on this browser."); }}>Sign out</button></div> : <form className="form" onSubmit={handleAuth}>{mode === "register" && <label>Your name<input required minLength={2} name="display_name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Meera" /></label>}<label>Email<input required type="email" name="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" /></label><button className="btn" disabled={busy}>{busy ? "Working…" : mode === "register" ? "Create host account" : "Sign in"}</button><button type="button" className="btn ghost" onClick={() => setMode(mode === "register" ? "login" : "register")}>{mode === "register" ? "Already registered? Sign in" : "New host? Create account"}</button><small className="muted">Demo note: email login is not password-protected in this learning build. Do not use sensitive personal information.</small></form>}
      </section>
      <section className="panel"><div className="panel-head"><div><span className="eyebrow">Step 2</span><h2>Find your co-host</h2><p>Pair accounts with a six-character invite. You can also create an invite and share it.</p></div><span className="chip">💞 Two hosts</span></div>
        {couple?.status === "ACTIVE" ? <div className="notice success">{couple.couple_name ?? `${couple.partner_a.display_name} & ${couple.partner_b?.display_name ?? "Partner"}`} are paired and ready to host.</div> : <div className="form">{couple?.invite_code && <div className="notice">Your invite code: <strong style={{ letterSpacing: ".15em" }}>{couple.invite_code}</strong> · waiting for your partner</div>}<form className="form" onSubmit={createInvite}><label>Couple name<input name="couple_name" placeholder="e.g. Chai & Chill" /></label><button className="btn secondary" disabled={!token || busy}>Create invite code</button></form><form className="form" onSubmit={joinInvite}><label>Partner’s invite code<input name="invite_code" required maxLength={6} minLength={6} placeholder="A1B2C3" style={{ textTransform: "uppercase", letterSpacing: ".12em" }} /></label><button className="btn secondary" disabled={!token || busy}>Join invite</button></form></div>}
      </section>
      <section className="panel"><div className="panel-head"><div><span className="eyebrow">Step 3</span><h2>Open your party room</h2><p>Pick a room mood. Your partner can co-host from another browser or phone.</p></div><span className="chip">🎛️ Split deck</span></div><form className="form" onSubmit={createRoom}><label>Room theme<select name="theme"><option value="midnight_neon">Midnight Neon</option><option value="bollywood_retro">Bollywood Retro</option><option value="chai_lounge">Chai Lounge</option></select></label><label className="row" style={{ justifyContent: "flex-start" }}><input style={{ width: 18 }} type="checkbox" name="host_pass" /><span>Preview Host Pass toggle</span></label><button className="btn" disabled={!token || couple?.status !== "ACTIVE" || busy}>Create party room</button></form></section>
      <section className="panel"><div className="panel-head"><div><span className="eyebrow">Your signature party pack</span><h2>Couple Lore</h2><p>Turn your shared stories into a room where friends guess how you two would answer.</p></div><span className="chip">✨ Made for your group</span></div><form className="form" onSubmit={generateDeck}><div className="row"><label>Humor<select name="humor_style"><option value="witty">Witty</option><option value="wholesome">Wholesome</option><option value="roast">Roast</option><option value="filmy">Filmy</option></select></label><label>Content filter<select name="spice_level" defaultValue="mild"><option value="clean">Clean</option><option value="mild">Mild</option><option value="spicy">Spicy</option></select></label></div><label>Shared topics<input name="topics" placeholder="food, travel, Bollywood" /></label><label>Inside jokes and past answers <span className="muted">(one per line, up to 12)</span><textarea name="couple_lore" maxLength={2400} placeholder={"The Goa trip where we missed the train\nWho always orders dessert for the table?\nOur most quoted movie line"} /></label><label className="row" style={{ justifyContent: "flex-start" }}><input style={{ width: 18 }} type="checkbox" name="indian_pop_culture" defaultChecked /><span>Mix in Indian pop culture references</span></label><div className="row"><label>Rounds<select name="round_count" defaultValue="6"><option>3</option><option>6</option><option>8</option><option>10</option></select></label><button className="btn secondary" disabled={!token || couple?.status !== "ACTIVE" || busy}>{busy ? "Making your pack…" : "Generate Couple Lore pack"}</button></div><small className="muted">Only include stories you both agree are okay to turn into party questions. Review the generated answers before attaching; the saved deck keeps the resulting questions.</small></form>{deck && <div style={{ marginTop: 18 }}><div className="notice success">{deck.questions.length} rounds · {deck.provider} · {deck.cache_tier} · {deck.attached_room_code ? `live in ${deck.attached_room_code}` : "preview ready — not in the room yet"}</div><div style={{ display: "grid", gap: 10, margin: "14px 0" }}>{deck.questions.map((question, index) => <article className="panel" key={`${index}-${question.prompt}`} style={{ padding: 15 }}><span className="eyebrow">Round {index + 1} · {question.round_type.replaceAll("_", " ")} · {question.theme_tag}</span><h3 style={{ marginTop: 8 }}>{question.prompt}</h3><ol className="muted">{question.options.map((option, optionIndex) => <li key={`${optionIndex}-${option}`}>{option}{question.correct_option === optionIndex ? " ✓ expected answer" : ""}</li>)}</ol><small className="muted">{question.explanation}</small></article>)}</div>{deck.attached_room_code ? <p className="muted">This reviewed pack is attached to room {deck.attached_room_code}.</p> : <form className="row" onSubmit={attachReviewedDeck}><label>Attach approved pack to room<input name="attach_room_code" required minLength={4} maxLength={8} placeholder="Room code" /></label><button className="btn" disabled={attaching || !token}>{attaching ? "Attaching…" : "Approve & add to room"}</button></form>}</div>}</section>
      <section className="panel wide center"><span className="eyebrow">Already invited?</span><h2>Join the fun without an account</h2><p>Enter the 4-character room code your hosts shared.</p><form className="row" style={{ maxWidth: 440, margin: "auto" }} onSubmit={(event) => { event.preventDefault(); const code = roomCode.trim().toUpperCase(); if (code) router.push(`/join/${encodeURIComponent(code)}`); }}><input value={roomCode} onChange={(event) => setRoomCode(event.target.value.toUpperCase())} maxLength={8} placeholder="ROOM CODE" aria-label="Room code" required /><button className="btn">Join room</button></form></section>
    </div>
  </Shell>;
}
