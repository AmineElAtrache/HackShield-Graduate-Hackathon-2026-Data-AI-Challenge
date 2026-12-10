import Image from "next/image";
import { words, type PhotoAttachment, type VisionObservation, type VisionResult } from "../../../lib/contracts";

const visionStatuses: Record<VisionResult["status"], string> = {
  ok: "Vision result available",
  low_quality: "Photo quality is insufficient",
  no_detection: "No damage regions detected",
  timeout: "Vision analysis timed out",
  model_unavailable: "Vision model unavailable",
  extraction_failed: "Vision analysis failed",
};

function ObservationList({ observations }: { observations: VisionObservation[] }) {
  return (
    <ul className="vision-observations">
      {observations.map((observation, index) => (
        <li key={index}>
          {words(observation.vehicle_part)} · {words(observation.damage_type)} · {observation.visible_severity} severity
          <small>{words(observation.strategy)} · {observation.model_version}</small>
        </li>
      ))}
    </ul>
  );
}

export default function PhotoEvidence({ claimPath, photo }: { claimPath: string; photo: PhotoAttachment }) {
  const { vision } = photo;
  const regions = vision?.status === "ok" ? vision.detections : [];
  // Paint larger boxes first so they cannot cover smaller inspection targets.
  const area = ({ bbox_xyxy: [x, y, u, v] }: VisionResult["detections"][number]) => (u - x) * (v - y);
  const paintOrder = [...regions].sort((a, b) => area(b) - area(a));
  const observations = vision?.status === "ok" ? vision.semantic_observations : [];
  const imageNotes = observations.filter(({ region_index }) => region_index === null);
  const source = claimPath + "/attachments/" + encodeURIComponent(photo.attachment_id);

  return (
    <section className="vision-evidence" aria-labelledby="photo-heading">
      <div className="section-heading">
        <h3 id="photo-heading">Vehicle photo</h3>
        {vision ? <span className="vision-profile">Supplied {vision.profile} result</span> : null}
      </div>
      <p className="vision-status">{vision ? visionStatuses[vision.status] : "Vision analysis unavailable"}</p>
      {vision?.quality_reasons.length ? (
        <p className="field-help">{vision.quality_reasons.map(words).join(", ")}</p>
      ) : null}
      <div className="vision-photo-frame">
        <Image src={source} alt="Vehicle photo attached to this claim" width={photo.width} height={photo.height} unoptimized />
        {paintOrder.map(({ region_index, damage_type, bbox_xyxy: [left, top, right, bottom] }) => (
          <a
            key={region_index}
            className="vision-region"
            href={"#vision-region-" + region_index}
            aria-label={`Inspect region ${region_index + 1}: ${words(damage_type)}`}
            style={{
              left: (left * 100) + "%",
              top: (top * 100) + "%",
              width: ((right - left) * 100) + "%",
              height: ((bottom - top) * 100) + "%",
            }}
          >
            <span aria-hidden="true">{region_index + 1}</span>
          </a>
        ))}
      </div>
      {regions.length ? (
        <ol className="vision-regions" aria-label="Damage region details">
          {regions.map((region) => {
            const regionObservations = observations.filter(({ region_index }) => region_index === region.region_index);
            return (
              <li key={region.region_index} id={"vision-region-" + region.region_index}>
                <strong>Region {region.region_index + 1} · {words(region.damage_type)}</strong>
                <p className="field-help">Detector score {region.detector_score.toLocaleString("en", { style: "percent", maximumFractionDigits: 1 })} · {region.model_version}</p>
                {regionObservations.length ? <ObservationList observations={regionObservations} /> : null}
              </li>
            );
          })}
        </ol>
      ) : null}
      {imageNotes.length ? (
        <div className="vision-image-notes">
          <strong>Full-image observations</strong>
          <ObservationList observations={imageNotes} />
        </div>
      ) : null}
    </section>
  );
}
