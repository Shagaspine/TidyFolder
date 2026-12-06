#!/usr/bin/env python3
"""
TidyFolder - Safe, single-folder file organizer with dry-run preview and full undo.

Architecture:
- Core logic (`plan()`, `execute()`, `undo()`, `load_config()`,
  `reset_config_to_defaults()`, `check_requirements()`) has ZERO GUI imports so
  it runs cleanly headless or under pytest anywhere.
- GUI layer (`launch_gui()`) imports `tkinter` lazily and runs execution/undo
  in a background worker thread with progress updates and cancellation.
"""

from __future__ import annotations

import ctypes
import datetime as _dt
import hashlib
import json
import logging
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import threading
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

APP_NAME = "TidyFolder"
APP_VERSION = "1.0.0"
LOG_DIR_NAME = ".tidyfolder_logs"
CONFIG_FILENAME = "config.json"

WINDOWS_RESERVED_NAMES: Set[str] = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}

MULTI_PART_EXTENSIONS: Tuple[str, ...] = (
    "tar.gz",
    "tar.bz2",
    "tar.xz",
    "tar.zst",
)

DEFAULT_CATEGORIES: Dict[str, List[str]] = {
    "Images": [
        "jpg", "jpeg", "png", "gif", "bmp", "webp", "tif", "tiff",
        "heic", "heif", "svg", "ico", "raw", "cr2", "nef", "arw", "dng",
    ],
    "Videos": [
        "mp4", "mov", "avi", "mkv", "wmv", "flv", "webm", "m4v",
        "mpg", "mpeg", "3gp", "mts", "m2ts", "mxf",
    ],
    "Audio": [
        "mp3", "wav", "aac", "flac", "ogg", "m4a", "wma", "aiff", "opus",
    ],
    "Documents": [
        "pdf", "doc", "docx", "txt", "rtf", "odt", "md", "epub",
    ],
    "Spreadsheets": [
        "xls", "xlsx", "csv", "ods", "tsv",
    ],
    "Presentations": [
        "ppt", "pptx", "key", "odp",
    ],
    "Archives": [
        "zip", "rar", "7z", "tar", "gz", "bz2", "xz", "iso", "tar.gz",
    ],
    "Code": [
        "py", "js", "ts", "html", "css", "json", "xml", "yaml", "yml",
        "sql", "sh", "bat", "ps1", "java", "c", "cpp", "cs", "go",
        "rs", "php", "ipynb",
    ],
    "Installers": [
        "exe", "msi", "dmg", "pkg", "apk",
    ],
    "Project Files": [
        "prproj", "aep", "drp", "kdenlive", "blend", "veg", "fcpxml", "mogrt", "prfpset",
    ],
    "Design Files": [
        "psd", "psb", "ai", "indd", "xd", "fig",
    ],
    "Subtitles": [
        "srt", "vtt", "ass", "sbv",
    ],
    "Fonts": [
        "ttf", "otf", "woff", "woff2",
    ],
    "LUTs and Presets": [
        "cube", "3dl", "lut", "look",
    ],
    "Others": [],
}

DEFAULT_CONFIG: Dict[str, object] = {
    "allow_browse": False,
    "confirm_over_files": 500,
    "group_by_date": True,
    "date_source": "modified",  # "modified" or "created"
    "year_format": "%Y",
    "month_format": "%b",
    "max_path_length": 250,
    "categories": DEFAULT_CATEGORIES,
    "skip_extensions": [
        "lnk", "url", "webloc", "desktop",
        "crdownload", "part", "tmp", "download", "opdownload", "partial",
    ],
    "skip_prefixes": ["~$", ".~lock"],
    "skip_exact_names": [
        "Thumbs.db",
        "desktop.ini",
        ".DS_Store",
        "GUI_MANUAL_CHECKLIST.md",
        "LICENSE",
    ],
}


# ---------------------------------------------------------------------------
# Bootstrap & Requirements Check
# ---------------------------------------------------------------------------

def get_tkinter_help_message() -> str:
    sys_name = platform.system().lower()
    if "linux" in sys_name:
        return (
            "tkinter is missing on Linux.\n"
            "Fix: run `sudo apt-get install python3-tk` (Ubuntu/Debian) "
            "or `sudo dnf install python3-tkinter` (Fedora)."
        )
    if "darwin" in sys_name:
        return (
            "tkinter is missing on macOS.\n"
            "Fix: install Python from https://www.python.org/downloads/macos/ "
            "(the official python.org installer includes tkinter) or `brew install python-tk`."
        )
    return (
        "tkinter is missing on Windows.\n"
        "Fix: re-run the Python installer from https://www.python.org and check 'tcl/tk and IDLE'."
    )


