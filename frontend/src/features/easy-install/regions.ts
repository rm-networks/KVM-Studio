/** The region of this list closest to the language of the browser. */
export function ownRegion(regions: string[]): string {
  const own = navigator.language;
  return (
    regions.find((r) => r === own) ??
    regions.find((r) => r.startsWith(`${own.slice(0, 2)}-`)) ??
    "en-US"
  );
}
