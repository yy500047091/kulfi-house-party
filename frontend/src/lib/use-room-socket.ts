"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { roomSocketUrl } from "@/lib/api";
import type { RoomMessage, RoomState } from "@/lib/types";

export function useRoomSocket(roomCode: string, token: string | null) {
  const socketRef = useRef<WebSocket | null>(null);
  const [state, setState] = useState<RoomState | null>(null);
  const [status, setStatus] = useState("Connecting…");
  const [error, setError] = useState("");
  const [lastMessage, setLastMessage] = useState<RoomMessage | null>(null);

  useEffect(() => {
    if (!token) return;
    let stopped = false;
    let socket: WebSocket | null = null;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    let stableTimer: ReturnType<typeof setTimeout> | undefined;
    let attempts = 0;

    const connect = () => {
      if (stopped) return;
      setStatus(attempts ? "Reconnecting…" : "Connecting…");
      socket = new WebSocket(roomSocketUrl(roomCode, token));
      socketRef.current = socket;
      socket.onopen = () => {
        setStatus("Live"); setError("");
        stableTimer = setTimeout(() => { attempts = 0; }, 10000);
      };
      socket.onmessage = (event) => {
        try {
          const message = JSON.parse(String(event.data)) as RoomMessage;
          if (message.type === "PING") {
            if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "PONG" }));
            return;
          }
          setLastMessage(message);
          if (message.type === "STATE_SNAPSHOT" || message.type === "GAME_STATE_UPDATED") {
            setState((previous) => ({ ...previous, ...message, client_received_at: Date.now() } as RoomState));
          }
          if (message.type === "PLAYER_LIST_UPDATED" && message.scores) {
            setState((previous) => previous ? { ...previous, scores: message.scores as RoomState["scores"] } : previous);
          }
          if (message.type === "ERROR") setError(message.detail ?? message.code ?? "The server returned an error.");
          else if (message.type === "ANSWER_ACCEPTED") setState((previous) => previous ? { ...previous, already_answered: true, my_answer: message.option_index as number } : previous);
          else if (message.type === "ROOM_CLOSED") setError("This room was closed by its hosts.");
        } catch { setError("Received an unreadable message from the room server."); }
      };
      socket.onerror = () => setStatus("Connection issue");
      socket.onclose = (event) => {
        if (stopped) return;
        if (stableTimer) clearTimeout(stableTimer);
        setStatus("Offline — trying to reconnect");
        if (event.code === 4403 || event.code === 4404) {
          setError(event.reason || "This room or session is no longer available.");
          setStatus("Unavailable");
          return;
        }
        attempts += 1;
        const base = Math.min(1000 * (2 ** Math.min(attempts, 5)), 30000);
        retryTimer = setTimeout(connect, Math.round(base * (0.75 + Math.random() * 0.5)));
      };
    };
    connect();
    return () => {
      stopped = true;
      if (retryTimer) clearTimeout(retryTimer);
      if (stableTimer) clearTimeout(stableTimer);
      socket?.close();
      socketRef.current = null;
    };
  }, [roomCode, token]);

  const send = useCallback((message: Record<string, unknown>) => {
    const socket = socketRef.current;
    if (socket?.readyState !== WebSocket.OPEN) {
      setError("You are reconnecting. Try that action again when the room is live.");
      return false;
    }
    socket.send(JSON.stringify(message));
    return true;
  }, []);

  return { state, status, error, setError, lastMessage, send };
}
