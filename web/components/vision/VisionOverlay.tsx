"use client";

import { useState } from "react";

export type VisionRegion = {
  evidenceId: string;
  bbox: readonly [number, number, number, number];
  label: string;
  confidence: number;
  source: string;
};

type Props = {
  imageUrl: string;
  width: number;
  height: number;
  regions: readonly VisionRegion[];
  status: string;
  profile: "live" | "fixture" | "replay";
};

type VisionResult = Pick<Props, "status" | "profile"> & {
  width: number | null;
  height: number | null;
  detections: ReadonlyArray<{
    region_id: string;
    bbox_xyxy: VisionRegion["bbox"];
    label: string;
    confidence: number;
  }>;
  evidences: ReadonlyArray<{
    evidence_id: string;
    source_ref: string;
    attributes: { region_id?: string; bbox_xyxy?: VisionRegion["bbox"] };
  }>;
};

/** Mount an adapter response with the authorized URL for its oriented image. */
export function VisionResultOverlay({ result, imageUrl }: { result: VisionResult; imageUrl: string }) {
  if (!result.width || !result.height) return <p role="status">{result.profile} · {result.status}</p>;
  const regions = result.detections.flatMap(hit => {
    const evidence = result.evidences.find(e => e.attributes.region_id === hit.region_id && e.attributes.bbox_xyxy);
    return evidence ? [{ evidenceId: evidence.evidence_id, bbox: hit.bbox_xyxy, label: hit.label,
      confidence: hit.confidence, source: evidence.source_ref }] : [];
  });
  return <VisionOverlay imageUrl={imageUrl} width={result.width} height={result.height}
    regions={regions} status={result.status} profile={result.profile} />;
}

/** imageUrl is an authorized reviewer URL for the EXIF-oriented source. */
export default function VisionOverlay({ imageUrl, width, height, regions, status, profile }: Props) {
  const [selectedId, select] = useState<string>();
  const visible = regions.filter(({ bbox: [x, y, u, v] }) =>
    0 <= x && x < u && u <= 1 && 0 <= y && y < v && v <= 1);
  const selected = visible.find(region => region.evidenceId === selectedId);
  return (
    <figure>
      <figcaption>{profile} · {status}</figcaption>
      <div style={{ position: "relative", maxWidth: width, aspectRatio: width + "/" + height }}>
        <img src={imageUrl} alt="Vehicle submitted for damage review" width={width} height={height}
          style={{ display: "block", width: "100%", height: "100%" }} />
        {visible.map(({ evidenceId, bbox: [x,y,u,v], label }, index) => (
          <button key={evidenceId} type="button" aria-label={`Inspect region ${index + 1}, ${label}`}
            aria-pressed={selectedId === evidenceId} onClick={() => select(evidenceId)}
            style={{ position: "absolute", left: x*100+"%", top: y*100+"%", width: (u-x)*100+"%",
              height: (v-y)*100+"%", border: "2px solid " + (selectedId === evidenceId ? "#ffae00" : "#00d8ff"),
              cursor: "pointer", background: "transparent", boxShadow: "0 0 0 1px #111", padding: 0 }} />
        ))}
      </div>
      {visible.length > 0 && <select aria-label="Inspect image evidence" value={selected?.evidenceId ?? ""}
        onChange={event => select(event.target.value)}>
        <option value="">Select a region</option>
        {visible.map((r,i) => <option key={r.evidenceId} value={r.evidenceId}>{i+1}. {r.label}</option>)}
      </select>}
      {selected && <p aria-live="polite">{selected.label} · model score {selected.confidence.toFixed(2)}
        <br />{selected.source} · {selected.evidenceId}</p>}
    </figure>
  );
}