def check_requirements(
    extra_packages: Optional[Sequence[str]] = None,
    check_tk: bool = True,
    auto_install: bool = True,
) -> Tuple[bool, List[str]]:
    messages: List[str] = []
    ok = True

    if extra_packages:
        for pkg in extra_packages:
            pkg_clean = pkg.strip()
            if not pkg_clean:
                continue
            mod_name = re.split(r"[<>=!~]", pkg_clean)[0].strip().replace("-", "_")
            try:
                __import__(mod_name)
            except ImportError:
                messages.append(f"Package '{pkg_clean}' is missing. Installing...")
                if not auto_install:
                    ok = False
                    messages.append(f"Run manually: {sys.executable} -m pip install {pkg_clean}")
                    continue
                try:
                    proc = subprocess.run(
                        [sys.executable, "-m", "pip", "install", pkg_clean],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    if proc.returncode != 0:
                        ok = False
                        err_detail = (proc.stderr or proc.stdout or "").strip()
                        messages.append(
                            f"Could not install '{pkg_clean}'. Please run manually:\n"
                            f"  {sys.executable} -m pip install {pkg_clean}\n"
                            f"Details: {err_detail[:300]}"
                        )
                    else:
                        messages.append(f"Installed '{pkg_clean}' successfully.")
                except Exception as exc:
                    ok = False
                    messages.append(
                        f"Failed to run pip for '{pkg_clean}': {exc}\n"
                        f"Please run manually: {sys.executable} -m pip install {pkg_clean}"
                    )

    if check_tk:
        try:
            import tkinter  # noqa: F401
        except ImportError:
            ok = False
            messages.append(get_tkinter_help_message())

    return ok, messages


# ---------------------------------------------------------------------------
# Configuration Management & Validation
# ---------------------------------------------------------------------------

class ConfigValidationError(ValueError):
    """Raised when config.json contains invalid structure or duplicate extensions."""


def _deep_copy_default_config() -> Dict[str, object]:
    return json.loads(json.dumps(DEFAULT_CONFIG))


def validate_config(cfg: Dict[str, object]) -> Dict[str, str]:
    if not isinstance(cfg, dict):
        raise ConfigValidationError("config.json must be a JSON object.")

    categories = cfg.get("categories")
    if not isinstance(categories, dict) or not categories:
        raise ConfigValidationError("'categories' must be a non-empty object in config.json.")

    ext_to_cat: Dict[str, str] = {}
    for cat_name, exts in categories.items():
        if not isinstance(cat_name, str) or not cat_name.strip():
            raise ConfigValidationError("Category names must be non-empty strings.")
        if not isinstance(exts, list):
            raise ConfigValidationError(f"Category '{cat_name}' must map to a list of extensions.")
        for raw_ext in exts:
            if not isinstance(raw_ext, str) or not raw_ext.strip():
                raise ConfigValidationError(f"Invalid extension entry in category '{cat_name}'.")
            norm_ext = raw_ext.strip().lstrip(".").lower()
            if norm_ext in ext_to_cat:
                prev_cat = ext_to_cat[norm_ext]
                raise ConfigValidationError(
                    f"Duplicate extension '.{norm_ext}' found in both '{prev_cat}' and '{cat_name}'. "
                    "Each extension may belong to only ONE category."
                )
            ext_to_cat[norm_ext] = cat_name.strip()

    date_source = str(cfg.get("date_source", "modified")).lower()
    if date_source not in {"modified", "created"}:
        raise ConfigValidationError("'date_source' must be 'modified' or 'created'.")

    return ext_to_cat


def load_config(
    target_dir: Path, create_if_missing: bool = True
) -> Tuple[Dict[str, object], Dict[str, str], Optional[str]]:
    config_path = target_dir / CONFIG_FILENAME
    if not config_path.exists():
        cfg = _deep_copy_default_config()
        if create_if_missing:
            try:
                config_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            except OSError:
                pass
        return cfg, validate_config(cfg), None

    try:
        raw_text = config_path.read_text(encoding="utf-8")
        loaded = json.loads(raw_text)
        merged = _deep_copy_default_config()
        if isinstance(loaded, dict):
            merged.update(loaded)
        ext_map = validate_config(merged)
        return merged, ext_map, None
    except Exception as exc:
        fallback = _deep_copy_default_config()
        err_msg = (
            f"config.json has an error ({exc}).\n"
            "Using safe built-in defaults without overwriting your broken config.json."
        )
        return fallback, validate_config(fallback), err_msg


def reset_config_to_defaults(target_dir: Path) -> Path:
    config_path = target_dir / CONFIG_FILENAME
    timestamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = target_dir / f"config.backup_{timestamp}.json"
    if config_path.exists():
        shutil.copy2(config_path, backup_path)
    fresh = _deep_copy_default_config()
    config_path.write_text(json.dumps(fresh, indent=2), encoding="utf-8")
    return backup_path


# ---------------------------------------------------------------------------
# Safety Guards & File Inspection Helpers
# ---------------------------------------------------------------------------

def is_unsafe_target_directory(target_dir: Path) -> Tuple[bool, str]:
    resolved = target_dir.resolve()

    if resolved == resolved.parent or str(resolved) == resolved.anchor:
        return True, f"Refused: '{resolved}' is a drive/filesystem root."

    try:
        home = Path.home().resolve()
        if resolved == home:
            return True, f"Refused: '{resolved}' is your user home root folder."
    except Exception:
        pass

    norm_str = os.path.normcase(str(resolved))
    forbidden_exact: List[str] = [
        os.path.normcase("/System"),
        os.path.normcase("/Library"),
        os.path.normcase("/usr"),
        os.path.normcase("/bin"),
        os.path.normcase("/sbin"),
        os.path.normcase("/etc"),
        os.path.normcase("/var"),
        os.path.normcase("/private/var"),
        os.path.normcase("/private/etc"),
        os.path.normcase("/Applications"),
        os.path.normcase("/Windows"),
        os.path.normcase("/Program Files"),
        os.path.normcase("/Program Files (x86)"),
        os.path.normcase("/ProgramData"),
    ]
    win_dir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    if win_dir:
        forbidden_exact.append(os.path.normcase(str(Path(win_dir).resolve())))
    for env_var in ("ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        val = os.environ.get(env_var)
        if val:
            forbidden_exact.append(os.path.normcase(str(Path(val).resolve())))

    for bad in forbidden_exact:
        if norm_str == bad or norm_str.startswith(bad + os.sep):
            if "/var/folders/" in norm_str.replace("\\", "/") or "\\appdata\\local\\temp" in norm_str:
                continue
            return True, f"Refused: '{resolved}' is a protected system folder."

    return False, ""


def is_hidden_or_system_file(path: Path) -> Tuple[bool, str]:
    name = path.name
    if name.startswith("."):
        return True, "hidden file (dot-file)"

    try:
        st = path.stat()
        attrs = getattr(st, "st_file_attributes", 0)
        if attrs:
            hidden_flag = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0x2)
            system_flag = getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 0x4)
            if attrs & system_flag:
                return True, "system file"
            if attrs & hidden_flag:
                return True, "hidden file"
    except OSError:
        pass

    if os.name == "nt":
        try:
            attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))  # type: ignore[attr-defined]
            if attrs != -1:
                if attrs & 0x4:
                    return True, "system file"
                if attrs & 0x2:
                    return True, "hidden file"
        except Exception:
            pass

    return False, ""


