import { Icon } from "./icons";

export const damageSample = "/damage-sample.webp";

export function DamagePreview({
  source = damageSample,
  variant = "highlight",
  expand,
}: {
  source?: string;
  variant?: "highlight" | "bounds" | "mask" | "plain";
  expand?: () => void;
}) {
  return (
    <div className={"damage-preview damage-preview-" + variant}>
      {/* Local previews can be object URLs selected by the user. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={source} alt={source === damageSample ? "Sample blue car door with a dent and scratches" : "Selected vehicle photo"} />
      {variant !== "plain" ? (
        <div className="damage-annotations" aria-label="Illustrative damage annotations">
          <div className="damage-mark dent-mark"><span>Dent</span></div>
          <div className="damage-mark scratch-mark"><span>Scratches</span></div>
        </div>
      ) : null}
      {expand ? (
        <button className="expand-photo" type="button" aria-label="Expand vehicle photo" onClick={expand}>
          <Icon name="expand" size={17} />
        </button>
      ) : null}
    </div>
  );
}
