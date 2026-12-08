"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { Notice, Shell } from "@/components/shell";
import { api, roomStorageKey } from "@/lib/api";
import { useRoomSocket } from "@/lib/use-room-socket";
import type { Phase } from "@/lib/types";
import { remainingFromServer, useNow } from "@/lib/use-now";

type JoinResponse = { player_id: string; nickname: string; avatar_emoji: string; reconnect_token: string; score: number; theme: string };
type RoomSummary = { room_code: string; couple_name: string | null; phase: Phase; player_count: number; joinable: boolean; theme: string };

export default function JoinPage() {
  const params = useParams<{ room_code: string }>();
  const roomCode = String(params.room_code).toUpperCase();
  const [nickname, setNickname] = useState("");
  const [avatar, setAvatar] = useState("🥭");
  const [token, setToken] = useState<string | null>(null);
  const [summary, setSummary] = useState<RoomSummary | null>(null);
  const [pageError, setPageError] = useState("");
  const [joining, setJoining] = useState(false);
  const { state, status, error, setError, lastMessage, send } = useRoomSocket(roomCode, token);

  useEffect(() => {
    void api<RoomSummary>(`/rooms/${encodeURIComponent(roomCode)}`).then((room) => {
      setSummary(room);
      const savedToken = localStorage.getItem(roomStorageKey(roomCode, "guest"));
      const savedName = localStorage.getItem(`${roomStorageKey(roomCode, "guest")}:nickname`);
      if (savedToken && savedName) { setNickname(savedName); void join(savedName, localStorage.getItem(`${roomStorageKey(roomCode, "guest")}:avatar`) ?? "🥭", savedToken); }
    }).catch((cause) => setPageError(cause instanceof Error ? cause.message : "Could not find that room."));
  // Runs once for the room code to restore an existing guest session.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [roomCode]);

  async function join(name: string, emoji: string, oldToken?: string) {
    setJoining(true); setPageError("");
    try {
      const result = await api<JoinResponse>(`/rooms/${encodeURIComponent(roomCode)}/join`, { method: "POST", body: JSON.stringify({ nickname: name, avatar_emoji: emoji, reconnect_token: oldToken || undefined }) });
      const key = roomStorageKey(roomCode, "guest");
      localStorage.setItem(key, result.reconnect_token); localStorage.setItem(`${key}:nickname`, result.nickname); localStorage.setItem(`${key}:avatar`, result.avatar_emoji);
      setNickname(result.nickname); setAvatar(result.avatar_emoji); setToken(result.reconnect_token);
    } catch (cause) { setPageError(cause instanceof Error ? cause.message : "Could not join the room."); }
    finally { setJoining(false); }
  }

  function submitJoin(event: FormEvent) { event.preventDefault(); void join(nickname.trim(), avatar); }
  const phase = state?.phase ?? summary?.phase ?? "LOBBY";
  const now = useNow(phase === "QUESTION");
  const remainingMs = state ? remainingFromServer(state.round_end_timestamp, state.server_now, state.client_received_at, now) : 0;

  const answer = useCallback((optionIndex: number) => {
    if (!state || state.already_answered || phase !== "QUESTION") return;
    setError("");
    send({ scope: "player_submit", action: "SUBMIT_ANSWER", option_index: optionIndex, round_index: state.round_index });
  }, [phase, send, setError, state]);

  return <Shell theme={state?.theme ?? summary?.theme}>
    <section className="panel" style={{ maxWidth: 700, margin: "0 auto" }}>
      {!token ? <><span className="eyebrow">Guest controller · no account needed</span><h1 style={{ fontSize: "clamp(38px, 6vw, 58px)" }}>You’re invited.</h1><p className="muted">{summary?.couple_name ?? "Your hosts"} · Room <strong style={{ color: "var(--gold)" }}>{roomCode}</strong></p>
        {(pageError || summary?.joinable === false) && <div style={{ marginBottom: 14 }}><Notice>{pageError || "This party room has ended."}</Notice></div>}
        <form className="form" onSubmit={submitJoin}><label>Your nickname<input required maxLength={24} minLength={1} value={nickname} onChange={(event) => setNickname(event.target.value)} placeholder="What should we call you?" /></label><label>Pick your vibe<select value={avatar} onChange={(event) => setAvatar(event.target.value)}><option>🥭</option><option>🌶️</option><option>🪩</option><option>🍿</option><option>🧋</option><option>✨</option><option>🐯</option><option>💃</option></select></label><button className="btn" disabled={joining || summary?.joinable === false}>{joining ? "Joining…" : "Join the party"}</button></form>
        <p className="muted" style={{ marginTop: 16 }}>Your reconnect token stays in this browser so you can return if your connection drops.</p>
      </> : <>
        <div className="panel-head"><div><span className="eyebrow">{status} · {state?.role ?? "GUEST"}</span><h2>Hey, {nickname} {avatar}</h2><p>{summary?.couple_name ?? "Kulfi House Party"} · {phase} · Round {state ? state.round_index + 1 : "—"} / {state?.total_rounds ?? "—"}</p></div><span className="chip">{state?.scores.length ?? summary?.player_count ?? 0} in room</span></div>
        {(error || pageError) && <div style={{ marginBottom: 12 }}><Notice>{error || pageError}</Notice></div>}
        {lastMessage?.type === "HYPE_REACTION" && <div style={{ marginBottom: 12 }}><Notice kind="info">{lastMessage.emoji ?? "🔥"} Your hosts are cheering you on!</Notice></div>}
        {phase === "LOBBY" && <div className="notice" style={{ marginBottom: 14 }}>You’re in! The hosts will start the first round shortly.</div>}
        {phase === "QUESTION" && state?.current_question && <>
          <div className="timer">{(remainingMs / 1000).toFixed(1)}s</div><div className="timer-track"><span style={{ width: `${Math.min(100, remainingMs / 200)}%` }} /></div>
          <div className="eyebrow">{state.current_question.round_type.replaceAll("_", " ")}</div><h2 className="question">{state.current_question.prompt}</h2>
          <div className="options">{state.current_question.options.map((option, index) => <button key={`${index}-${option}`} className={`option ${state.my_answer === index ? "selected" : ""}`} disabled={state.already_answered || remainingMs <= 0} onClick={() => answer(index)}><strong>{String.fromCharCode(65 + index)}</strong>　{option}</button>)}</div>
          {state.already_answered && <Notice kind="success">Answer locked in! Sit tight for the reveal.</Notice>}
          {lastMessage?.type === "SUBMISSION_PROGRESS" && <p className="muted">{lastMessage.answered_count ?? 0} players have answered.</p>}
        </>}
        {(phase === "LOCKED" || phase === "REVEAL" || phase === "LEADERBOARD") && state?.current_question && <><div className="eyebrow">{phase === "LOCKED" ? "Answers are locked" : phase === "REVEAL" ? "The answer is…" : "Leaderboard"}</div><h2 className="question">{state.current_question.prompt}</h2>{state.current_question.options.map((option, index) => <div className={`option ${state.current_question?.correct_option === index ? "selected" : ""}`} key={`${index}-${option}`} style={{ margin: "8px 0" }}><strong>{String.fromCharCode(65 + index)}</strong>　{option}{state.current_question?.correct_option === index ? " ✓" : ""}</div>)}{state.current_question.explanation && <p className="muted">{state.current_question.explanation}</p>}<Notice kind="info">The hosts are running the room. Keep this page open for the next round.</Notice></>}
        {phase === "ENDED" && <Notice kind="success">That’s a wrap! Thanks for playing.</Notice>}
        {state?.scores && state.scores.length > 0 && <div style={{ marginTop: 22 }}><span className="eyebrow">Your place</span>{state.scores.slice(0, 5).map((player, index) => <div className="score-row" key={player.player_id}><span>{index + 1}.</span><span>{player.avatar_emoji}</span><strong>{player.nickname}</strong><span className="score">{player.score}</span></div>)}</div>}
      </>}
    </section>
  </Shell>;
}
