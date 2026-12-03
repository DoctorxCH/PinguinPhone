**English** · [Deutsch](README.de.md)

# PinguinPhone

**Plug in your Android phone via USB — mirror, control with mouse & keyboard, and transfer files effortlessly.**

PinguinPhone is a beginner-friendly **GTK4 + Libadwaita** control center for Linux. No terminal commands required: it guides you step by step, sets up `adb` and `scrcpy` on demand with one click, mirrors your Android screen smoothly, and lets you send or download files over USB.

Created by **Martin Kurka ([DoctorxCH](https://github.com/DoctorxCH/PinguinPhone))** · [☕ Buy Me a Coffee](https://buymeacoffee.com/doctorxch)

---

## Features

- **Beginner-friendly 1-click setup:** Automatically detects missing tools (`adb`, `scrcpy`). On **Fedora**, `adb` installs via `pkexec dnf` and the official Linux `scrcpy` release installs locally into `~/.local/share/pinguin-phone/tools/scrcpy` (no COPR or manual compiling needed).
- **Guided USB connection assistant:** Shows clear 3-step instructions for enabling USB Debugging, notifies you when you need to tap **Allow** on your phone, and even detects **MTP File Transfer mode** as an instant fallback.
- **Smooth USB screen mirroring & control:**
  - Click, swipe, and type directly using your Linux mouse and keyboard.
  - Shared clipboard (`Ctrl+C` / `Ctrl+V`) and drag & drop for files or `.apk` packages onto the mirror window.
  - Simple presets (*Smooth*, *High*, *Light*), optional *Turn off phone screen*, *Play audio on PC*, *Keep phone awake*, and **1-click Screenshot** saved to `~/Pictures/PinguinPhone`.
- **Two-way wired file transfer:**
  - Quick-access buttons for **Photos (`DCIM/Camera`)**, **Downloads**, **Documents**, and **Pictures**.
  - Drag & drop files from your Linux file manager directly onto the phone folder list, download selected files/folders to `~/Downloads/PinguinPhone`, create folders, or delete files safely.

---

## How to Get PinguinPhone

### Option A: Download ZIP from GitHub (no `git` required)
1. Open [https://github.com/DoctorxCH/PinguinPhone](https://github.com/DoctorxCH/PinguinPhone).
2. Click **Code → Download ZIP** and extract it (e.g. into `~/Downloads/PinguinPhone`).

### Option B: Clone via Terminal
```bash
git clone https://github.com/DoctorxCH/PinguinPhone.git
cd PinguinPhone
```

---

## System Requirements

On **Fedora Workstation**, GTK4 and Libadwaita Python bindings are preinstalled. If anything is missing:

- **Fedora:**
  ```bash
  sudo dnf install python3-gobject gtk4 libadwaita android-tools
  ```
- **Ubuntu / Debian / Linux Mint:**
  ```bash
  sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 adb scrcpy
  ```
- **Arch Linux / Manjaro / EndeavourOS:**
  ```bash
  sudo pacman -S python-gobject gtk4 libadwaita android-tools scrcpy
  ```

*(If `adb` or `scrcpy` are not installed yet, PinguinPhone also offers an automatic one-click setup button inside the app.)*

---

## Installing PinguinPhone (no `sudo`)

```bash
cd PinguinPhone
./install.sh
```

This installs PinguinPhone into your home directory (`~/.local/share/pinguin-phone/app`, `~/.local/bin/pinguin-phone`, `.desktop` launcher, and SVG icon).

**Uninstall:**
```bash
./uninstall.sh
```

---

## More Pinguin Apps by DoctorxCH

| App | Description | Repository |
| --- | --- | --- |
| **PinguinInstaller** | Drag & drop installer for archives, AppImages, `.deb`, and `.exe` | [GitHub](https://github.com/DoctorxCH/PinguinInstaller) |
| **PinguinManager** | Task Manager, performance graphs, and logical storage analyzer | [GitHub](https://github.com/DoctorxCH/PinguinManager) |
| **PinguinTerminal** | Beginner-friendly terminal with live explanations and 1-click commands | [GitHub](https://github.com/DoctorxCH/PinguinTerminal) |
| **PinguinPhone** | Android screen mirroring, control, and USB file transfer | [GitHub](https://github.com/DoctorxCH/PinguinPhone) |
| **PinguinShot** | Screenshot studio, annotation editor, and system shortcut manager | [GitHub](https://github.com/DoctorxCH/PinguinShot) |

---

## Support the Project

PinguinPhone is free and open source. If this app saves you time, you can optionally support development via [buymeacoffee.com/doctorxch](https://buymeacoffee.com/doctorxch) or the QR code below:

<a href="https://buymeacoffee.com/doctorxch"><img src="src/pinguin_phone/assets/buymeacoffee_qr.png" alt="Buy Me a Coffee QR Code" width="130" /></a>

---

## Author & License

- **Author:** Martin Kurka ([DoctorxCH](https://github.com/DoctorxCH/PinguinPhone))
- **License:** MIT — see [LICENSE](LICENSE).