def extract_extension(filename: str) -> str:
    lower_name = filename.lower()
    for multi in MULTI_PART_EXTENSIONS:
        suffix = "." + multi
        if lower_name.endswith(suffix) and len(lower_name) > len(suffix):
            return multi

    suffix = Path(filename).suffix.lower().lstrip(".")
    return suffix


def sanitize_windows_segment(name: str) -> str:
    cleaned = name.rstrip(" .")
    if not cleaned:
        cleaned = "ITEM"
    stem_upper = Path(cleaned).stem.upper()
    if stem_upper in WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def resolve_non_colliding_path(desired_path: Path, reserved_targets: Set[Path]) -> Tuple[Path, bool]:
    if not desired_path.exists() and desired_path not in reserved_targets:
        return desired_path, False

    parent = desired_path.parent
    ext = extract_extension(desired_path.name)
    if ext and desired_path.name.lower().endswith("." + ext):
        stem = desired_path.name[: -(len(ext) + 1)]
        dot_ext = "." + ext
    else:
        stem = desired_path.stem
        dot_ext = desired_path.suffix

    counter = 1
    while True:
        candidate = parent / f"{stem} ({counter}){dot_ext}"
        if not candidate.exists() and candidate not in reserved_targets:
            return candidate, True
        counter += 1


# ---------------------------------------------------------------------------
# Data Structures for Plan, Execute, Undo
# ---------------------------------------------------------------------------

@dataclass
class PlanItem:
    source: Path
    file_name: str
    category: str
    ext_folder: str
    destination: Optional[Path]
    relative_dest: str
    status: str  # "Will move" | "Skipped" | "Duplicate"
    reason: str = ""
    size: int = 0
    is_duplicate: bool = False
    duplicate_of: str = ""
    will_rename_collision: bool = False


@dataclass
class PlanResult:
    target_dir: Path
    items: List[PlanItem]
    total_loose_files: int
    to_move_count: int
    skipped_count: int
    duplicate_count: int
    collision_count: int
    config_warning: Optional[str] = None
    requires_large_confirm: bool = False


@dataclass
class MoveRecord:
    original_path: str
    new_path: str
    size: int
    moved_at: str
    was_renamed: bool = False


@dataclass
class ExecuteResult:
    target_dir: Path
    moved: List[MoveRecord] = field(default_factory=list)
    skipped: List[Tuple[str, str]] = field(default_factory=list)
    in_use: List[Tuple[str, str]] = field(default_factory=list)
    collisions_renamed: List[Tuple[str, str]] = field(default_factory=list)
    duplicates: List[Tuple[str, str]] = field(default_factory=list)
    errors: List[Tuple[str, str]] = field(default_factory=list)
    created_dirs: List[str] = field(default_factory=list)
    cancelled: bool = False
    undo_log_path: Optional[Path] = None
    report_path: Optional[Path] = None
    run_log_path: Optional[Path] = None


@dataclass
class UndoResult:
    restored_count: int = 0
    conflict_renamed_count: int = 0
    missing_count: int = 0
    removed_dirs_count: int = 0
    errors: List[str] = field(default_factory=list)
    undo_file_used: Optional[Path] = None


# ---------------------------------------------------------------------------
# Core Engine: plan(), execute(), undo() (Pure Python, No GUI)
# ---------------------------------------------------------------------------

def _tool_own_filenames(script_path: Optional[Path]) -> Set[str]:
    names = {
        CONFIG_FILENAME.lower(),
        "readme.md",
        "gui_manual_checklist.md",
        "license",
        "requirements.txt",
        "tidyfolder.py",
    }
    if script_path is not None:
        names.add(script_path.name.lower())
    return names


def _get_item_timestamp(path: Path, date_source: str) -> _dt.datetime:
    st = path.stat()
    if date_source == "created":
        ts = getattr(st, "st_birthtime", None)
        if ts is None:
            ts = st.st_ctime
    else:
        ts = st.st_mtime
    return _dt.datetime.fromtimestamp(ts)


