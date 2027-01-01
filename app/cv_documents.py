"""Private CV conversion. No uploaded filename is used as a path."""
import io
from pathlib import Path
import re
import subprocess
import tempfile
from xml.etree import ElementTree
from zipfile import ZipFile

MAX_FILE = 5 * 1024 * 1024


def convert(command, data, limit):
    with tempfile.TemporaryFile() as output:
        subprocess.run(["prlimit", "--as=536870912", "--cpu=8", f"--fsize={limit}", "--", *command],
                       input=data, stdout=output, stderr=subprocess.DEVNULL, check=True, timeout=12,
                       env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
        output.seek(0)
        return output.read(limit)


def extract(data, suffix):
    if not 0 < len(data) <= MAX_FILE:
        raise ValueError
    if suffix == ".pdf" and data.startswith(b"%PDF-"):
        raw = convert(["pdftotext", "-layout", "-nopgbrk", "-", "-"], data, 131072).decode()
        # Merge wrapped lines within a paragraph, keeping separate sections.
        rows = []
        for line in raw.splitlines():
            line = re.sub(r"\s{2,}", "  ", line.strip())
            if (line and rows and rows[-1] and not rows[-1].endswith((".", "!", "?", ":"))
                    and not rows[-1].isupper() and line[0].islower() and "  " not in line
                    and "@" not in rows[-1] and "  " not in rows[-1]):
                rows[-1] += " " + line
            else:
                rows.append(line)
    elif suffix == ".docx":
        with ZipFile(io.BytesIO(data)) as archive:
            part = archive.getinfo("word/document.xml")
            if part.file_size > 2_000_000 or part.flag_bits & 1:
                raise ValueError
            xml = archive.read(part)
        if b"<!" in xml or b"\x00" in xml:
            raise ValueError
        root = ElementTree.fromstring(xml)
        w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        rows = ["".join(t.text or "" for t in p.iter(w+"t")) for p in root.iter(w+"p")]
    elif suffix == ".doc" and data.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        rows = convert(["antiword", "-w", "0", "-"], data, 131072).decode().splitlines()
    else:
        raise ValueError
    text = "\n".join(re.sub(r"^[•●▪]\s*", "- ", line.strip()) for line in rows if line.strip()) + "\n"
    if not 50 <= len(text.encode()) <= 65536 or len(text.splitlines()) > 500 or "\x00" in text:
        raise ValueError
    return text


def portrait(data):
    """Use only a single, portrait-shaped first-page image. Preview before accepting."""
    try:
        args = ["pdfimages", "-f", "1", "-l", "1"]
        rows = convert(args + ["-list", "-"], data, 32768).decode().splitlines()[2:]
        if len(rows) != 1:
            return b""
        fields = rows[0].split()
        width, height = map(int, fields[3:5])
        if fields[2] != "image" or not (120 <= width <= height <= 1800 and width >= height * .60):
            return b""
        with tempfile.TemporaryDirectory() as tmp:
            convert(args + ["-png", "-", str(Path(tmp)/"cv")], data, MAX_FILE)
            return (Path(tmp)/"cv-000.png").read_bytes()
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return b""


def pdf(text, photo=b""):
    result = convert(["/usr/bin/python3", "-I", str(Path(__file__).with_name("cv_pdf.py"))],
                     len(photo).to_bytes(4, "big") + photo + text.encode(), MAX_FILE)
    if not result.startswith(b"%PDF-") or not result.rstrip().endswith(b"%%EOF"):
        raise ValueError
    return result
