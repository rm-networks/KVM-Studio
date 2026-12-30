const notes = await kvmstudio.call({ do: "list" });

for (const { name, text } of notes) {
  const note = document.createElement("article");
  const title = document.createElement("h2");
  title.textContent = name;
  note.append(title, text);
  document.body.append(note);
}
if (notes.length === 0) document.body.append("No notes yet: right-click a virtual machine.");