def plan(
    target_dir: Path,
    config: Optional[Dict[str, object]] = None,
    group_by_date: Optional[bool] = None,
    script_path: Optional[Path] = None,
) -> PlanResult:
    target_dir = target_dir.resolve()
    unsafe, reason = is_unsafe_target_directory(target_dir)
    if unsafe:
        raise PermissionError(reason)

    if config is None:
        cfg, ext_map, cfg_warn = load_config(target_dir, create_if_missing=False)
    else:
        cfg = config
        ext_map = validate_config(cfg)
        cfg_warn = None

    use_dates = bool(cfg.get("group_by_date", True)) if group_by_date is None else bool(group_by_date)
    date_source = str(cfg.get("date_source", "modified")).lower()
    year_fmt = str(cfg.get("year_format", "%Y"))
    month_fmt = str(cfg.get("month_format", "%b"))
    max_path_len = int(cfg.get("max_path_length", 250))
    confirm_threshold = int(cfg.get("confirm_over_files", 500))

    skip_exts = {str(e).lower().lstrip(".") for e in cfg.get("skip_extensions", [])}  # type: ignore[attr-defined]
    skip_prefixes = tuple(str(p) for p in cfg.get("skip_prefixes", []))  # type: ignore[attr-defined]
    skip_exact = {str(n).lower() for n in cfg.get("skip_exact_names", [])}  # type: ignore[attr-defined]
    own_names = _tool_own_filenames(script_path)

    entries = sorted(target_dir.iterdir(), key=lambda p: p.name.lower())
    loose_files: List[Path] = []
    for entry in entries:
        try:
            if entry.is_dir():
                continue
            if entry.is_file() or entry.is_symlink():
                loose_files.append(entry)
        except OSError:
            continue

    items: List[PlanItem] = []
    movable_indices: List[int] = []
    reserved_destinations: Set[Path] = set()

    for fpath in loose_files:
        fname = fpath.name
        lower_name = fname.lower()

        if lower_name in own_names or re.match(r"^config\.backup_\d{8}_\d{6}\.json$", lower_name):
            items.append(
                PlanItem(
                    source=fpath,
                    file_name=fname,
                    category="-",
                    ext_folder="-",
                    destination=None,
                    relative_dest="-",
                    status="Skipped",
                    reason="TidyFolder tool file",
                )
            )
            continue

        hidden, hidden_reason = is_hidden_or_system_file(fpath)
        if hidden:
            items.append(
                PlanItem(
                    source=fpath,
                    file_name=fname,
                    category="-",
                    ext_folder="-",
                    destination=None,
                    relative_dest="-",
                    status="Skipped",
                    reason=hidden_reason,
                )
            )
            continue

        if lower_name in skip_exact:
            items.append(
                PlanItem(
                    source=fpath,
                    file_name=fname,
                    category="-",
                    ext_folder="-",
                    destination=None,
                    relative_dest="-",
                    status="Skipped",
                    reason="system/metadata file",
                )
            )
            continue

        if any(fname.startswith(pref) for pref in skip_prefixes):
            items.append(
                PlanItem(
                    source=fpath,
                    file_name=fname,
                    category="-",
                    ext_folder="-",
                    destination=None,
                    relative_dest="-",
                    status="Skipped",
                    reason="temp/lock file",
                )
            )
            continue

        ext = extract_extension(fname)

        if ext in skip_exts:
            reason_label = (
                "shortcut file"
                if ext in {"lnk", "url", "webloc", "desktop"}
                else "partial download/temp file"
            )
            items.append(
                PlanItem(
                    source=fpath,
                    file_name=fname,
                    category="-",
                    ext_folder="-",
                    destination=None,
                    relative_dest="-",
                    status="Skipped",
                    reason=reason_label,
                )
            )
            continue

        try:
            st = fpath.stat()
            file_size = st.st_size
        except PermissionError:
            items.append(
                PlanItem(
                    source=fpath,
                    file_name=fname,
                    category="-",
                    ext_folder="-",
                    destination=None,
                    relative_dest="-",
                    status="Skipped",
                    reason="in use, skipped",
                )
            )
            continue
        except OSError as exc:
            items.append(
                PlanItem(
                    source=fpath,
                    file_name=fname,
                    category="-",
                    ext_folder="-",
                    destination=None,
                    relative_dest="-",
                    status="Skipped",
                    reason=f"unreadable ({exc.strerror or exc})",
                )
            )
            continue

        category = ext_map.get(ext, "Others")
        ext_folder = ext.upper() if ext else "NO_EXTENSION"

        dest_dir = target_dir / sanitize_windows_segment(category) / sanitize_windows_segment(ext_folder)
        if use_dates:
            dt_val = _get_item_timestamp(fpath, date_source)
            year_seg = sanitize_windows_segment(dt_val.strftime(year_fmt))
            month_seg = sanitize_windows_segment(dt_val.strftime(month_fmt))
            dest_dir = dest_dir / year_seg / month_seg

        safe_leaf = sanitize_windows_segment(fname)
        desired_dest = dest_dir / safe_leaf
        final_dest, renamed = resolve_non_colliding_path(desired_dest, reserved_destinations)

        if os.name == "nt" and len(str(final_dest)) > max_path_len:
            items.append(
                PlanItem(
                    source=fpath,
                    file_name=fname,
                    category=category,
                    ext_folder=ext_folder,
                    destination=None,
                    relative_dest="-",
                    status="Skipped",
                    reason=f"destination path too long ({len(str(final_dest))} > {max_path_len})",
                    size=file_size,
                )
            )
            continue

        reserved_destinations.add(final_dest)
        rel_dest = final_dest.relative_to(target_dir).as_posix()

        idx = len(items)
        items.append(
            PlanItem(
                source=fpath,
                file_name=fname,
                category=category,
                ext_folder=ext_folder,
                destination=final_dest,
                relative_dest=rel_dest,
                status="Will move",
                reason="renamed (collision)" if renamed else "",
                size=file_size,
                will_rename_collision=renamed,
            )
        )
        movable_indices.append(idx)

    size_buckets: Dict[int, List[int]] = {}
    for idx in movable_indices:
        size_buckets.setdefault(items[idx].size, []).append(idx)

    duplicate_count = 0
    for _, idxs in size_buckets.items():
        if len(idxs) < 2:
            continue
        seen_hashes: Dict[str, str] = {}
        for idx in idxs:
            try:
                digest = compute_sha256(items[idx].source)
            except OSError:
                continue
            if digest in seen_hashes:
                items[idx].is_duplicate = True
                items[idx].duplicate_of = seen_hashes[digest]
                items[idx].status = "Duplicate"
                extra = f"duplicate of {seen_hashes[digest]}"
                items[idx].reason = f"{items[idx].reason}; {extra}".strip("; ")
                duplicate_count += 1
            else:
                seen_hashes[digest] = items[idx].file_name

    to_move_count = sum(1 for it in items if it.destination is not None)
    skipped_count = sum(1 for it in items if it.destination is None)
    collision_count = sum(1 for it in items if it.will_rename_collision)

    return PlanResult(
        target_dir=target_dir,
        items=items,
        total_loose_files=len(loose_files),
        to_move_count=to_move_count,
        skipped_count=skipped_count,
        duplicate_count=duplicate_count,
        collision_count=collision_count,
        config_warning=cfg_warn,
        requires_large_confirm=(to_move_count > confirm_threshold),
    )


