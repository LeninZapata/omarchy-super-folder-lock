# Changelog — Super Folder Lock

> What changed, by version (newest first; the last 10 are kept).

## 0.2.7 - 2026-12-26 23:08
---
- [fix] Qt 6.12 compatibility: the window and the bar icon's dot take their colors from Omarchy's theme by its full name (`Commons.Color`), so Qt's own new `Color` type can't be picked up instead

## 0.2.6 - 2026-12-07 19:33
---
- [fix] Files (Folio) reload is safer: each folder is opened without following links, checked to be the exact one Files watches, and only then gets the same-permissions `chmod` (`fchmod` on the open folder, never on a path that could be swapped for a link)
- [fix] A Files window is only closed and reopened when it is clearly the one showing the private folder: if one Files process has several windows (for example after Ctrl+N), they are reloaded but none is closed, so a same-named folder elsewhere can't be mistaken for it

## 0.2.5 - 2026-12-07 18:09
---
- [feature] New rule "Switch workspace after" (off by default, 5 min, to workspace 1): after some time without keyboard or mouse, if you are on the workspace where a folder was opened, Omarchy switches to the workspace you choose, even if the folder already locked in that time
- [fix] Works with Omarchy 4.6's new Files (Folio): its windows reload when a folder locks or unlocks (also in a subfolder, and with the window unfocused or on another workspace), double-click to open a *Shown, empty* folder works again, and "Show the folder after unlocking it" no longer opens a second window when one already shows it
- [update] Idle times go up one minute at a time up to 10 min, then in 5-minute steps up to 2 h (before, 4 or 7 min could not be set)

## 0.2.4 - 2026-12-01 15:12
---
- [update] A rule left on "Default" says what the default is, next to its buttons (for example "Default: Yes · 10 min")
- [fix] A rule set to "Yes" without its own time shows and starts from the default time in the settings, not a fixed one

## 0.2.3 - 2026-11-28 10:29
---
- [fix] Files windows open in a subfolder of a folder that locks now reload too; before, they kept showing its files until F5
- [fix] A Files window that was in a subfolder when its visible folder locked no longer asks for the password when it reloads into the empty folder
- [update] Unlocking with "Show the folder after unlocking it" no longer opens a second window when Files already shows that folder: that window is refreshed instead

## 0.2.2 - 2026-11-27 12:32
---
- [feature] New rule "Close what it opened, after" (off by default, 30 min): some time after a folder locks, the apps that opened its files are closed; their windows get a normal close request and, if they stay open, the app is stopped
- [fix] Files windows that were showing a folder no longer keep listing its files after it locks: they reload on their own, with no need to press F5
- [update] Cancel and Save sit at the bottom right of the folder form, apart from the options, so they no longer look like one more option
- [fix] The "1 locked folder is not in the list" notice no longer logs a warning each time it is shown

## 0.2.1 - 2026-11-25 01:19
---
- [fix] A visible locked folder no longer asks for its password on its own: when it locked while Files was showing it (for example on leaving its workspace), Files reading it again counted as a double-click
- [fix] Opening a folder no longer asks for the password of a locked folder inside it that has the same name: it now asks only when Files is showing that folder itself
- [fix] Files windows that already showed the folder no longer stay empty after it is unlocked: they all reload, with no need to press F5

## 0.2.0 - 2026-11-24 11:20
---
- [update] Remove protection is now the only way to take a folder off the list: it becomes a normal folder again, in its place
- [delete] "Remove from the list", which left a folder locked without showing it anywhere. An entry can only be removed alone when its files no longer exist
- [update] Add back finds the folder by its password, so with several folders outside the list any of them can be added back (before, only the first one)
- [update] Clearer rule names: "No keyboard or mouse for" (was "Computer idle") and "Show the folder after unlocking it" (was "Open in file manager"), which now has its own "When opening" group
- [update] New marketplace preview: a folder with its photos and the same folder locked
- [update] The new folder form explains what each lock type is for, and why Encrypt needs a new or empty folder
- [fix] The window opens small at the password prompt and grows to the list once it is passed
- [fix] The hint text of the password fields is readable in every theme: it takes the theme's muted color or a softened text color, whichever reads better
- [fix] The window opens again after closing it with Esc
- [fix] The shortcut never takes over or releases a key that something else uses in any Hyprland submap; if Hyprland's bind list can't be read, nothing is touched

## 0.1.0 - 2026-11-24 00:21
---
- [feature] Hide: protect a folder with a password without copying, changing or deleting anything in it
- [feature] Encrypt: new or empty folders encrypted with gocryptfs, with a recovery key
- [feature] Folders lock themselves: idle, leaving the workspace, screen lock or a maximum time open; default rules and rules per folder
- [feature] Nothing is listed until the system password is entered (PAM); it is asked again after a while without use
- [feature] Double-click to open for folders that stay visible while locked, in Files (Nautilus)
- [feature] Folders on external disks stay on their disk
- [new] Remove protection and Add back; neither deletes files
- [new] Optional bar icon, launcher entry, shortcut and notifications; English and Spanish
