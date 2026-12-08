export type Phase = "LOBBY" | "QUESTION" | "LOCKED" | "REVEAL" | "LEADERBOARD" | "ENDED";
export type Question = { id: string; round_type: string; prompt: string; options: string[]; correct_option?: number | null; explanation?: string; theme_tag: string };
export type Score = { player_id: string; nickname: string; avatar_emoji: string; score: number; connected: boolean };
export type RoomState = {
  type: string; role: "HOST_A" | "HOST_B" | "GUEST"; participant_id: string; room_code: string;
  phase: Phase; state_version: number; round_index: number; total_rounds: number; remaining_ms: number;
  current_question: Question | null; scores: Score[]; already_answered: boolean; my_answer?: number | null;
  reveal_data?: Record<string, unknown> | null; active_modifiers?: Record<string, boolean>;
  theme?: string; couple_name?: string | null; round_end_timestamp?: string | null; server_now?: string; client_received_at?: number;
};
export type RoomMessage = Partial<RoomState> & { type: string; scope?: string; code?: string; detail?: string; action?: string; applied?: boolean; idempotent?: boolean; emoji?: string; answered_count?: number; total_players?: number; option_index?: number };