def _setup_run_logger(log_path: Path) -> logging.Logger:
    logger = logging.getLogger(f"tidyfolder.{log_path.stem}")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(fh)
    return logger


def _ensure_dir_tracked(
    dest_dir: Path,
    target_root: Path,
    created_dirs: List[str],
    created_set: Set[Path],
) -> None:
    to_create: List[Path] = []
    curr = dest_dir
    while curr != target_root and not curr.exists():
        to_create.append(curr)
        curr = curr.parent

    for d in reversed(to_create):
        d.mkdir(parents=True, exist_ok=True)
        if d not in created_set:
            created_set.add(d)
            created_dirs.append(str(d))


def execute(
    plan_result: PlanResult,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> ExecuteResult:
    target_dir = plan_result.target_dir.resolve()
    unsafe, reason = is_unsafe_target_directory(target_dir)
    if unsafe:
        raise PermissionError(reason)

    load_config(target_dir, create_if_missing=True)
    logs_dir = target_dir / LOG_DIR_NAME
    logs_dir.mkdir(parents=True, exist_ok=True)

    timestamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    run_log_path = logs_dir / f"run_{timestamp}.log"
    undo_log_path = logs_dir / f"undo_{timestamp}.json"
    report_path = logs_dir / f"report_{timestamp}.txt"

    logger = _setup_run_logger(run_log_path)
    logger.info("Starting TidyFolder run on %s", target_dir)

    result = ExecuteResult(
        target_dir=target_dir,
        undo_log_path=undo_log_path,
        report_path=report_path,
        run_log_path=run_log_path,
    )
    created_set: Set[Path] = set()

    for item in plan_result.items:
        if item.destination is None:
            result.skipped.append((item.file_name, item.reason))
        if item.is_duplicate:
            result.duplicates.append((item.file_name, item.duplicate_of))

    movable_items = [it for it in plan_result.items if it.destination is not None]
    total_to_move = len(movable_items)

    for idx, item in enumerate(movable_items, start=1):
        if cancel_event is not None and cancel_event.is_set():
            result.cancelled = True
            logger.warning("Run cancelled by user after %d/%d files.", idx - 1, total_to_move)
            break

        if progress_callback is not None:
            progress_callback(idx, total_to_move, item.file_name)

        src = item.source
        desired_dest = item.destination
        assert desired_dest is not None

        try:
            desired_dest.resolve().relative_to(target_dir)
        except ValueError:
            msg = "destination outside target folder"
            result.errors.append((item.file_name, msg))
            logger.error("Blocked move outside target: %s -> %s", src, desired_dest)
            continue

        if not src.exists():
            msg = "source file missing before move"
            result.skipped.append((item.file_name, msg))
            logger.warning("Skipped missing source: %s", src)
            continue

        try:
            _ensure_dir_tracked(desired_dest.parent, target_dir, result.created_dirs, created_set)
            final_dest, renamed_now = resolve_non_colliding_path(desired_dest, set())
            was_renamed = item.will_rename_collision or renamed_now

            try:
                os.replace(str(src), str(final_dest))
            except OSError as replace_err:
                if final_dest.exists():
                    final_dest, _ = resolve_non_colliding_path(final_dest, set())
                    was_renamed = True
                shutil.move(str(src), str(final_dest))
                logger.debug("Fallback shutil.move used (%s)", replace_err)

            moved_at = _dt.datetime.now().isoformat(timespec="seconds")
            rec = MoveRecord(
                original_path=str(src),
                new_path=str(final_dest),
                size=item.size,
                moved_at=moved_at,
                was_renamed=was_renamed,
            )
            result.moved.append(rec)
            if was_renamed:
                result.collisions_renamed.append((item.file_name, final_dest.name))
            logger.info("MOVED: %s -> %s", src, final_dest)

        except PermissionError as perm_err:
            result.in_use.append((item.file_name, "in use, skipped"))
            logger.warning("In use / locked (%s): %s", perm_err, src)
        except OSError as os_err:
            err_txt = os_err.strerror or str(os_err)
            if getattr(os_err, "winerror", None) in (32, 33) or getattr(os_err, "errno", None) in (13, 16):
                result.in_use.append((item.file_name, "in use, skipped"))
                logger.warning("In use / locked (%s): %s", err_txt, src)
            else:
                result.errors.append((item.file_name, err_txt))
                logger.error("Failed moving %s: %s\n%s", src, err_txt, traceback.format_exc())
        except Exception as exc:
            result.errors.append((item.file_name, str(exc)))
            logger.error("Unexpected error moving %s: %s\n%s", src, exc, traceback.format_exc())

    undo_payload = {
        "app": APP_NAME,
        "version": APP_VERSION,
        "timestamp": timestamp,
        "target_dir": str(target_dir),
        "created_dirs": result.created_dirs,
        "moves": [
            {
                "original_path": m.original_path,
                "new_path": m.new_path,
                "size": m.size,
                "moved_at": m.moved_at,
                "was_renamed": m.was_renamed,
            }
            for m in result.moved
        ],
    }
    undo_log_path.write_text(json.dumps(undo_payload, indent=2), encoding="utf-8")

    report_text = format_summary_report(result)
    report_path.write_text(report_text, encoding="utf-8")
    logger.info(
        "Finished run: moved=%d, skipped=%d, in_use=%d, errors=%d",
        len(result.moved),
        len(result.skipped),
        len(result.in_use),
        len(result.errors),
    )

    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)

    return result


