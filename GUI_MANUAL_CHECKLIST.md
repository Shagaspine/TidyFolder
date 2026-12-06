# GUI Manual Checklist (Windows & macOS)

Use this checklist to verify the graphical window on your desktop:

1. **Launch & Read-Only Target**
   - [ ] Put `tidyfolder.py` inside a test folder with sample files and at least one subfolder.
   - [ ] Double-click `tidyfolder.py`.
   - [ ] Confirm the window opens without console errors and displays the test folder path in the read-only box.
   - [ ] Confirm the **Browse...** button is disabled by default.

2. **Dry-Run Preview & Filters**
   - [ ] Confirm files are listed in the table (`File | Category | Destination | Status`) and NO files have moved yet.
   - [ ] Uncheck **Group by date** -> confirm `Year/Month` disappears from the `Destination` column.
   - [ ] Re-check **Group by date** -> confirm `Year/Month` returns.
   - [ ] Uncheck **Show skipped files** -> confirm skipped files hide; re-check to show them again.
   - [ ] Click each column header (`File`, `Category`, `Destination`, `Status`) -> confirm sorting works.

3. **Organize & Report**
   - [ ] Add one new loose file to the folder and click **Refresh** -> confirm it appears in the preview.
   - [ ] Click **Organize** -> confirm the dialog `"Move N files? You can undo."` appears.
   - [ ] Click **Yes** -> confirm progress bar advances, files move, and the summary report window opens.
   - [ ] Check that pre-existing subfolders and their contents were NOT modified.

4. **Undo & Logs**
   - [ ] Click **Open log folder** -> confirm `.tidyfolder_logs` opens with `report_*.txt`, `run_*.log`, and `undo_*.json`.
   - [ ] Click **Undo last run** -> confirm files return to the root folder and empty created folders disappear.

5. **Windows Hidden File Attribute Check (Windows Only)**
   - [ ] Right-click a test file -> **Properties** -> check **Hidden** -> click **OK**.
   - [ ] Click **Refresh** in TidyFolder -> confirm the hidden file shows `Skipped: hidden file` and is not moved.
