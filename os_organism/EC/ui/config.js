// MUST be loaded before any other scripts

window.OS_ORGANISM_CONFIG = {
  clientId: "internal_0",

  // THE BUILD MARKER. Bump it in the SAME change that
  // touches any SERVED file under `os_organism/EC/ui/**` (a change confined to
  // `*.md` there leaves every served file unchanged and needs none).
  //
  // Why it exists: this UI is static files served by Caddy straight out of the
  // code root (the worktree on a dev lane, the active release in production),
  // so a changed file is live at the next reload — and a tab left open
  // across an edit keeps running the OLD scripts against the NEW backend, with
  // nothing on screen saying so. The workbench re-fetches THIS file uncached
  // (Refresh, a profile-change token, the tab becoming visible) and compares
  // this string with the one its own page loaded. Different -> the page is old.
  //
  // RELEASE DISCIPLINE, and it is the whole contract:
  //   * one marker for the whole `EC/ui` tree — it says "this UI was rebuilt",
  //     never which file moved, so there is no per-file bookkeeping to forget;
  //   * bump it in the same commit as the change, not afterwards. A commit that
  //     edits a panel and leaves the marker alone is a change no open tab can
  //     detect, which is precisely the failure this replaces;
  //   * the value is OPAQUE and compared for equality only. Date plus a serial
  //     is a convenience for humans reading a diff, not a format anything
  //     parses — never ordered, never subtracted;
  //   * it must CHANGE, not merely grow: a rollback to an older `EC/ui` is also
  //     a stale tab, and an equality test catches it while a comparison would
  //     not;
  //   * an older `config.js` with no marker at all, and a config.js that cannot
  //     be fetched, both read as "nothing to say" and show the operator
  //     nothing. The check may never invent a fault out of its own failure.
  uiBuild: "2026-12-01.11",

  services: {
    router: {
      primary: {
        name: "Router",
        baseUrl: "/router",
        contract: "vnext"
      }
    },
    access: {
      baseUrl: "/access"
    },
    m2: {
      baseUrl: "/m2"
    }
  }
};
