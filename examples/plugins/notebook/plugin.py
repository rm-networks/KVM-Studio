"""Notes about each VM, kept in one file. The windows are in web/."""

import json

from kvmstudio.plugin_api import PluginError


def register(api):
    file = api.data_folder() / "notes.json"

    def read():
        return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}

    def answer(asked, place):
        """What the page sends with kvmstudio.call(), and the VM its window is about."""
        notes = read()
        if asked["do"] == "list":
            return list(notes.values())
        if place.vm is None:
            raise PluginError("Open the notes from the menu of a virtual machine")
        if asked["do"] == "write":
            notes[place.vm.uuid] = {"name": place.vm.name, "text": asked["text"]}
            file.write_text(json.dumps(notes, indent=2), encoding="utf-8")
        return notes.get(place.vm.uuid, {}).get("text", "")

    api.add_window(
        "All Notes", "web/all.html", answer, menu="Notebook", button=True, width=560, height=380
    )
    api.add_window("Notes…", "web/note.html", answer, on="vm", width=460, height=300)
