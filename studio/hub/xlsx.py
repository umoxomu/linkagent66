# -*- coding: utf-8 -*-
"""极简 xlsx 读取器：只用标准库，够读账号清单。"""
import re
import zipfile
from xml.etree import ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
T = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"


def _col_idx(ref):
    m = re.match(r"([A-Z]+)", ref or "")
    if not m:
        return 0
    n = 0
    for ch in m.group(1):
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_sheets(path):
    """返回 {sheet名: [[cell,...], ...]}，空行已去掉。"""
    z = zipfile.ZipFile(path)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
        for si in root.findall("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter(T)))
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    relmap = {r.get("Id"): r.get("Target") for r in rels}
    out = {}
    for sh in wb.find("m:sheets", NS):
        rid = sh.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        name = sh.get("name")
        target = relmap.get(rid, "")
        if not target:
            continue
        if not target.startswith("xl/"):
            target = "xl/" + target.lstrip("/")
        try:
            ws = ET.fromstring(z.read(target))
        except KeyError:
            continue
        rows = []
        for row in ws.iter("{%s}row" % NS["m"]):
            vals = {}
            for c in row:
                ref, typ = c.get("r"), c.get("t")
                v = c.find("m:v", NS)
                isel = c.find("m:is", NS)
                if typ == "s" and v is not None:
                    val = shared[int(v.text)]
                elif typ == "inlineStr" and isel is not None:
                    val = "".join(x.text or "" for x in isel.iter(T))
                elif v is not None:
                    val = v.text
                else:
                    continue
                vals[_col_idx(ref)] = val
            if vals:
                rows.append([vals.get(i, "") for i in range(max(vals) + 1)])
        out[name] = rows
    return out