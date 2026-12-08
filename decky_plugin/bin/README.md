# Bundled binaries

## `romm-session-host` — Steam session host

The executable behind the "RomM" Steam tile. When a game is picked, the backend's
`prepare_steam_launch` writes a launch-spec and the frontend `RunGame`s the tile;
Steam launches this script as a tracked game — which is what opens an overlay
session — and it `exec`s the resolved emulator argv in place, so the emulator
inherits that session. `backend.get_session_host_path()` resolves it here.

`decky-build.sh` copies it into the zip and marks it executable. It must stay
`chmod +x`: without it, Play falls back to a direct launch and the Steam overlay
does not work in Gaming Mode.

## `7zz` — moved

A static 7-Zip used to live here but was never packaged, because `decky-build.sh`
did not copy `bin/`. It now lives inside the engine package, as
`engine/romm_sync_engine/bin/<arch>/7zz`, which both builds ship; see the README
there. The note that used to stand here said `.7z` console games load through
RetroArch either way. That only holds for single-file cartridge games: a `.7z`
disc game (PSX `.cue` + `.bin`) failed to launch on any device without a system
7-Zip.