def format_summary_report(res: ExecuteResult) -> str:
    lines: List[str] = [
        f"=== {APP_NAME} Run Summary ===",
        f"Target Folder      : {res.target_dir}",
        f"Status             : {'Cancelled early' if res.cancelled else 'Completed'}",
        f"Moved              : {len(res.moved)}",
        f"Skipped            : {len(res.skipped)}",
        f"In Use (Skipped)   : {len(res.in_use)}",
        f"Collisions Renamed : {len(res.collisions_renamed)}",
        f"Duplicates Flagged : {len(res.duplicates)} (report only - not deleted)",
        f"Errors             : {len(res.errors)}",
        "",
    ]

    if res.collisions_renamed:
        lines.append("--- Collisions Renamed ---")
        for orig, new_name in res.collisions_renamed:
            lines.append(f"  * {orig} -> {new_name}")
        lines.append("")

    if res.duplicates:
        lines.append("--- Duplicate Content Found (Report Only) ---")
        for dup_name, orig_name in res.duplicates:
            lines.append(f"  * {dup_name} (same content as {orig_name})")
        lines.append("")

    if res.in_use:
        lines.append("--- Files In Use (Skipped) ---")
        for fname, reason in res.in_use:
            lines.append(f"  * {fname}: {reason}")
        lines.append("")

    if res.skipped:
        lines.append("--- Skipped Files ---")
        for fname, reason in res.skipped:
            lines.append(f"  * {fname}: {reason}")
        lines.append("")

    if res.errors:
        lines.append("--- Errors ---")
        for fname, err in res.errors:
            lines.append(f"  * {fname}: {err}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def get_latest_undo_log(target_dir: Path) -> Optional[Path]:
    logs_dir = target_dir / LOG_DIR_NAME
    if not logs_dir.is_dir():
        return None
    undo_files = sorted(logs_dir.glob("undo_*.json"))
    for candidate in reversed(undo_files):
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
            if not data.get("undone", False):
                return candidate
        except Exception:
            continue
    return None


def undo(target_dir: Path, undo_log_path: Optional[Path] = None) -> UndoResult:
    target_dir = target_dir.resolve()
    res = UndoResult()

    if undo_log_path is None:
        undo_log_path = get_latest_undo_log(target_dir)

    if undo_log_path is None or not undo_log_path.exists():
        return res

    res.undo_file_used = undo_log_path
    data = json.loads(undo_log_path.read_text(encoding="utf-8"))
    if data.get("undone", False):
        return res

    moves = data.get("moves", [])
    created_dirs = data.get("created_dirs", [])

    for move in reversed(moves):
        orig_path = Path(move["original_path"])
        new_path = Path(move["new_path"])

        if not new_path.exists():
            res.missing_count += 1
            continue

        try:
            orig_path.parent.mkdir(parents=True, exist_ok=True)
            restore_dest, conflicted = resolve_non_colliding_path(orig_path, set())
            try:
                os.replace(str(new_path), str(restore_dest))
            except OSError:
                shutil.move(str(new_path), str(restore_dest))

            res.restored_count += 1
            if conflicted:
                res.conflict_renamed_count += 1
        except Exception as exc:
            res.errors.append(f"{new_path.name}: {exc}")

    sorted_dirs = sorted((Path(d) for d in created_dirs), key=lambda p: len(p.parts), reverse=True)
    for d in sorted_dirs:
        try:
            d.resolve().relative_to(target_dir)
        except ValueError:
            continue
        if d.is_dir():
            try:
                if not any(d.iterdir()):
                    d.rmdir()
                    res.removed_dirs_count += 1
            except OSError:
                pass

    data["undone"] = True
    data["undone_at"] = _dt.datetime.now().isoformat(timespec="seconds")
    undo_log_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    return res


# ---------------------------------------------------------------------------
# GUI Layer (tkinter - imported only when launching window)
# ---------------------------------------------------------------------------

def launch_gui(target_dir: Path, script_path: Path) -> None:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    cfg, _, cfg_err = load_config(target_dir)

    root = tk.Tk()
    root.title(f"{APP_NAME} v{APP_VERSION} - Safe File Organizer")
    root.geometry("980x640")
    root.minsize(820, 520)

    bg_main = "#F8FAFC"
    fg_text = "#0F172A"
    accent_green = "#15803D"
    root.configure(bg=bg_main)

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass

    base_font = ("Segoe UI", 11) if os.name == "nt" else ("Helvetica", 12)
    bold_font = (base_font[0], base_font[1], "bold")
    style.configure("TLabel", background=bg_main, foreground=fg_text, font=base_font)
    style.configure("TCheckbutton", background=bg_main, foreground=fg_text, font=base_font)
    style.configure("TButton", font=bold_font, padding=6)
    style.configure("Treeview", font=base_font, rowheight=28)
    style.configure("Treeview.Heading", font=bold_font)

    current_target = tk.StringVar(value=str(target_dir))
    group_by_date_var = tk.BooleanVar(value=bool(cfg.get("group_by_date", True)))
    show_skipped_var = tk.BooleanVar(value=True)
    status_var = tk.StringVar(value="Ready. Review the preview below, then click Organize.")

    state: Dict[str, object] = {
        "plan": None,
        "cancel_event": threading.Event(),
        "sort_col": "file",
        "sort_rev": False,
    }

    top_frame = tk.Frame(root, bg=bg_main, padx=14, pady=10)
    top_frame.pack(fill=tk.X)

    tk.Label(top_frame, text="Target Folder:", bg=bg_main, fg=fg_text, font=bold_font).pack(side=tk.LEFT)
    target_entry = tk.Entry(
        top_frame,
        textvariable=current_target,
        font=base_font,
        state="readonly",
        readonlybackground="#E2E8F0",
        fg=fg_text,
    )
    target_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)

    def on_browse() -> None:
        chosen = filedialog.askdirectory(initialdir=current_target.get())
        if chosen:
            current_target.set(str(Path(chosen).resolve()))
            refresh_preview()

    browse_state = tk.NORMAL if bool(cfg.get("allow_browse", False)) else tk.DISABLED
    browse_btn = ttk.Button(top_frame, text="Browse...", command=on_browse, state=browse_state)
    browse_btn.pack(side=tk.LEFT)

    ctrl_frame = tk.Frame(root, bg=bg_main, padx=14, pady=4)
    ctrl_frame.pack(fill=tk.X)

    ttk.Checkbutton(
        ctrl_frame,
        text="Group by date (Year / Month)",
        variable=group_by_date_var,
        command=lambda: refresh_preview(),
    ).pack(side=tk.LEFT, padx=(0, 14))

    ttk.Checkbutton(
        ctrl_frame,
        text="Show skipped files",
        variable=show_skipped_var,
        command=lambda: render_table(),
    ).pack(side=tk.LEFT, padx=(0, 14))

    btn_frame = tk.Frame(ctrl_frame, bg=bg_main)
    btn_frame.pack(side=tk.RIGHT)

    refresh_btn = ttk.Button(btn_frame, text="Refresh", command=lambda: refresh_preview())
    refresh_btn.pack(side=tk.LEFT, padx=4)

    organize_btn = tk.Button(
        btn_frame,
        text="Organize",
        font=bold_font,
        bg=accent_green,
        fg="white",
        activebackground="#166534",
        activeforeground="white",
        padx=14,
        pady=4,
        relief=tk.FLAT,
        command=lambda: on_organize(),
    )
    organize_btn.pack(side=tk.LEFT, padx=4)

    undo_btn = ttk.Button(btn_frame, text="Undo last run", command=lambda: on_undo())
    undo_btn.pack(side=tk.LEFT, padx=4)

    logs_btn = ttk.Button(btn_frame, text="Open log folder", command=lambda: on_open_logs())
    logs_btn.pack(side=tk.LEFT, padx=4)

    table_frame = tk.Frame(root, bg=bg_main, padx=14, pady=8)
    table_frame.pack(fill=tk.BOTH, expand=True)

    columns = ("file", "category", "destination", "status")
    tree = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse")
    tree.heading("file", text="File", command=lambda: sort_by("file"))
    tree.heading("category", text="Category", command=lambda: sort_by("category"))
    tree.heading("destination", text="Destination", command=lambda: sort_by("destination"))
    tree.heading("status", text="Status", command=lambda: sort_by("status"))

    tree.column("file", width=230, anchor=tk.W)
    tree.column("category", width=130, anchor=tk.W)
    tree.column("destination", width=360, anchor=tk.W)
    tree.column("status", width=200, anchor=tk.W)

    tree.tag_configure("move", foreground="#14532D", background="#F0FDF4")
    tree.tag_configure("skip", foreground="#64748B", background="#F8FAFC")
    tree.tag_configure("dup", foreground="#92400E", background="#FEF3C7")

    vsb = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=tree.yview)
    hsb = ttk.Scrollbar(table_frame, orient=tk.HORIZONTAL, command=tree.xview)
    tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

    tree.grid(row=0, column=0, sticky="nsew")
    vsb.grid(row=0, column=1, sticky="ns")
    hsb.grid(row=1, column=0, sticky="ew")
    table_frame.grid_rowconfigure(0, weight=1)
    table_frame.grid_columnconfigure(0, weight=1)

    bottom_frame = tk.Frame(root, bg="#E2E8F0", padx=14, pady=8)
    bottom_frame.pack(fill=tk.X)

    status_lbl = tk.Label(bottom_frame, textvariable=status_var, bg="#E2E8F0", fg=fg_text, font=base_font)
    status_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, anchor=tk.W)

    progress = ttk.Progressbar(bottom_frame, mode="determinate", length=200)
    progress.pack(side=tk.LEFT, padx=8)

    cancel_btn = ttk.Button(
        bottom_frame,
        text="Cancel",
        state=tk.DISABLED,
        command=lambda: state["cancel_event"].set(),  # type: ignore[attr-defined]
    )
    cancel_btn.pack(side=tk.LEFT)

    def set_busy(busy: bool) -> None:
        st_normal = tk.DISABLED if busy else tk.NORMAL
        refresh_btn.configure(state=st_normal)
        organize_btn.configure(state=st_normal)
        undo_btn.configure(state=st_normal)
        cancel_btn.configure(state=tk.NORMAL if busy else tk.DISABLED)
        if not busy:
            progress["value"] = 0

    def render_table() -> None:
        for row in tree.get_children():
            tree.delete(row)

        plan_res: Optional[PlanResult] = state["plan"]  # type: ignore[assignment]
        if plan_res is None:
            return

        show_skips = show_skipped_var.get()
        visible_items = [
            it for it in plan_res.items if show_skips or it.destination is not None
        ]

        col = str(state["sort_col"])
        rev = bool(state["sort_rev"])
        key_map = {
            "file": lambda x: x.file_name.lower(),
            "category": lambda x: x.category.lower(),
            "destination": lambda x: x.relative_dest.lower(),
            "status": lambda x: x.status.lower(),
        }
        visible_items.sort(key=key_map.get(col, key_map["file"]), reverse=rev)

        for it in visible_items:
            status_text = f"{it.status}: {it.reason}" if it.reason else it.status
            tag = "skip" if it.destination is None else ("dup" if it.is_duplicate else "move")
            tree.insert(
                "",
                tk.END,
                values=(it.file_name, it.category, it.relative_dest, status_text),
                tags=(tag,),
            )

    def sort_by(col_name: str) -> None:
        if state["sort_col"] == col_name:
            state["sort_rev"] = not bool(state["sort_rev"])
        else:
            state["sort_col"] = col_name
            state["sort_rev"] = False
        render_table()

    def refresh_preview() -> None:
        tdir = Path(current_target.get())
        try:
            loaded_cfg, _, warn = load_config(tdir)
            plan_res = plan(
                tdir,
                config=loaded_cfg,
                group_by_date=group_by_date_var.get(),
                script_path=script_path,
            )
            state["plan"] = plan_res
            render_table()
            status_var.set(
                f"Preview: {plan_res.to_move_count} to move | "
                f"{plan_res.skipped_count} skipped | "
                f"{plan_res.duplicate_count} duplicates (report only)"
            )
            if warn:
                messagebox.showwarning("Config Warning", warn)
        except Exception as exc:
            messagebox.showerror("Cannot Scan Folder", str(exc))
            status_var.set(f"Error: {exc}")

    def show_report_dialog(title: str, report_text: str) -> None:
        win = tk.Toplevel(root)
        win.title(title)
        win.geometry("640x440")
        txt = tk.Text(win, font=base_font, wrap=tk.WORD, padx=10, pady=10)
        txt.insert("1.0", report_text)
        txt.configure(state=tk.DISABLED)
        txt.pack(fill=tk.BOTH, expand=True)
        ttk.Button(win, text="Close", command=win.destroy).pack(pady=8)

    def on_organize() -> None:
        plan_res: Optional[PlanResult] = state["plan"]  # type: ignore[assignment]
        if plan_res is None or plan_res.to_move_count == 0:
            messagebox.showinfo(APP_NAME, "Nothing to move! All loose files are already organized or skipped.")
            return

        if plan_res.requires_large_confirm:
            ok_big = messagebox.askyesno(
                "Large Folder Confirmation",
                f"This folder has {plan_res.to_move_count} files to move.\nAre you sure you want to continue?",
            )
            if not ok_big:
                return

        if not messagebox.askyesno(
            "Confirm Organize",
            f"Move {plan_res.to_move_count} files? You can undo.",
        ):
            return

        cancel_ev: threading.Event = state["cancel_event"]  # type: ignore[assignment]
        cancel_ev.clear()
        set_busy(True)
        progress["maximum"] = max(1, plan_res.to_move_count)

        def on_prog(curr: int, total: int, fname: str) -> None:
            root.after(
                0,
                lambda: (
                    progress.configure(value=curr),
                    status_var.set(f"Moving ({curr}/{total}): {fname}"),
                ),
            )

        def worker() -> None:
            try:
                exec_res = execute(plan_res, progress_callback=on_prog, cancel_event=cancel_ev)
                report_str = format_summary_report(exec_res)
                root.after(
                    0,
                    lambda: (
                        set_busy(False),
                        refresh_preview(),
                        show_report_dialog("Organize Summary Report", report_str),
                    ),
                )
            except Exception as exc:
                root.after(
                    0,
                    lambda: (
                        set_busy(False),
                        messagebox.showerror("Error", str(exc)),
                    ),
                )

        threading.Thread(target=worker, daemon=True).start()

    def on_undo() -> None:
        tdir = Path(current_target.get())
        latest = get_latest_undo_log(tdir)
        if latest is None:
            messagebox.showinfo(APP_NAME, "No previous run found to undo.")
            return

        if not messagebox.askyesno("Confirm Undo", "Restore all moved files from the last run?"):
            return

        set_busy(True)

        def worker() -> None:
            try:
                u_res = undo(tdir, latest)
                msg = (
                    f"Undo complete!\n\n"
                    f"Restored files: {u_res.restored_count}\n"
                    f"Name conflicts suffixed: {u_res.conflict_renamed_count}\n"
                    f"Empty created folders removed: {u_res.removed_dirs_count}"
                )
                root.after(
                    0,
                    lambda: (
                        set_busy(False),
                        refresh_preview(),
                        messagebox.showinfo("Undo Complete", msg),
                    ),
                )
            except Exception as exc:
                root.after(
                    0,
                    lambda: (
                        set_busy(False),
                        messagebox.showerror("Undo Error", str(exc)),
                    ),
                )

        threading.Thread(target=worker, daemon=True).start()

    def on_open_logs() -> None:
        logs_dir = Path(current_target.get()) / LOG_DIR_NAME
        logs_dir.mkdir(parents=True, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(str(logs_dir))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.run(["open", str(logs_dir)], check=False)
            else:
                subprocess.run(["xdg-open", str(logs_dir)], check=False)
        except Exception as exc:
            messagebox.showinfo("Log Folder", f"Logs are stored at:\n{logs_dir}\n({exc})")

    if cfg_err:
        messagebox.showwarning("Config Warning", cfg_err)

    refresh_preview()
    root.mainloop()


# ---------------------------------------------------------------------------
# Entry Point (Double-click or CLI `--undo` / `--dry-run`)
# ---------------------------------------------------------------------------

def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    script_path = Path(__file__).resolve()
    target_dir = script_path.parent

    if "--reset-config" in args:
        backup = reset_config_to_defaults(target_dir)
        print(f"Config reset to defaults. Previous config backed up to: {backup}")
        return 0

    if "--undo" in args:
        u_res = undo(target_dir)
        if u_res.undo_file_used is None:
            print("No previous run found to undo.")
            return 0
        print(
            f"Undone: restored {u_res.restored_count} file(s), "
            f"removed {u_res.removed_dirs_count} empty created folder(s)."
        )
        return 0

    if "--dry-run" in args:
        p_res = plan(target_dir, script_path=script_path)
        print(f"Target: {p_res.target_dir}")
        print(f"Will move: {p_res.to_move_count} | Skipped: {p_res.skipped_count} | Duplicates: {p_res.duplicate_count}")
        for it in p_res.items:
            print(f"  [{it.status}] {it.file_name} -> {it.relative_dest} ({it.reason})")
        return 0

    ok, msgs = check_requirements(check_tk=True, auto_install=True)
    for m in msgs:
        print(m)
    if not ok:
        return 1

    launch_gui(target_dir, script_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
