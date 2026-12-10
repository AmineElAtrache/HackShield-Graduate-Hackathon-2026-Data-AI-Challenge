"use client";

import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";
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
  currency?: "EUR" | "MAD";
  corroborated?: boolean;
  turn_id: number;
  quote: string;
}

export interface ExchangeRate {
  mad_per_eur: string;
  date: string;
  source: string;
}

export interface AmbiguousAmountUnit {
  turn_id: number;
  quote: string;
}

function seconds(ms: number): string {
  const total = Math.floor(ms / 1000);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

function factLabel(fact: StatementFact): string {
  if (fact.kind === "amount_cents") {
    const amount = `amount ${fact.currency ?? "EUR"} ${(Number(fact.value) / 100).toFixed(2)}`;
    return fact.corroborated === false ? `${amount} (unconfirmed)` : amount;
  }
  if (fact.kind === "incident_date" && typeof fact.value === "string" && fact.value.startsWith("--")) {
    const [month, day] = fact.value.slice(2).split("-").map(Number);
    const date = new Date(Date.UTC(2000, month - 1, day));
    const display = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", timeZone: "UTC" }).format(date);
    return `incident date ${display} (year unconfirmed)`;
  }
  return `${words(fact.kind)} ${words(String(fact.value))}`;
}

function DateCheck({ runId, revision, turnId }: { runId: string; revision: number; turnId: number }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const button = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    const date = button?.value === "unclear" ? null : new FormData(form).get("date");
    setBusy(true);
    try {
      const response = await fetch("/api/reviews/" + encodeURIComponent(runId) + "/voice-date", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_revision: revision, turn_id: turnId, heard_date: date }),
      });
      if (response.ok) {
        setMessage("Date check saved in review history.");
        router.refresh();
      } else if (response.status === 409) {
        setMessage("Another review was saved. Check the latest history before trying again.");
        router.refresh();
      } else {
        setMessage("Could not save this date check.");
      }
    } catch {
      setMessage("Could not reach the local API.");
    } finally {
      setBusy(false);
    }
  }

  return <form className="review-form" onSubmit={save} aria-busy={busy}>
    <label>Date heard in this turn<input type="date" name="date" required disabled={busy} /></label>
    <button type="submit" className="dashboard-outline" disabled={busy}>Record date heard</button>
    <button type="submit" value="unclear" formNoValidate className="dashboard-outline" disabled={busy}>Date still unclear</button>
    {message && <p role="status">{message}</p>}
  </form>;
}

export default function VoiceNote({
  src, status, turns, facts, conflicts, unclearDates, exchangeRate, ambiguousAmounts, runId, revision, formDate,
}: {
  src: string;
  status: string;
  turns: StatementTurn[];
  facts: StatementFact[];
  conflicts: string[];
  unclearDates: number[];
  exchangeRate?: ExchangeRate;
  ambiguousAmounts: AmbiguousAmountUnit[];
  runId: string;
  revision: number | null;
  formDate: string | null;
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
      {exchangeRate ? (
        <p>Compared at {exchangeRate.mad_per_eur} MAD per EUR on {exchangeRate.date} ({exchangeRate.source}).</p>
      ) : facts.some(fact => fact.currency === "MAD") && (
        <p>The voice note quotes dirhams and the claim form uses euros. No comparison was made for those amounts.</p>
      )}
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
      {status !== "transcribed" ? (
        <p>Transcript unavailable · {words(status)}. Play the original recording to check what was said.</p>
      ) : (
        <ol className="history">
          {turns.map((turn) => {
            const cited = facts.filter((fact) => fact.turn_id === turn.turn_id);
            const units = ambiguousAmounts.filter((amount) => amount.turn_id === turn.turn_id);
            return (
              <li key={turn.turn_id}>
                <button type="button" className="dashboard-outline" onClick={() => playTurn(turn)}
                  aria-label={`Play turn ${turn.turn_id} from ${seconds(turn.start_ms)} to ${seconds(turn.end_ms)}`}>
                  {playing === turn.turn_id ? "Playing" : "Play"} {seconds(turn.start_ms)}–{seconds(turn.end_ms)}
                </button>
                <p dir="auto">{turn.text}</p>
                {cited.length ? <small>{cited.map(factLabel).join(" · ")}</small> : null}
                {units.length > 0 && <p>Unclear amount unit <bdi>{units.map(unit => unit.quote).join("، ")}</bdi></p>}
                {unclearDates.includes(turn.turn_id) && <>
                  <p>Unclear incident date. Play this turn and compare it with the claim form{formDate ? " (" + formDate + ")" : ""}.</p>
                  {revision !== null && <DateCheck runId={runId} revision={revision} turnId={turn.turn_id} />}
                </>}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
