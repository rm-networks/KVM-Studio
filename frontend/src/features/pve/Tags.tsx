import type { PveVm } from "../../api/client";
import "./Tags.css";

type Tags = PveVm["tags"];

/** The tags of a VM as coloured dots, for a row of the library. */
export function TagDots({ tags }: { tags: Tags }) {
  if (tags.length === 0) return null;
  const names = tags.map((tag) => tag.name).join(", ");
  return (
    <span className="tag-dots" role="img" aria-label={names} title={names}>
      {tags.map((tag) => (
        <span key={tag.name} style={{ background: tag.color }} />
      ))}
    </span>
  );
}

/** The same with their names, in the colours of the server. */
export function TagList({ tags }: { tags: Tags }) {
  return tags.map((tag) => (
    <span key={tag.name} className="tag" style={{ background: tag.color, color: tag.text }}>
      {tag.name}
    </span>
  ));
}
