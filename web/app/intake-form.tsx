"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { fixtureIds } from "../lib/contracts";
import { DamagePreview, damageSample } from "./damage-preview";
import { Icon } from "./icons";

const acceptedImages = new Set(["image/jpeg", "image/png", "image/webp"]);
const fileLimits = { photo: 10 * 1024 * 1024, estimate: 5 * 1024 * 1024, vision: 32 * 1024, audio: 5 * 1024 * 1024 };
type FileKind = keyof typeof fileLimits;
const wavHelp = "Convert it with: ffmpeg -i note.m4a -ac 1 -ar 24000 -c:a pcm_s16le note.wav";

const inputErrors: Record<number, string> = {
  413: "An attachment exceeds the upload limit.",
  415: "Choose a supported photo, PDF estimate, WAV voice note, or vision JSON file.",
  422: "Check the selected claim and attached files, then try again.",
};

const attachmentErrors: Record<string, string> = {
  intake_in_progress: "This submission is already running. Try again in a moment to open the saved claim.",
  idempotency_key_reused: "The previous submission had different details. Submit this claim again.",
  wav_required: "The voice note must be a WAV file. " + wavHelp,
  wav_pcm_required: "The voice note must be uncompressed PCM. " + wavHelp,
  wav_format_unsupported: "The voice note must be mono 16-bit PCM at 16 or 24 kHz. " + wavHelp,
  audio_too_long: "Choose a voice note of at most 2 minutes.",
  audio_too_large: "Choose a voice note up to 5 MB.",
  audio_empty: "The voice note contains no audio.",
  animated_photo_unsupported: "Choose a still vehicle photo.",
  invalid_photo: "This file could not be read as a vehicle photo.",
  photo_dimensions_too_large: "Choose a photo up to 10,000 pixels on either side and 20 megapixels.",
  photo_type_mismatch: "The photo contents do not match its file type.",
  invalid_vision_result: "The vision JSON does not match the VisionResult v1 format.",
  vision_reference_mismatch: "The vision result IDs do not match the submitted IDs.",
  vision_dimensions_mismatch: "The vision result dimensions do not match this photo.",
  vision_image_mismatch: "This photo does not match the file used to generate the vision result.",
  vision_photo_required: "Choose the vehicle photo for this vision result.",
};

function fileKind(file: File): FileKind | undefined {
  if (file.type === "application/pdf" || /\.pdf$/i.test(file.name)) return "estimate";
  if (file.type === "application/json" || /\.json$/i.test(file.name)) return "vision";
  if (acceptedImages.has(file.type) || /\.(jpeg|jpg|png|webp)$/i.test(file.name)) return "photo";
  if (/^audio\/(x-)?wav(e)?$/.test(file.type) || /\.wav$/i.test(file.name)) return "audio";
}

function visionReferences(raw: string): { vision_run_id: string; vision_attachment_id: string } {
  let vision: unknown;
  try {
    vision = JSON.parse(raw);
  } catch {
    throw new Error("The vision result is not valid JSON.");
  }
  if (!vision || typeof vision !== "object" ||
    !("schema_version" in vision) || vision.schema_version !== 1 ||
    !("run_id" in vision) || typeof vision.run_id !== "string" ||
    !("attachment_id" in vision) || typeof vision.attachment_id !== "string") {
    throw new Error("Choose a VisionResult v1 JSON file with run and attachment IDs.");
  }
  return { vision_run_id: vision.run_id, vision_attachment_id: vision.attachment_id };
}

