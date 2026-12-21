## Shared folder rule (buildlock)

This folder is synced between several machines. Before you write or edit
anything under an area (a folder path such as `projects/api`), claim it:

    buildlock claim <area> --by <this-machine-name> --task "<what you are doing>"

- Exit code 0: you hold the claim. Go ahead.
- Exit code 3: another machine holds it. Do NOT write there. Work on
  something else, or wait and retry later. Never delete another machine's
  claim file.
- Use `buildlock check <area> --by <this-machine-name>` to ask without claiming.
- Long task: run `buildlock beat <area> --by <this-machine-name>` now and then.
- When you are done (or stop), run `buildlock release <area> --by <this-machine-name>`.

Replace `buildlock` with `python3 -I /path/to/buildlock.py` if you did not
install it. Machine names come from `BUILDLOCK_MACHINES`; use your own.
