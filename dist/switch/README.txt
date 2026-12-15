Cars 2 — Nintendo Switch (homebrew)

SD card layout
--------------
sdmc:/switch/cars2-nx/cars2-nx.nro     the program
sdmc:/switch/cars2-nx/cars2.toml       settings
sdmc:/switch/cars2-nx/game_root/       your own extracted disc:
                                        default.xex, assets/, data_xb360/, ...

This package contains no game files. Copy your own extracted disc into
game_root. The NRO reads the game from there and never from the repository.

The log is written next to the NRO. If the game stops early, keep
rex_stderr.log and rex_crash.log and report the last lines.
