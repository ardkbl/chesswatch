"""Settings, stored in config.json next to the package."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .accuracy import LEVELS, loss_for_accuracy

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / "config.json"

OVERLAY_MODES = ("arrow", "squares")
SIDES = ("bottom", "white", "black", "both")
THEME_NAMES = ("warm", "christmas", "simple")
_OUTDATED = {"stockfish_path", "practice_accuracy", "practice_moves"}   # from earlier versions


def _default_threads() -> int:
    """The number of real cores on most PCs. Twice as many did not search deeper."""
    return max(1, (os.cpu_count() or 2) // 2)


class ConfigError(Exception):
    """config.json cannot be used as it is."""


@dataclass
class Config:
    captures_per_second: int = 10
    engine_path: str = ""           # any UCI engine; absolute, or relative to the project
    think_ms: int = 400             # the engine's time per move
    think_ahead: bool = True        # go on thinking until the next move is played
    threads: int = field(default_factory=_default_threads)      # CPU threads for the engine
    hash_mb: int = 256              # memory for the engine
    overlay_mode: str = "arrow"     # one of OVERLAY_MODES
    top_moves: bool = True          # list the three best moves in the window
    accuracy: int = 100             # percent, of the moves shown. 100 is the best move
    theme: str = "warm"             # one of THEME_NAMES
    show_moves_for: str = "bottom"  # one of SIDES; bottom is whoever sits at the bottom

    def check(self) -> None:
        for name, low, high in (("captures_per_second", 1, 30), ("think_ms", 10, 60_000),
                                ("accuracy", min(LEVELS), max(LEVELS)),
                                ("threads", 1, 1024), ("hash_mb", 1, 65_536)):
            value = getattr(self, name)
            if type(value) is not int or not low <= value <= high:
                raise ConfigError(f"{name} must be a whole number from {low} to {high}.")
        for name, choices in (("overlay_mode", OVERLAY_MODES), ("show_moves_for", SIDES),
                              ("theme", THEME_NAMES)):
            if getattr(self, name) not in choices:
                raise ConfigError(f"{name} must be one of: {', '.join(choices)}.")
        for name in ("think_ahead", "top_moves"):
            if not isinstance(getattr(self, name), bool):
                raise ConfigError(f"{name} must be true or false.")
        if not isinstance(self.engine_path, str):
            raise ConfigError("engine_path must be text in quotes.")

    def engine_options(self) -> dict[str, int]:
        return {"Threads": self.threads, "Hash": self.hash_mb}

    def wants_move(self, turn: bool, white_at_bottom: bool) -> bool:
        """Whether to show a move to the side that is to move."""
        if self.show_moves_for == "bottom":
            return turn == white_at_bottom
        return self.show_moves_for == "both" or (self.show_moves_for == "white") == turn

    def loss(self, turn: bool, white_at_bottom: bool) -> int | None:
        """Centipawns that the move to show should give away. None asks for the best move."""
        if self.accuracy == 100 or not self.wants_move(turn, white_at_bottom):
            return None
        return loss_for_accuracy(self.accuracy)

    def set_engine(self, path: Path) -> None:
        """Engines inside the project folder are stored relative to it."""
        inside = path.is_relative_to(ROOT)
        self.engine_path = (path.relative_to(ROOT) if inside else path).as_posix()

    def engine(self) -> Path | None:
        text = self.engine_path.strip()
        return ROOT / Path(text).expanduser() if text else None


def load(path: Path = CONFIG_FILE) -> Config:
    """Read the settings. Missing ones are added to the file with their default."""
    if not path.exists():
        config = Config()
        save(config, path)
        return config
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as error:
        raise ConfigError(f"{path} is not valid JSON: {error}\n"
                          "  In paths, write / or \\\\ instead of a single \\.")
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a JSON object.")
    outdated = _OUTDATED & set(data)
    if "stockfish_path" in data:
        data.setdefault("engine_path", data["stockfish_path"])
    for name in outdated:
        del data[name]
    unknown = set(data) - {f.name for f in fields(Config)}
    if unknown:
        raise ConfigError(f"Unknown setting in {path}: {', '.join(sorted(unknown))}")
    config = Config(**data)
    config.check()
    if outdated or len(data) < len(fields(Config)):
        save(config, path)
    return config


def save(config: Config, path: Path = CONFIG_FILE) -> None:
    config.check()
    path.write_text(json.dumps(asdict(config), indent=2) + "\n", encoding="utf-8")
