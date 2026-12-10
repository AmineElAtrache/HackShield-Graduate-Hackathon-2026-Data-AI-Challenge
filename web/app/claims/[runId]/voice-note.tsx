"use client";

import { useRef, useState } from "react";
import { words } from "../../../lib/contracts";

export interface StatementTurn {
  turn_id: number;
  start_ms: number;
  end_ms: number;
  text: string;
}

export interface StatementFact {
  kind: "incident_date" | "amount_cents" | "event_type";
  value: string | number;
  turn_id: number;
  quote: string;
}

function seconds(ms: number): string {
  const total = Math.floor(ms / 1000);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

function factLabel(fact: StatementFact): string {
  if (fact.kind === "amount_cents") return `amount EUR ${(Number(fact.value) / 100).toFixed(2)}`;
  return `${words(fact.kind)} ${words(String(fact.value))}`;
}

export default function VoiceNote({ src, status, turns, facts, conflicts }: {
  src: string;
  status: string;
  turns: StatementTurn[];
  facts: StatementFact[];
  conflicts: string[];
}) {
  const player = useRef<HTMLAudioElement>(null);
  const stopAt = useRef<number | null>(null);
  const [playing, setPlaying] = useState<number | null>(null);

  function playTurn(turn: StatementTurn) {
    const audio = player.current;
    if (!audio) return;
    audio.currentTime = turn.start_ms / 1000;
    stopAt.current = turn.end_ms / 1000;
    setPlaying(turn.turn_id);
    void audio.play();
  }

  return (
    <section className="panel" aria-labelledby="voice-heading">
      <h2 id="voice-heading">Claimant voice note</h2>
      <p className="field-help">A claimant declaration, transcribed by Muse Voice Transcribe. It is not verified fact.</p>
      {conflicts.length ? (
        <ul className="reasons" aria-label="Statement conflicts">
          {conflicts.map((conflict) => <li key={conflict}>{words(conflict)}</li>)}
        </ul>
      ) : null}
      <audio
        ref={player}
        controls
        preload="metadata"
        src={src}
        onTimeUpdate={(event) => {
          if (stopAt.current !== null && event.currentTarget.currentTime >= stopAt.current) {
            event.currentTarget.pause();
            stopAt.current = null;
            setPlaying(null);
          }
        }}
        onPause={() => setPlaying(null)}
      />
      {status !== "transcribed" ? <p>Transcript unavailable · {words(status)}</p> : (
        <ol className="history">
          {turns.map((turn) => {
            const cited = facts.filter((fact) => fact.turn_id === turn.turn_id);
            return (
              <li key={turn.turn_id}>
                <button type="button" className="dashboard-outline" onClick={() => playTurn(turn)}
                  aria-label={`Play turn ${turn.turn_id} from ${seconds(turn.start_ms)} to ${seconds(turn.end_ms)}`}>
                  {playing === turn.turn_id ? "Playing" : "Play"} {seconds(turn.start_ms)}–{seconds(turn.end_ms)}
                </button>
                <p>{turn.text}</p>
                {cited.length ? <small>{cited.map(factLabel).join(" · ")}</small> : null}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
