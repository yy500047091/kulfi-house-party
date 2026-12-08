"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { QRCodeSVG } from "qrcode.react";
import { Notice, Shell } from "@/components/shell";
import { api, roomStorageKey } from "@/lib/api";
import { useRoomSocket } from "@/lib/use-room-socket";
import type { Phase } from "@/lib/types";
import { useBrowserStorage } from "@/lib/use-browser-storage";
import { useBrowserOrigin } from "@/lib/use-browser-origin";
import { remainingFromServer, useNow } from "@/lib/use-now";

type HostSession = { host_reconnect_token: string; room_code: string; couple_name: string | null; theme: string; host_pass_enabled: boolean };

export default function HostPage() {
  const params = useParams<{ room_code: string }>();
  const roomCode = String(params.room_code).toUpperCase();
  const [accessToken] = useBrowserStorage("kulfi:access_token");
  const [token, setToken] = useBrowserStorage(roomStorageKey(roomCode, "host"));
  const [loadError, setLoadError] = useState("");
  const [copied, setCopied] = useState(false);
  const [hostSession, setHostSession] = useState<HostSession | null>(null);
  const { state, status, error, setError, lastMessage, send } = useRoomSocket(roomCode, token);
  const browserOrigin = useBrowserOrigin();
  const joinUrl = browserOrigin ? `${browserOrigin}/join/${roomCode}` : "";

  useEffect(() => {
    if (!accessToken) return;
    void api<HostSession>(`/rooms/${encodeURIComponent(roomCode)}/host-session`, {}, accessToken)
      .then((session) => { setHostSession(session); setToken(session.host_reconnect_token); })
      .catch((cause) => setLoadError(cause instanceof Error ? cause.message : "Could not open host session."));
  }, [accessToken, roomCode, setToken]);

  const command = useCallback((action: string, extra: Record<string, unknown> = {}) => {
    if (!state) return;
    setError("");
    send({ scope: "host_admin", action, expected_version: state.state_version, ...extra });
  }, [send, setError, state]);

  async function copyCode() {
    try { await navigator.clipboard.writeText(roomCode); setCopied(true); setTimeout(() => setCopied(false), 1600); }
    catch { setError(`Share room code ${roomCode} with your guests.`); }
  }

  const phase: Phase = state?.phase ?? "LOBBY";
  const now = useNow(phase === "QUESTION");
  const remainingMs = state ? remainingFromServer(state.round_end_timestamp, state.server_now, state.client_received_at, now) : 0;
  const eventText = lastMessage?.type === "HYPE_REACTION" ? `${lastMessage.emoji ?? "🔥"} Co-host sent a hype reaction` : lastMessage?.type === "COMMAND_ACK" && lastMessage.idempotent ? "The other host already applied that action; your retry was safely acknowledged." : "";
  const loading = Boolean(accessToken && !hostSession && !loadError);
  const sessionError = loadError || (!accessToken ? "Sign in as either co-host on the home page, then open this room again." : "");

  return <Shell theme={state?.theme ?? hostSession?.theme}>
    <div className="room-hero"><div><span className="eyebrow">Co-host control deck · {hostSession?.couple_name ?? "Party room"}</span><h1 style={{ fontSize: "clamp(38px, 6vw, 60px)" }}>The room is yours.</h1><p className="muted">Two hosts, one shared game. Keep this page open on both host devices.</p></div><div><div className="eyebrow">Room code</div><div className="room-code">{roomCode}</div></div></div>
    {loading && <Notice kind="info">Checking your host access…</Notice>}
    {sessionError && <Notice>{sessionError} <Link href="/" style={{ textDecoration: "underline" }}>Return home</Link></Notice>}
    {!loading && !sessionError && hostSession && <>
      <div className="host-layout">
        <div style={{ display: "grid", gap: 16 }}>
          {(error || eventText) && <Notice kind={error ? "error" : "info"}>{error || eventText}</Notice>}
          <section className="panel"><div className="panel-head"><div><span className="eyebrow">{status} · state v{state?.state_version ?? "—"}</span><h2>{phase.replaceAll("_", " ")}</h2><p>{state?.couple_name ?? hostSession?.couple_name ?? "Your party"} · Round {state ? Math.min(state.round_index + 1, state.total_rounds) : 0} of {state?.total_rounds ?? 0}</p></div><span className="chip">{state?.active_modifiers?.double_points ? "✨ Double points on" : "🎯 Standard scoring"}</span></div>
            {state?.current_question ? <><div className="question">{state.current_question.prompt}</div><ol className="muted">{state.current_question.options.map((option, index) => <li key={`${index}-${option}`} style={{ padding: "5px 0" }}>{option}{state.current_question?.correct_option === index ? " ✓" : ""}</li>)}</ol>{state.current_question.explanation && <p className="muted">{state.current_question.explanation}</p>}</> : <p>Share the room code or QR with guests. Start when everyone is in.</p>}
            {phase === "QUESTION" && <><div className="timer">{(remainingMs / 1000).toFixed(1)}s</div><div className="timer-track"><span style={{ width: `${Math.min(100, (remainingMs / 20000) * 100)}%` }} /></div></>}
            <div className="control-grid">
              {phase === "LOBBY" && <button className="btn" disabled={!state} onClick={() => command("START_GAME")}>Start game</button>}
              {phase === "QUESTION" && <><button className="btn secondary" onClick={() => command("LOCK_QUESTION")}>Lock answers</button><button className="btn" onClick={() => command("REVEAL_ANSWER")}>Reveal answer</button></>}
              {phase === "LOCKED" && <button className="btn" onClick={() => command("REVEAL_ANSWER")}>Reveal answer</button>}
              {phase === "REVEAL" && <button className="btn" onClick={() => command("SHOW_LEADERBOARD")}>Show leaderboard</button>}
              {phase === "LEADERBOARD" && <button className="btn" onClick={() => command("NEXT_QUESTION")}>Next round</button>}
              {(phase === "QUESTION" || phase === "LOBBY") && <><button className="btn secondary" onClick={() => command("TRIGGER_MODIFIER", { modifier: "DOUBLE_POINTS" })}>✨ Double points</button><button className="btn secondary" onClick={() => command("TRIGGER_MODIFIER", { modifier: "COUPLE_VETO" })}>💞 Couple veto</button></>}
              <button className="btn ghost" onClick={() => command("HYPE_REACTION", { reaction_emoji: "🔥" })}>🔥 Hype</button>
            </div>
            {hostSession?.host_pass_enabled && <div className="notice" style={{ marginTop: 14 }}>Host Pass preview is enabled for this room. This is a product concept toggle; payment and entitlement are not connected.</div>}
          </section>
          <section className="panel"><div className="panel-head"><div><span className="eyebrow">Live room</span><h2>Leaderboard</h2></div><span className="chip">{state?.scores.length ?? 0} players</span></div>{state?.scores.length ? state.scores.map((player, index) => <div className="score-row" key={player.player_id}><span>{index + 1}.</span><span>{player.avatar_emoji}</span><strong>{player.nickname}</strong><span className="muted">{player.connected ? "Online" : "Away"}</span><span className="score">{player.score}</span></div>) : <p>Guest scores appear here when players join.</p>}</section>
        </div>
        <aside style={{ display: "grid", alignContent: "start", gap: 16 }}>
          <section className="panel center"><span className="eyebrow">Zero-install join</span><h2>Scan to play</h2><p>Guests can scan the code or enter the room code.</p>{joinUrl && <div className="qr"><QRCodeSVG value={joinUrl} size={190} level="M" /></div>}<div style={{ margin: "15px 0" }} className="room-code">{roomCode}</div><button className="btn secondary" onClick={() => void copyCode()}>{copied ? "Copied!" : "Copy room code"}</button></section>
          <section className="panel"><span className="eyebrow">Connection recovery</span><h3>Both hosts can control the game</h3><p>Each action includes the current state version. If both hosts advance together, the server applies one transition and acknowledges the duplicate safely.</p><p className="muted">Socket: {status}</p></section>
          <Link className="btn ghost center" href="/">← Host dashboard</Link>
        </aside>
      </div>
    </>}
  </Shell>;
}
