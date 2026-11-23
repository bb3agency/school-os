@echo off
rem SchoolOS Tally agent: install a downloaded, verified update (ADR-0079). Run daily by the
rem scheduled task "SchoolOS\Tally agent update" that the MSI creates (as SYSTEM, because only an
rem administrator can install an MSI); an administrator may also run it from an elevated prompt.
rem It does nothing unless the school switched on automatic updates for this PC and the service
rem has downloaded a release signed with the pinned SchoolOS release key. It only reads the
rem updates folder, verifies the signature, the version (never older) and the SHA-256 again on a
rem private copy, starts the installer and exits. Its log and the kept MSIs are in the apply
rem folder (SYSTEM and Administrators only); the state folder (device key) is never opened.
"%~dp0python\python.exe" -I -m sos_edge_agent.cli --state-dir "%ProgramData%\SchoolOS\TallyAgent-apply" --updates-dir "%ProgramData%\SchoolOS\TallyAgent-updates" apply-update
