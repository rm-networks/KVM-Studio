/** A name the library accepts, from one that comes from anywhere, not taken yet. */
export function freeName(wanted: string, taken: string[]): string {
  const plain =
    wanted
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[^A-Za-z0-9 ._-]+/g, "-")
      .replace(/^[-. ]+|[-. ]+$/g, "")
      .slice(0, 56) || "vm";
  let name = plain;
  for (let i = 2; taken.includes(name); i++) name = `${plain}-${i}`;
  return name;
}
