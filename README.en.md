# songbo-tool — Broadcast Delivery Tool

Format converter **and** technical QC checker for TV playout: turn any video file into the station delivery format (MXF / MPEG-2 422P@HL / 1080i50 / two discrete mono PCM tracks), and check existing files against the same spec, listing every mismatch and giving a pass/fail verdict.

GUI is tkinter, conversion and checks are driven by ffmpeg. Ships as a **portable Windows package — download, unzip, run. No installer, no Python, no ffmpeg, no runtime to install.**

[中文说明](README.md)

![UI](screenshots/界面-绿色版.png)

## Features

- **① Convert** — any input format → delivery format. Single file or whole folder (batch). A per-item check sheet is produced automatically after encoding.
- **② QC / technical review** — checks a file item by item, prints a verdict (`compliant` / `not compliant`) plus a fix hint for each failed item; report export supported.
- **Two specs** — `播出50M码流` (50 Mbps) and `播出25M码流` (25 Mbps); identical in every parameter except video bitrate.
- **Startup defaults** — single-file mode, deep checks off.
- Chinese UI throughout; no console window ever flashes.

### Delivery spec

| Item | Value |
|---|---|
| Container | MXF OP1a, start timecode 00:00:00:00 |
| Video codec | MPEG-2, 4:2:2 Profile@High Level (422P@HL) |
| Resolution / rate | 1920×1080 / 25 fps |
| Scan | Interlaced, top field first (TFF) |
| Pixel format | yuv422p, bt709 matrix |
| Bitrate | 50 Mbps CBR (`播出50M码流`) or 25 Mbps CBR (`播出25M码流`) |
| GOP | 13 frames, 2 B-frames, constant I-frame spacing |
| Audio | **A1 and A2 as two separate mono tracks**, PCM 16-bit / 48 kHz (not one stereo track) |

> QC judges bitrate as a range: any measured video bitrate between **25 and 50 Mbps** passes; encoding still targets the spec you selected (50M or 25M).

![QC](screenshots/界面-技审.png)

## Quick start

