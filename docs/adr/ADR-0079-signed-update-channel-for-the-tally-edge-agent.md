# ADR-0079: Signed update channel for the Tally edge agent

| Field | Value |
|---|---|
| Status | **Accepted (lead, 2026-11-23; wave F16, lead decision D105, PO to confirm)**. Release gate: a security review of the SYSTEM update task (§5) and the owner creating the release key pair (Release steps) |
| Date | 2026-11-23 |
| Deciders | Lead engineer (wave F16, agent F16-1) |
| Amends / supersedes | Builds the "signed auto-updates" line of docs/10 §13 that ADR-0032 (Proposed) left for later and D69 listed as not built ("no auto-update; a new MSI replaces the old one"). Related: ADR-0032 (trust boundary, device signing), D61 (edge route exposure), D69 (MSI, Authenticode), docs/07 TB9 |

## Context

The Tally agent (`apps/edge-agent`) runs as a Windows service on the school's office PC. Until
now a new version reached a school only when someone with administrator rights downloaded and ran
the new MSI; SchoolOS could only stop an old agent from syncing (`min_agent_version`). Office PCs
are shared, rarely visited by anyone technical, and on patchy internet. A fix that cannot reach
them is a fix the school does not get.

An update channel is also the strongest attack path into the PC: whoever can make the agent
install a file runs code with administrator rights at the school. So the channel must not trust
SchoolOS's servers, the network, the download host or the service account the agent runs as.
Only the release pipeline, which already holds the Authenticode certificate (D69), should be able
to say "install this".

