"""Пише build/version_info.txt для PyInstaller (--version-file): версія й опис у «Властивостях» exe.

Exe без версії й опису антивіруси вважають підозрілішим, а людям у «Властивості → Подробиці» видно, що це.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bandsplit import __version__  # noqa: E402

nums = [int(x) for x in __version__.split(".")[:3]] + [0]
nums += [0] * (4 - len(nums))
ver = tuple(nums[:4])
TEMPLATE = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={ver}, prodvers={ver}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'BandSplit'),
      StringStruct('FileDescription', 'BandSplit — split songs into instruments'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('InternalName', 'BandSplit'),
      StringStruct('LegalCopyright', 'MIT License'),
      StringStruct('OriginalFilename', 'BandSplit.exe'),
      StringStruct('ProductName', 'BandSplit'),
      StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""

out = ROOT / "build" / "version_info.txt"
out.parent.mkdir(exist_ok=True)
out.write_text(TEMPLATE, encoding="utf-8")
print(out)
