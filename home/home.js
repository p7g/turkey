// The site's home page: a program in an editor with a Run button. It is the
// playground's session, as a tour lesson starts it, without Format or the
// Types tab: the compiler loads on the first focus, edit or Run, not with the
// page, so the home page costs no download, and until then the output shows
// what the program printed when the page was built. Edits are not kept
// across visits.

import { startSession } from "./playground/session.js";

const $ = (id) => document.getElementById(id);
const filesElement = $("files");

const session = startSession(
  {
    files: filesElement,
    run: $("run"),
    output: $("output"),
    formatError: $("format-error"),
    state: $("state"),
    note: $("note"),
  },
  { lazy: true, types: false },
);
filesElement.addEventListener("focusin", () => session.load());