Facts checked 2026-11-23: the service runs as the virtual account `NT SERVICE\SchoolOSTallyAgent`,
which cannot install a per-machine MSI; `cryptography` 50.0.1 is in `uv.lock` (the API's pin)
with abi3 Windows wheels; the agent's existing signed routes (`/api/v1/edge/tally/*`, ADR-0032 §3)
already reach SchoolOS through the ALB rule and the dedicated Caddyfile (D61).

## Decision

1. **Ask through the existing signed edge routes.** After a successful sync, at most once per
   `updates.check_interval_hours` (24, `app/tally/config.yaml`), the agent calls
   `GET /api/v1/edge/tally/release` (device-signed like every agent route; rate window 600 s). The
   answer is the release SchoolOS offers (a signed envelope or `null`), this PC's automatic-update
   switch and the check interval. An update check never stops or delays syncing; a failure is
   logged with a code and tried at the next check.

2. **A signed manifest, a pinned key.** The release pipeline signs a manifest with an **Ed25519**
   key: JSON with `product` (`schoolos-tally-agent`), `version` (the agent's `MAJOR.MINOR.PATCH`),
   `release` (the CalVer tag), `msi_url` (HTTPS, our own release storage, an Authenticode-signed
   `schoolos-tally-agent-<tag>-x64.msi`; an `-unsigned` file is refused), `sha256`, `size` and
   `released_at`. The envelope is `{format: "sos-agent-release-v1", key_id, manifest (base64),
   signature (base64)}`, and the signature covers `"SOS-AGENT-RELEASE-V1\n" + manifest bytes`.
   The public key is **pinned in the agent's code** (`sos_edge_agent/release_keys.py`) and the
   same map is in `app/tally/config.yaml` (`updates.public_keys`; a test keeps them equal). The
   agent MUST verify the signature before it parses any byte of the manifest, and MUST refuse
   unknown fields, another product, a non-HTTPS or credentialed URL and any malformed value. **No
   key is pinned until the owner creates the key pair**; with none, no release is trusted and
   nothing is offered. Adding or rotating a key is a reviewed change shipped in an MSI that schools
   install by hand once.

3. **The private key lives only in the release pipeline.** GitHub environment `production`,
   secret `TALLY_AGENT_RELEASE_SIGNING_KEY` (base64 of the raw 32-byte private key), variables
   `TALLY_AGENT_RELEASE_KEY_ID` and `TALLY_AGENT_DOWNLOAD_BASE_URL`. The release job signs only
   when those are set **and** the MSI was Authenticode-signed, otherwise it skips with a warning
   (as the MSI signing does). The signing tool (`installer/release_manifest.py`) never prints the
   key and checks the envelope against the agent's pinned keys before writing it. It is never in
   the repository; tests generate a throwaway key.

4. **Offering a release is a person's decision.** The envelope (`release.json`, a workflow
   artifact) is copied into `apps/api/app/tally/agent_release.json` in a reviewed change. SchoolOS
   relays it unchanged; it verifies it too, only so that it never offers an envelope agents would
   refuse and can show "update available". It cannot forge one.

5. **Notify only by default; install only when the school says so.** Each device has
   `auto_update` (default `false`; migration `0142_f16_edge`), switched by the school's owner on
   the Tally connector screen (`PUT /api/v1/tally/devices/{id}/auto-update`,
   `tally.device.manage` with step-up, `If-Match`, audited `tally.device.auto_update_changed`).
   - **Off:** the agent records "update available" (`update.toml`, shown by `status`), downloads
     nothing and deletes any earlier download. The office sees "Update available: x.y.z" on the
     screen (`DeviceOut.update_available`), and an administrator installs the MSI by hand.
   - **On:** the service downloads the MSI into `ProgramData\SchoolOS\TallyAgent-updates`
     (HTTPS, no redirects, size cap, SHA-256 on the fly) and keeps it only when the size and hash
     match the signed manifest. Installing needs an administrator, so the MSI creates the
     scheduled task `SchoolOS\Tally agent update` (SYSTEM, daily 03:30) that runs
     `tally-agent-update.cmd`. The task **only reads** the updates folder (bounded reads into a
     private temporary folder; it never writes, moves or deletes there, so a link planted by the
     service account cannot become a privileged write or delete), verifies the signature, the
     version and the hash **again on that private copy**, starts `msiexec /i <copy> /qn
     /norestart` detached and exits. Its log and the kept MSIs are in
     `ProgramData\SchoolOS\TallyAgent-apply` (SYSTEM and Administrators only). The state folder
     with the device key stays closed to SYSTEM, as before.

6. **Never downgrade.** The agent reports, downloads and installs only a strictly newer version;
   the task refuses an equal or older one, and the MSI's MajorUpgrade refuses a downgrade too.

7. **Keep the last version for rollback.** The task keeps the MSI it applied (`installed`) and
   the one before it (`previous`) in the apply folder. Rolling back is manual (README): switch
   automatic updates off, uninstall, install the kept MSI after checking its SHA-256 against the
   release's `.sha256`. Windows Installer rolls back a failed install by itself.

## Consequences

- A fix reaches a school that switched automatic updates on within about a day, without anyone
  at the PC; other schools see "update available" and keep the manual path they have today.
- An attacker needs the release signing key to make an agent install anything. Control of
  SchoolOS's servers, the download host, the network or the service account is not enough: the
  first can withhold a release (agents stay on their version), the others are stopped by the
  signature and hash checks.
- New privileged code: a SYSTEM scheduled task that parses data from a folder the service account
  writes. It is small, bounded and never writes there (§5), but it is the part to review.
- The agent gains one dependency, `cryptography` (already locked for the API; no new package in
  `uv.lock`), and the MSI bundles it with `cffi` and `pycparser`.
- Losing the release key means shipping a new pinned key by MSI to every school by hand; keep it
  offline as well as in the pipeline secret.

## Alternatives considered

- **Authenticode only** (let Windows check the MSI signature): the service cannot install, the
  MSI signature says nothing about the version (downgrade attacks) and verifying it needs
  WinVerifyTrust from Python. Rejected as the only check; it stays as a second layer (the
  manifest names only Authenticode-signed files).
- **TUF / a full update framework:** right for a large fleet, too much for one MSI per release and
  a new dependency. Revisit if the agent ships more often than monthly.
- **Run the service as LocalSystem** so it can install: widens the always-running process to the
  highest privilege for a once-a-month need. Rejected.
- **Install automatically by default:** rejected; a school's office PC also runs its accounts.
  Owner may revisit.

## Release steps

1. Owner, on a trusted PC: `python apps/edge-agent/installer/release_manifest.py keygen --key-id
   rel-2026-1 --out key.txt`; put the private key into the `production` secret, keep an offline
   copy, delete the file.
2. Pin the printed public key in `sos_edge_agent/release_keys.py` and `app/tally/config.yaml`
   (`updates.public_keys`), set the two variables, release, and install that MSI by hand at each
   school once (agents before it trust no key).
3. Upload the MSI and `release.json` to the release storage named in the variable (not built: an
   upload step needs an AWS role, listed in docs/14).
4. To offer a release: copy its `release.json` into `apps/api/app/tally/agent_release.json` in a
   reviewed change.

## Requirements

FR-TALLY-046..060 (docs/03 §3.82).