Download `songbo-tool-v1.0.4-win64-green.zip` from [Releases](https://github.com/dytv/songbo-tool/releases/latest), unzip anywhere, double-click `启动送播工具.exe`. That is the whole installation.

**Windows 7 / Server 2008 R2 note**: on these older systems, Explorer's built-in ZIP support mishandles Chinese file names marked UTF-8 and may report "the compressed folder is invalid". The v1.0.3 package uses GBK file-name encoding so a plain double-click works. If the machine has no Compressed Folders feature at all (Server 2008 does not install it by default), unpack with [7-Zip](https://www.7-zip.org/), or simply copy the already-extracted `送播工具_绿色版` folder onto the machine and run it from there. On a non-Chinese-locale machine use `songbo-tool-v1.0.4-win64-green-utf8.zip` instead — same content, file names stored as UTF-8.

### Nothing happens when you double-click

The launcher is a small native program that depends only on system DLLs. It writes its startup trace to `启动日志.txt` next to itself, and pops a dialog with the exit code and the log tail if startup fails. Check in this order:

1. **Dialog says the Universal C Runtime (UCRT) is missing** — Windows 7 / Server 2008 R2 need system update KB2999226 (VC++ 2015 redistributable). The package already carries it: `系统补丁\KB2999226-Windows6.1-x64.msu` (Microsoft-signed). Double-click it, reboot, and the portable package runs as before. Windows 10/11 already ship it.
2. **Dialog says python or the main script is missing** — the archive was not fully extracted; extract the whole folder again.
3. **Still silent** — run `排查用-命令行启动.bat`. It opens a console, prints the Python version, the ffmpeg version and the full traceback, then waits for a key press.

Also make sure the machine is **64-bit** (the package is a 64-bit build; 32-bit systems cannot run it), and never copy the .exe out on its own — it needs the `python\` and `ffmpeg\` folders beside it.

Nothing else is needed — the package already contains:

- Python 3.8.10 (64-bit, with tkinter) in `python\`
- ffmpeg / ffprobe 7.1.1 essentials in `ffmpeg\bin\`
- the specs in `规范\`, plus the launcher and the Chinese manual

No admin rights, no network, no registry writes. Works on Windows 7 / 10 / 11 (64-bit).

**From source** (developers):

```bash
# Python 3.8+ (3.8 is the last version supporting Windows 7); ffmpeg/ffprobe on the machine
python 送播工具.py
```

The program prefers `ffmpeg\bin\ffmpeg.exe` next to itself, then `C:\ffmpeg\bin`, `/usr/local/bin` and similar, and finally `PATH`.

## Command line

```bash
# inspect streams
python broadcast_conform.py probe clip.mxf

# convert to 50 Mbps spec
python broadcast_conform.py convert clip.mp4 -o out.mxf --spec 规范/播出50M码流.json

# convert a whole folder to the 25 Mbps spec
python broadcast_conform.py convert D:\incoming --outdir D:\delivered --spec 规范/播出25M码流.json

# QC
python 送播工具.py --cli out.mxf --spec 规范/播出50M码流.json

# derive a spec from an already-accepted programme file
python broadcast_conform.py learn reference.mxf -o 规范/custom.json
```

## Layout

```
送播工具.py            GUI: convert + QC
broadcast_conform.py   engine: probe / learn / convert / verify (also usable standalone)
规范/                  spec JSON files (50M, 25M)
规范/其他规范/          extra specs (H.264, SD, TS) — hidden from the dropdown by default
launcher/              windowless launcher source (C, TinyCC) + fallback VBS / BAT
docs/                  user manual, BUILD.md
legacy/                earlier split versions (converter, checker), kept for reference
```

## Spec files

A spec is plain JSON; edit numbers, no code change needed:

```json
{
  "container": { "format": "mxf", "ext": ".mxf", "timecode": "00:00:00:00" },
  "video": {
    "codec": "mpeg2video", "profile_level": "422P@HL",
    "width": 1920, "height": 1080, "fps": 25,
    "scan": "interlaced", "field_order": "tt", "pix_fmt": "yuv422p",
    "bit_rate": 50000000, "bit_rate_range": [25000000, 50000000],
    "gop": 13, "bf": 2, "colorspace": "bt709"
  },
  "audio": {
    "codec": "pcm_s16le", "sample_rate": 48000, "bits": 16,
    "tracks": [{ "channels": 1, "layout": "mono", "name": "A1" },
               { "channels": 1, "layout": "mono", "name": "A2" }]
  }
}
```

- `bit_rate` — encoding target
- `bit_rate_range` — accepted range for QC; if absent, `bit_rate` ±10% is used
- `audio.tracks` — number of audio tracks; when the source has fewer, the program splits channels into A1/A2

## Implementation notes (lessons learned)

- Interlaced encoding needs `-flags +ildct+ilme` plus the `setfield=tff` filter, otherwise the output is flagged progressive or gets the wrong field order.
- Constant GOP-13 requires `-g 13 -sc_threshold 1000000000 -force_key_frames "expr:gte(n,n_forced*13)"`; `-g` alone drops one frame.
- The `mxf_d10` muxer rejects generic mpeg2video (frame-size mismatch) — use the plain `mxf` muxer.
- Never map both audio tracks from `0:a:0`, or A1/A2 end up identical; map each track, or `asplit` and pick channels.
- On Windows, a GUI-subsystem process (pythonw) that spawns ffmpeg flashes a console window unless every child gets `CREATE_NO_WINDOW`.

## Building the portable package

See [docs/BUILD.md](docs/BUILD.md).

## License

MIT — see [LICENSE](LICENSE). The release package bundles ffmpeg (GPL/LGPL) and Python (PSF license); keep their license files when redistributing.

## Disclaimer

The spec values were derived from one real delivered programme file. Playout systems differ between stations — verify against your own accepted file, or simply edit `规范/*.json`.