export default function IntakeForm({ fixtureId }: { fixtureId?: string }) {
  const router = useRouter();
  const fileInput = useRef<HTMLInputElement>(null);
  const photoDialog = useRef<HTMLDialogElement>(null);
  const retry = useRef<{ key: string; fixture: FormDataEntryValue | null; files: (File | null)[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const [estimate, setEstimate] = useState<File | null>(null);
  const [vision, setVision] = useState<File | null>(null);
  const [audio, setAudio] = useState<File | null>(null);
  const [previewPhoto, setPreviewPhoto] = useState<{ file: File; url: string } | null>(null);

  useEffect(() => {
    if (!photo) return;
    const url = URL.createObjectURL(photo);
    setPreviewPhoto({ file: photo, url });
    return () => URL.revokeObjectURL(url);
  }, [photo]);

  function chooseFiles(files: FileList | null) {
    if (!files?.length || busy) return;
    setError("");
    const selected: Partial<Record<FileKind, File>> = {};
    for (const file of files) {
      const kind = fileKind(file);
      if (!kind) {
        setError(/\.(m4a|mp3|ogg|opus|aac|webm)$/i.test(file.name) ?
          "Voice notes must be WAV files. " + wavHelp : "Choose JPG, PNG, WEBP, PDF, WAV, or JSON files.");
        return;
      }
      if (selected[kind]) {
        setError("Choose at most one photo, one PDF estimate, one voice note, and one vision result.");
        return;
      }
      if (file.size === 0 || file.size > fileLimits[kind]) {
        setError(kind === "photo" ? "Choose a photo up to 10 MB." :
          kind === "estimate" ? "Choose a PDF estimate up to 5 MB." :
          kind === "audio" ? "Choose a voice note up to 5 MB." : "Choose a vision JSON file up to 32 KB.");
        return;
      }
      selected[kind] = file;
    }
    if (selected.photo) setPhoto(selected.photo);
    if (selected.estimate) setEstimate(selected.estimate);
    if (selected.audio) setAudio(selected.audio);
    if (selected.vision || (selected.photo && photo)) setVision(selected.vision ?? null);
  }

  async function evaluate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    const fields = new FormData(event.currentTarget);
    const payload = { fixture_id: fields.get("fixture_id") };

    try {
      const files = [estimate, photo, vision, audio];
      if (retry.current?.fixture !== payload.fixture_id || !files.every((file, index) => retry.current?.files[index] === file)) {
        retry.current = { key: crypto.randomUUID(), fixture: payload.fixture_id, files };
      }
      const headers = { "Idempotency-Key": retry.current.key };
      let response: Response;
      if (vision && !photo) throw new Error("Choose the vehicle photo for this vision result.");
      if (estimate || photo || audio) {
        const upload = new FormData();
        const visionJson = vision ? await vision.text() : undefined;
        const references = visionJson === undefined ? {} : visionReferences(visionJson);
        upload.set("claim_json", JSON.stringify({ ...payload, ...references }));
        if (estimate) upload.set("estimate", estimate);
        if (photo) upload.set("photo", photo);
        if (audio) upload.set("audio", audio);
        if (visionJson !== undefined) upload.set("vision_json", visionJson);
        response = await fetch("/api/claims/upload", { method: "POST", headers, body: upload });
      } else {
        response = await fetch("/api/claims", {
          method: "POST",
          headers: { ...headers, "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
      }
      if (!response.ok) {
        const body = await response.json().catch(() => null) as { detail?: { code?: string } } | null;
        const code = body?.detail?.code;
        if (code === "idempotency_key_reused") retry.current = null;
        throw new Error((code && attachmentErrors[code]) ||
          inputErrors[response.status] || "Evaluation failed. Check that the local API is running.");
      }
      const runId = response.headers.get("X-Run-Id") ?? response.headers.get("Location")?.split("/").pop();
      if (!runId) throw new Error("The API did not return a saved run identifier.");
      router.push("/claims/" + encodeURIComponent(runId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not evaluate this claim.");
      setBusy(false);
    }
  }

  const preview = previewPhoto && previewPhoto.file === photo ? previewPhoto.url : damageSample;
  const previewVariant = preview === damageSample ? "highlight" : "plain";

  return (
    <form className="dashboard-intake" onSubmit={evaluate} aria-busy={busy}>
      <div className="upload-preview-grid">
        <div
          className="dashboard-dropzone"
          onDragOver={(event) => event.preventDefault()}
          onDrop={(event) => { event.preventDefault(); chooseFiles(event.dataTransfer.files); }}
        >
          <Icon name="upload" size={60} className="upload-cloud" />
          <p className="drop-title">Drag &amp; drop your image</p>
          <p>or</p>
          <input
            ref={fileInput}
            className="sr-only"
            type="file"
            aria-label="Claim evidence files"
            accept="image/jpeg,image/png,image/webp,application/pdf,application/json,audio/wav,.jpg,.jpeg,.png,.webp,.pdf,.json,.wav"
            multiple
            tabIndex={-1}
            onChange={(event) => { chooseFiles(event.target.files); event.target.value = ""; }}
          />
          <button className="button primary choose-file" type="button" disabled={busy} onClick={() => fileInput.current?.click()}>Choose File</button>
          <p className="accepted-files">JPG, PNG, WEBP · Max 10 MB</p>
          <p className="accepted-files">Optional PDF estimate, WAV voice note and vision JSON</p>
          <div className="intake-run-row">
            <select aria-label="Synthetic claim" name="fixture_id" defaultValue={fixtureIds.find((item) => item === fixtureId) ?? fixtureIds[0]} disabled={busy}>
              {fixtureIds.map((id) => <option key={id} value={id}>{id}</option>)}
            </select>
            <button className="button primary" type="submit" disabled={busy}>{busy ? "Evaluating…" : "Run evaluation"}</button>
          </div>
        </div>
        <DamagePreview source={preview} variant={previewVariant} expand={() => photoDialog.current?.showModal()} />
      </div>
      {estimate ? <p className="intake-note">PDF estimate selected · {estimate.name} <button type="button" disabled={busy} onClick={() => setEstimate(null)}>Remove estimate</button></p> : null}
      {photo ? <p className="intake-note">Photo selected · {photo.name} <button type="button" disabled={busy} onClick={() => { setPhoto(null); setVision(null); }}>Remove photo</button></p> : null}
      {audio ? <p className="intake-note">Voice note selected · {audio.name} <button type="button" disabled={busy} onClick={() => setAudio(null)}>Remove voice note</button></p> : null}
      {vision ? <p className="intake-note">Vision JSON selected · {vision.name} <button type="button" disabled={busy} onClick={() => setVision(null)}>Remove vision JSON</button></p> : null}
      {photo && !vision ? <p className="intake-note">Attach the matching vision JSON to include model results.</p> : null}
      {error ? <p role="alert" className="form-error">{error}</p> : null}
      <dialog className="photo-dialog" ref={photoDialog}>
        <div className="photo-dialog-header">
          <strong>Vehicle photo</strong>
          <button type="button" className="dashboard-outline" onClick={() => photoDialog.current?.close()} aria-label="Close vehicle photo"><Icon name="close" size={18} /></button>
        </div>
        <DamagePreview source={preview} variant={previewVariant} />
      </dialog>
    </form>
  );
}
