import io
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def docx_paragraphs(data):
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            if len(members) > 1000 or sum(member.file_size for member in members) > 40 * 1024 * 1024:
                raise ValueError("DOCX expanded size exceeds limit")
            if "[Content_Types].xml" not in archive.namelist():
                raise ValueError("Missing DOCX content types")
            if any(member.filename.endswith(".bin") for member in members):
                raise ValueError("Embedded binary content is unsupported")
            for member in members:
                if member.filename.endswith(".rels"):
                    relationships = ElementTree.fromstring(archive.read(member))
                    if any(item.get("TargetMode", "").lower() == "external" and
                           not item.get("Type", "").endswith("/hyperlink") for item in relationships):
                        raise ValueError("External DOCX dependency")
            root = ElementTree.fromstring(archive.read("word/document.xml"))
    except (BadZipFile, KeyError, RuntimeError, ElementTree.ParseError) as error:
        raise ValueError("Invalid DOCX") from error
    if root.tag != WORD + "document":
        raise ValueError("Invalid DOCX document root")
    return [
        "".join(node.text or "" for node in paragraph.iter(WORD + "t"))
        for paragraph in root.iter(WORD + "p")
    ]


def convert_docx(data):
    with TemporaryDirectory(prefix="xinglv-docx-") as directory:
        temp = Path(directory)
        source = temp / "source.docx"
        source.write_bytes(data)
        try:
            subprocess.run(
                [os.getenv("XINGLV_SOFFICE", "soffice"), "-env:UserInstallation=" + (temp / "profile").as_uri(),
                 "--headless", "--convert-to", "pdf", "--outdir", directory, str(source)],
                check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            output = temp / "source.pdf"
            if output.stat().st_size > 30 * 1024 * 1024:
                return None
            return output.read_bytes()
        except (OSError, subprocess.SubprocessError):
            return None
