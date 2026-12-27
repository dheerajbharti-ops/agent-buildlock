# agent-buildlock [![CI](https://github.com/dheerajbharti-ops/agent-buildlock/actions/workflows/ci.yml/badge.svg)](https://github.com/dheerajbharti-ops/agent-buildlock/actions/workflows/ci.yml)

> **My role:** I build small working systems so I can judge where technology pays off, where it breaks, and where a human approval gate has to stay. I am not applying for software engineering roles.

A small advisory lock so two or more machines working in one file-synced folder do not overwrite each other's work.

Single file, Python standard library only, Python 3.9 or newer.

## Problem

I run AI coding agents on more than one machine. Both work in the same folder, and a file-sync tool keeps that folder identical on both. Sessions on different machines would edit the same area at the same time, and whichever copy synced last won. Work was lost or ended up as conflict copies.

## Why existing answers fell short

- Git branches and merges help when the workspace is a git repository. This folder was not one. It held notes, scripts and generated files.
- A file-sync tool moves files but has no concept of "I am working here, wait".
- Ordinary file locks (`flock` and similar) do not cross machines through a sync tool.

## How it works

An agent claims an *area* (a folder path such as `projects/api`) before it writes there. A claim is one small JSON file in a lock directory inside the synced folder.

- `claim` writes your claim, waits a settle delay so the other machine's sync can deliver any competing claim, then confirms or backs off. The earlier timestamp wins; ties go to the machine listed first.
- `beat` refreshes a claim. `release` removes it. Claims also expire after a TTL in minutes, so a crashed session does not block forever.
- `status` lists live claims. `check` exits 0 if you may write, 3 if the area is held.
- Areas nest: a claim on `projects` blocks `projects/api`, and the reverse.
- Each machine writes and deletes only its own claim files, so the sync tool never has two writers for one file.

```
machine A                  synced folder                  machine B
claim projects/api  --->   locks/projects_api__alpha.json
                           (settle delay, sync delivers)  <--- claim projects/api
                           earlier claim wins             later claim backs off, exit 3
release projects/api --->  claim file removed
```

## Quick start (5 minutes, one machine)

Prerequisites: Python 3.9 or newer. Nothing to pip install.

```
$ python3 --version
$ sh examples/demo.sh
```

The demo simulates two machines (`alice`, `bob`) in a temp directory: alice claims, bob is refused with exit 3, alice releases, bob claims. It takes a few seconds and ends with `DEMO OK`.

To try it by hand:

```
$ export BUILDLOCK_DIR="$PWD/locks" BUILDLOCK_MACHINES=alice,bob
$ python3 -I buildlock.py claim projects/api --by alice --task "try it" --settle 1
$ python3 -I buildlock.py check projects/api --by bob ; echo $?
$ python3 -I buildlock.py release projects/api --by alice
```

Optional install as a command: `pipx install .` (or `pip install .`), then use `buildlock` instead of `python3 -I buildlock.py`.

## Deploy on two machines

Prerequisites: Python 3.9+ on both machines, and a folder that both see, kept identical by any file-sync tool or a shared drive. Nothing to pip install.

1. Pick the synced folder and put the script inside it, so both machines get the same copy:

```
$ cp buildlock.py /path/to/synced/folder/
$ mkdir -p /path/to/synced/folder/locks
```

2. Choose one name per machine, the same list in the same order on both (the first name wins ties). Set the environment on each machine, for example in a shell profile.

On machine 1:

```
$ export BUILDLOCK_DIR=/path/to/synced/folder/locks
$ export BUILDLOCK_MACHINES=alpha,beta
```

On machine 2, set the same two variables. Pass your own name with `--by` (alpha on machine 1, beta on machine 2). `BUILDLOCK_DIR` and `BUILDLOCK_MACHINES` are the only variables the tool reads; the paths may differ per machine as long as both point at the synced `locks` folder.

3. Tell your agents to use it. Paste `examples/AGENTS-snippet.md` into the agent instructions file in that folder (AGENTS.md, CLAUDE.md or similar). In short: claim before writing, exit 3 means held (do not write), release when done.

```
$ cat examples/AGENTS-snippet.md >> /path/to/synced/folder/AGENTS.md
```

4. Verify. On machine 1:

```
$ python3 -I /path/to/synced/folder/buildlock.py claim test/area --by alpha --task "verify" --ttl 5
```

Wait for the sync, then on machine 2:

```
$ python3 -I /path/to/synced/folder/buildlock.py check test/area --by beta ; echo $?
```

Expect `HELD by alpha` and `3`. Release on machine 1 (`release test/area --by alpha`), and after the sync, machine 2 prints `0`. If it stays `0` while the claim is held, the lock folder is not syncing or the machine lists differ.

5. Uninstall: delete the script and the locks folder.

```
$ rm -rf /path/to/synced/folder/buildlock.py /path/to/synced/folder/locks
```

Windows: use Git Bash (the commands above work as written) or PowerShell with the `py` launcher:

```
PS> $env:BUILDLOCK_DIR = "C:\synced\locks"; $env:BUILDLOCK_MACHINES = "alpha,beta"
PS> py -3 -I buildlock.py claim projects/api --by alpha --task "edit"
```

`examples/demo.sh` needs a POSIX shell (Git Bash works).

## Usage

Machine names and lock directory come from flags or environment. Defaults are `alpha,beta` and `./locks`. All machines must use the same machine list in the same order.

```
$ export BUILDLOCK_DIR=/path/to/synced/folder/locks
$ export BUILDLOCK_MACHINES=alpha,beta
$ python3 -I buildlock.py claim projects/api --by alpha --task "refactor handlers" --ttl 90
CLAIMED projects/api  refactor handlers
$ python3 -I buildlock.py check projects/api/tests --by beta ; echo $?
HELD by alpha: projects/api  refactor handlers
3
$ python3 -I buildlock.py status
alpha    projects/api                                  until 14:30  refactor handlers
$ python3 -I buildlock.py release projects/api --by alpha
```

Exit codes: 0 ok, 3 held by another machine, 2 bad input. A claim file contains the area, machine name, task text and timestamps. It records no hostname.

## Limits

- Advisory only. It protects nothing unless every agent calls it first.
- It assumes the two clocks are roughly in step. Large clock skew can pick the wrong winner.
- The settle delay is a heuristic. If sync takes longer than the delay, two claims can both be confirmed. Raise `--settle` for slow links.
- Only one sync tool's conflict-copy naming (`.sync-conflict-`) is recognised and skipped. Other tools' conflict copies are not.
- Areas that differ only in punctuation (`a/b`, `a_b`, `a b`) share one claim file name. Pick distinct area names.
- Not a distributed lock service, and it does not try to be.
- Keep the lock directory out of version control (see `.gitignore`).

## Tests

Unit tests plus an end-to-end test of `examples/demo.sh`, run against temporary directories only:

```
$ python3 -I -B -m unittest discover -s tests
```

## What I learned

- Make each claim file single-writer. A claim file cannot conflict in the sync tool because only one machine ever writes it.
- Expiry matters as much as the lock. A lock with no TTL turns a crashed session into an outage.
- A short settle delay costs seconds and is meant to cover normal sync lag, but it is a heuristic, not a guarantee.

