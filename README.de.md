[English](README.md) · **Deutsch**

# PinguinPhone

**Android-Handy per USB-Kabel anstecken — Bildschirm spiegeln, mit Maus & Tastatur bedienen und Dateien übertragen.**

PinguinPhone ist eine anfängerfreundliche **GTK4 + Libadwaita**-Kontrollzentrale für Fedora & Linux. Ohne Terminal-Kenntnisse: Die App führt dich Schritt für Schritt, richtet `adb` und `scrcpy` auf Wunsch mit einem Klick ein, spiegelt dein Handy-Display flüssig und bietet einen einfachen zweiseitigen Dateitransfer per Kabel.

Erstellt von **Martin Kurka ([DoctorxCH](https://github.com/DoctorxCH/PinguinPhone))** · [☕ Buy Me a Coffee](https://buymeacoffee.com/doctorxch)

---

## Funktionen

- **Anfängerfreundliche 1-Klick-Einrichtung:** Erkennt fehlende Werkzeuge (`adb`, `scrcpy`) automatisch. Unter **Fedora** wird `adb` bequem über `pkexec dnf` installiert und die offizielle Linux-Version von `scrcpy` direkt ins Benutzerverzeichnis (`~/.local/share/pinguin-phone/tools/scrcpy`) geladen — ganz ohne COPR oder Kompilieren.
- **Geführter USB-Assistent:** Zeigt eine klare 3-Schritte-Anleitung für „USB-Debugging“, weist darauf hin, wenn am Handy *„Zulassen“* angetippt werden muss, und erkennt sogar den **MTP-Dateiübertragungsmodus** als sofortige Übergangslösung.
- **Flüssige Bildschirmspiegelung & Steuerung:**
  - Tippen, wischen und schreiben direkt mit PC-Maus und -Tastatur.
  - Gemeinsame Zwischenablage (`Strg+C` / `Strg+V`) und Drag & Drop für Dateien oder `.apk`-Apps direkt ins Spiegelfenster.
  - Einfache Qualitäts-Stufen (*Flüssig*, *Hoch*, *Sparsam*), optional *Handy-Display ausschalten*, *Ton über PC*, *Handy wach halten* und **1-Klick-Screenshot** in `~/Bilder/PinguinPhone`.
- **Einfacher Kabel-Datentransfer:**
  - Schnellzugriff auf **Fotos (`DCIM/Camera`)**, **Downloads**, **Dokumente** und **Bilder**.
  - Dateien einfach per Drag & Drop vom PC-Dateimanager aufs Handy ziehen, ausgewählte Dateien/Ordner nach `~/Downloads/PinguinPhone` herunterladen, Ordner anlegen oder sicher löschen.

---

## PinguinPhone herunterladen

### Option A: ZIP von GitHub laden (ohne `git`)
1. Öffne [https://github.com/DoctorxCH/PinguinPhone](https://github.com/DoctorxCH/PinguinPhone).
2. Klicke auf **Code → Download ZIP** und entpacke das Archiv (z. B. nach `~/Downloads/PinguinPhone`).

### Option B: Per Terminal klonen
```bash
git clone https://github.com/DoctorxCH/PinguinPhone.git
cd PinguinPhone
```

---

## Systemvoraussetzungen

Unter **Fedora Workstation** sind GTK4 und Libadwaita bereits vorinstalliert. Falls etwas fehlt:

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

*(Falls `adb` oder `scrcpy` noch fehlen, bietet PinguinPhone direkt beim Start einen automatischen 1-Klick-Einrichtungsbutton an.)*

---

## Installation (ohne `sudo`)

```bash
cd PinguinPhone
./install.sh
```

Installiert PinguinPhone sauber in dein Benutzerverzeichnis (`~/.local/share/pinguin-phone/app`, `~/.local/bin/pinguin-phone`, `.desktop`-Starter und SVG-Icon).

**Deinstallation:**
```bash
./uninstall.sh
```

---

## Weitere Pinguin-Apps von DoctorxCH

| App | Beschreibung | Repository |
| --- | --- | --- |
| **PinguinInstaller** | Drag-&-Drop-Installer für Archive, AppImages, `.deb` und `.exe` | [GitHub](https://github.com/DoctorxCH/PinguinInstaller) |
| **PinguinManager** | Task-Manager, Leistungsdiagramme und logische Speicheranalyse | [GitHub](https://github.com/DoctorxCH/PinguinManager) |
| **PinguinTerminal** | Einsteigerfreundliches Terminal mit Live-Erklärungen und 1-Klick-Befehlen | [GitHub](https://github.com/DoctorxCH/PinguinTerminal) |
| **PinguinPhone** | Android-Bildschirmspiegelung, Steuerung und USB-Dateitransfer | [GitHub](https://github.com/DoctorxCH/PinguinPhone) |
| **PinguinShot** | Screenshot-Studio, Anmerkungs-Editor und Tastenkürzel-Manager | [GitHub](https://github.com/DoctorxCH/PinguinShot) |

---

## Projekt unterstützen

PinguinPhone ist kostenlos und Open Source. Wenn dir die App Zeit spart, kannst du die Entwicklung optional über [buymeacoffee.com/doctorxch](https://buymeacoffee.com/doctorxch) oder per QR-Code unterstützen:

<a href="https://buymeacoffee.com/doctorxch"><img src="src/pinguin_phone/assets/buymeacoffee_qr.png" alt="Buy Me a Coffee QR Code" width="130" /></a>

---

## Autor & Lizenz

- **Autor:** Martin Kurka ([DoctorxCH](https://github.com/DoctorxCH/PinguinPhone))
- **Lizenz:** MIT — siehe [LICENSE](LICENSE).
