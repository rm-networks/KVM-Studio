const text = document.querySelector("textarea");
const { vm } = await kvmstudio.ready;

kvmstudio.setTitle(`Notes about ${vm.name}`);
text.value = await kvmstudio.call({ do: "read" });

document.querySelector("button").addEventListener("click", async () => {
  await kvmstudio.call({ do: "write", text: text.value });
  kvmstudio.close();
});
