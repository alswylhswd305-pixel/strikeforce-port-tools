# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""zip_peek.py -- list a zip WITHOUT extracting or running anything, flag risky entries, and (optionally) extract into a NEW empty folder.
  python -I zip_peek.py ARCHIVE.zip                 # list only
  python -I zip_peek.py ARCHIVE.zip --extract DIR   # DIR must not exist or be empty; refuses path traversal / absolute paths
"""
import argparse, os, sys, zipfile

RISKY = (".exe", ".dll", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jse", ".wsf", ".lnk", ".scr", ".msi", ".com", ".jar", ".hta", ".reg", ".sys")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("zip"); ap.add_argument("--extract", default=None)
    a = ap.parse_args()
    z = zipfile.ZipFile(a.zip)
    bad = z.testzip()
    print("archive:", a.zip, "| entries:", len(z.namelist()), "| testzip:", bad or "ok")
    tot = 0
    for i in z.infolist():
        tot += i.file_size
        flag = []
        n = i.filename.replace("\\", "/")
        if n.startswith("/") or ".." in n.split("/") or (len(n) > 1 and n[1] == ":"):
            flag.append("PATH-TRAVERSAL")
        if n.lower().endswith(RISKY):
            flag.append("EXECUTABLE/SCRIPT")
        print("  %-60s %10d %s" % (n, i.file_size, " ".join(flag)))
    print("total uncompressed bytes:", tot)
    if a.extract:
        d = os.path.abspath(a.extract)
        if os.path.exists(d) and os.listdir(d):
            sys.exit("refusing: %s is not empty" % d)
        os.makedirs(d, exist_ok=True)
        for i in z.infolist():
            n = i.filename.replace("\\", "/")
            if n.startswith("/") or ".." in n.split("/") or (len(n) > 1 and n[1] == ":"):
                sys.exit("refusing: unsafe path " + n)
        z.extractall(d)
        print("extracted to", d)


if __name__ == "__main__":
    main()
