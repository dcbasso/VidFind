# Skill script sandbox

Marketplace skills (`SKILL.md` + a `scripts/` folder) may ship code. Running third-party code in the same process as
`web` would hand over the server, so scripts only run in the **`skill-runner`** container, separate and locked down.

## What runs and what does not
- Only `.py` (`python3 -I -B`) and `.sh` (`sh`) scripts from the imported `.zip`. Other types (`.js`, `.rb`…) are listed
  on the review screen and **never executed**.
- Standard library only: no internet, no `pip`. A script that downloads something or calls an API fails, and the model
  is told to do the work itself from the transcript.
- The script sees **only** the request's working folder: the skill files, `transcript.txt` (transcript of the chosen
  video) and `instruction.txt`. The archive, the subtitles and the database **do not exist** inside the runner.
- The model only chooses *which* skill script to run and with which arguments (a list of strings, no shell). There is no
  tool to write new code.

## Isolation layers
| Layer | How |
|---|---|
| Network | `network_mode: none` (only `lo` exists) |
| File system | `read_only: true`; working folder on a 64 MB `tmpfs`, wiped on every run |
| Data | archive, subtitles and SQLite **not mounted**; communication only through the `skill_spool` volume (a mailbox) |
| Identity | the script runs as uid/gid 65534, with no groups; `no-new-privileges` |
| Capabilities | `cap_drop: ALL` + only the *supervisor's* (`SETUID SETGID CHOWN KILL DAC_OVERRIDE FOWNER`); the script loses them when it drops the uid |
| Resources | container: 512 MB, 1 CPU, 64 pids. Script: CPU = timeout, 384 MB memory, 16 processes, 8 MB file, 64 descriptors |
| Time | 20 s per script (max. 60), killed by process group |
| Leftovers | at the end, every process of the script's uid is killed (including any that called `setsid`) |
| Environment | minimal environment variables (nothing inherited: no keys) |
| Output | stdout/stderr truncated at 20 KB; up to 5 result files of 20 KB |

## Trust flow
1. The admin imports the `.zip`. It stays **pending**; script contents are stored (≤ 64 KB each, ≤ 256 KB in total).
2. During review the admin **reads the code** and sees whether the sandbox is active.
3. Activating requires confirming the reading (`confirm_scripts`), and `skill-runner` must be alive (heartbeat);
   otherwise 409.
4. At run time, if `skill-runner` went down, the skill does not run (503) instead of falling back to another mode.
5. If the skill instructions mention a script and the model answers without running it, the server makes it run once
   before accepting the answer (small models make up the script result; measured with `qwen2.5:7b`).

## Testing the isolation (on the test VM)
```bash
python3 scripts/test-sandbox.py
```
Starts the runner with the same flags as the compose file and runs 17 attacks: network (IP and DNS), getting back to
root, reading the spool and `/proc/1`, writing outside the folder, exhausting memory, fork bomb, infinite loop, daemon
with `setsid`, giant file, giant stdout, environment leak and access to the archive/database. An error in the supervisor
itself counts as a failure.

## Known limits
- This is container isolation (namespaces + cgroups + capabilities), not a VM. A kernel/runtime bug may break it; run the
  runner on a host you are willing to risk, or run Docker in rootless/gVisor mode if the risk matters.
- `web` must run as root (or the same uid as the runner) to write to `skill_spool` (mode `0700`).
- No GPU, no extra packages. Skills that depend on libraries do not work here.
- Scripts do not see the video, only the transcript.
