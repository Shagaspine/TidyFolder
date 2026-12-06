# TidyFolder

TidyFolder organizes loose files in one folder into neat subfolders.
It shows a preview first and lets you undo any run with one click.

> **WARNING:** Close all open files (Word, Excel, Premiere, Photoshop, videos) before clicking **Organize**. Open files are locked and will be skipped.

---

## Tanglish Quick Start (5 Lines)

```text
1. `tidyfolder.py` file-a unga files irukura folder-kulla copy panni podunga.
2. `tidyfolder.py` mela double-click pannunga — oru chinna preview window open aagum.
3. Endha file enga pogum nu table-la check pannunga (unga subfolders-a thodaadhu).
4. **Organize** button press panni **Yes** kudunga — files neat-a move aagidum.
5. Thappa move aayiducha? **Undo last run** button press panna ellam pazhaya idathukke vandhudum!
```

---

## How to Use (5 Steps)

1. Put `tidyfolder.py` inside the folder you want to clean up.
2. Double-click `tidyfolder.py` to open the TidyFolder window.
3. Check the preview table to see where each loose file will go.
4. Click **Organize** and click **Yes** to move the files.
5. Need to revert? Click **Undo last run** (or run `python tidyfolder.py --undo`).

---

## What Each Button Does

- **Refresh**: Scans the folder again and updates the preview table.
- **Organize**: Asks for confirmation, then moves the files into category folders.
- **Undo last run**: Moves files back to their original places and removes empty folders created by TidyFolder.
- **Open log folder**: Opens `.tidyfolder_logs/` where reports and undo logs are saved.
- **Cancel**: Stops an active run safely after the current file finishes.
- **Group by date (checkbox)**: Turns `Year/Month` subfolders on or off.
- **Show skipped files (checkbox)**: Shows or hides skipped files in the preview table.

---

## Folder Structure Example

With **Group by date** turned ON (default):

```text
MyFolder/
├── tidyfolder.py
├── config.json
├── ExistingSubfolder/          <-- NEVER touched
│   └── old_notes.txt
├── Images/
│   └── PNG/
│       └── 2026/
│           └── Dec/
│               └── photo.png
├── Videos/
│   └── MP4/
│       └── 2026/
│           └── Dec/
│               └── clip.mp4
└── .tidyfolder_logs/
    ├── report_20261203_215500.txt
    ├── run_20261203_215500.log
    └── undo_20261203_215500.json
```

With **Group by date** turned OFF:

```text
MyFolder/
└── Images/
    └── PNG/
        └── photo.png
```

---

## How to Undo

- **In the window**: Click **Undo last run** and confirm.
- **In Terminal / Command Prompt**:
  ```bash
  python tidyfolder.py --undo
  ```
- TidyFolder puts every file back to its original spot.
- If a new file now has the old name, TidyFolder restores the old file as `name (1).ext`.
- Only empty folders created by TidyFolder are removed.

---

## How to Edit `config.json`

`config.json` is created next to `tidyfolder.py` on the first run. You can open it in Notepad or VS Code:

- `group_by_date`: `true` or `false`
- `date_source`: `"modified"` or `"created"`
- `year_format`: `"%Y"` (example: `2026`)
- `month_format`: `"%b"` (example: `Dec`) or `"%m"` (example: `12`)
- `allow_browse`: `false` by default (set `true` to unlock the Browse button)
- `confirm_over_files`: `500` (asks an extra confirmation above this count)
- `categories`: Add or move file extensions. Each extension can appear in **only one** category.

To reset a broken config back to defaults (with automatic backup):

```bash
python tidyfolder.py --reset-config
```

---

## FAQ

1. **Will it touch my subfolders?**
   No. Subfolders and everything inside them are completely ignored.
2. **Will it overwrite existing files?**
   No. If a file with the same name exists at the destination, it renames the incoming file to `name (1).ext`, `name (2).ext`, and so on.
3. **Does it delete duplicate files?**
   No. Duplicate files are detected by SHA-256 hash and listed in the report only.
4. **What if a file is open in another app?**
   TidyFolder skips locked/in-use files safely, keeps moving the rest, and lists them in the report.
