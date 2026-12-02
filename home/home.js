// The site's home page: a program in an editor with Run and Format, and a
// button that opens it in the playground. It is the playground's session, as
// a tour lesson starts it: the compiler loads on the first focus, edit or
// Run, not with the page, so the home page costs no download, and until then
// the output pane shows the output recorded when the page was built. Edits
// are not kept across visits.

import { startSession } from "./playground/session.js";
import { fragmentFor } from "./playground/share.js";

const $ = (id) => document.getElementById(id);
const filesElement = $("files");
const note = $("note");

const session = startSession(
  {
    files: filesElement,
    run: $("run"),
    format: $("format"),
    output: $("output"),
    formatError: $("format-error"),
    state: $("state"),
    note,
  },
  { lazy: true },
);
filesElement.addEventListener("focusin", () => session.load());

const openButton = $("open");
openButton.addEventListener("click", async () => {
  try {
    location.href = `playground/${await fragmentFor(session.files.all())}`;
  } catch (error) {
    note.textContent = `The program could not be opened in the playground: ${error.message}.`;
  }
});
openButton.disabled = false;
