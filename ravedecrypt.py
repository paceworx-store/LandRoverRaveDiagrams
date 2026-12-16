"""Decrypt Land Rover RAVE (CSML:MultiUser) PDFs into plain, password-free PDFs.

RAVE workshop-manual CDs protect their PDFs with a custom Acrobat 4 plugin,
Expire.api, which registers the security handler  /Filter /CSML:MultiUser .
RAVE.exe feeds Acrobat an obfuscated password over DDE, so only the bundled
old Acrobat can open them. This reverses the whole scheme so the PDFs open in
any modern viewer with no password.

Key derivation (reverse-engineered from Expire.api / RAVE.exe):
  userpad  = pad("stR1Ctly;")                        # user password, Adobe 32-byte padding
  filekey  = MD5(userpad + /O + /P1(LE32) + /E1 + /M1 + /ID[0])[:5]
  objkey   = MD5(filekey + objnum(LE3) + gen(LE2))[:10]
  content  = RC4(objkey, stored_bytes)               # standard Algorithm 3.1

The twist that defeats off-the-shelf PDF tools: the file key folds in the
custom /E1 ("20030301") and /M1 ("Expired") entries from the /Encrypt dict,
not just the standard /O /P /ID. Everything after that is textbook Adobe RC4.

Usage:
    python ravedecrypt.py input.pdf output.pdf
"""
import sys, re, io, hashlib, struct
sys.setrecursionlimit(100000)
from pypdf import PdfReader
from pypdf.generic import (DictionaryObject, ArrayObject, StreamObject,
                           ByteStringObject, TextStringObject, IndirectObject,
                           NameObject, NumberObject)

# Convert RAVE's /Launch cross-document links into standard /GoToR remote-gotos
# so modern desktop viewers follow the manual's menu/links without the old
# "launch application" security prompt. Set False to leave actions untouched.
CONVERT_LAUNCH_TO_GOTOR = True

# Adobe's standard 32-byte password padding string (PDF spec, Algorithm 3.2).
PAD = bytes([0x28,0xBF,0x4E,0x5E,0x4E,0x75,0x8A,0x41,0x64,0x00,0x4E,0x56,0xFF,0xFA,0x01,0x08,
             0x2E,0x2E,0x00,0xB6,0xD0,0x68,0x3E,0x80,0x2F,0x0C,0xA9,0xFE,0x64,0x53,0x69,0x7A])

# The RAVE "user" password, recovered from RAVE.exe's DDE payload (see README).
USERPW = b"stR1Ctly;"

def rc4(key, data):
    S = list(range(256)); j = 0
    for i in range(256):
        j = (j + S[i] + key[i % len(key)]) & 0xFF; S[i], S[j] = S[j], S[i]
    out = bytearray(); i = j = 0
    for ch in data:
        i = (i + 1) & 0xFF; j = (j + S[i]) & 0xFF; S[i], S[j] = S[j], S[i]
        out.append(ch ^ S[(S[i] + S[j]) & 0xFF])
    return bytes(out)

def raw_bytes(x):
    try: return x.get_original_bytes()
    except Exception:
        if isinstance(x, str): return x.encode("latin1")
        return bytes(x)

def is_rave(data):
    return b"/CSML:MultiUser" in data

def compute_filekey(encobj, id0):
    O  = raw_bytes(encobj["/O"])[:32]
    P1 = int(encobj["/P1"])
    E1 = raw_bytes(encobj["/E1"]) if encobj.get("/E1") is not None else b""
    M1 = raw_bytes(encobj["/M1"]) if encobj.get("/M1") is not None else b""
    userpad = (USERPW + PAD)[:32]
    seq = userpad + O + struct.pack("<i", P1) + E1 + M1 + id0
    return hashlib.md5(seq).digest()[:5]

def objkey(filekey, num, gen):
    return hashlib.md5(filekey + struct.pack("<I", num)[:3] + struct.pack("<I", gen)[:2]).digest()[:10]

def decrypt_value(v, k):
    # Never follow IndirectObject references (they are separate numbered
    # objects, decrypted on their own); use raw_get so dict access does not
    # auto-resolve them (which would recurse through /Parent cycles).
    if isinstance(v, IndirectObject):
        return v
    if isinstance(v, StreamObject):
        if getattr(v, "_data", None):
            v._data = rc4(k, v._data)
        for key in list(v.keys()):
            v[key] = decrypt_value(v.raw_get(key), k)
        return v
    if isinstance(v, DictionaryObject):
        for key in list(v.keys()):
            v[key] = decrypt_value(v.raw_get(key), k)
        # Convert RAVE's /Launch cross-document actions into the standard
        # /GoToR remote-goto, which modern viewers follow without the
        # "launch application" security prompt. Keep the (relative) /F path.
        if (CONVERT_LAUNCH_TO_GOTOR and v.get("/S") == "/Launch"
                and "/F" in v and "/Win" not in v):
            v[NameObject("/S")] = NameObject("/GoToR")
            if "/D" not in v:
                v[NameObject("/D")] = ArrayObject([NumberObject(0), NameObject("/Fit")])
        return v
    if isinstance(v, ArrayObject):
        for i in range(len(v)):
            v[i] = decrypt_value(v[i], k)
        return v
    if isinstance(v, (ByteStringObject, TextStringObject)):
        return ByteStringObject(rc4(k, raw_bytes(v)))
    return v  # numbers, names, booleans: untouched

def decrypt_pdf(in_path, out_path):
    data = open(in_path, "rb").read()
    if not is_rave(data):
        return "skip-not-rave"
    encnum = int(re.search(rb"/Encrypt\s+(\d+)\s+(\d+)\s+R", data).group(1))
    stripped = re.sub(rb"/Encrypt\s+\d+\s+\d+\s+R", b"", data)
    reader = PdfReader(io.BytesIO(stripped))
    encobj = IndirectObject(encnum, 0, reader).get_object()
    id0 = raw_bytes(reader.trailer["/ID"][0])
    filekey = compute_filekey(encobj, id0)
    # Gather every (num, gen) the xref knows about (files may have objects
    # numbered beyond /Size due to incremental updates).
    entries = {}
    for gen, table in reader.xref.items():
        for num in table:
            entries[num] = gen
    size = int(reader.trailer["/Size"])
    for num in range(1, size + 1):
        entries.setdefault(num, 0)
    objects = {}
    for num, gen in entries.items():
        if num == encnum:
            continue
        try:
            obj = IndirectObject(num, gen, reader).get_object()
        except Exception:
            continue
        if obj is None:
            continue
        # Capture the return: dicts/streams/arrays mutate in place, but a
        # top-level indirect STRING object must be replaced by the returned value.
        obj = decrypt_value(obj, objkey(filekey, num, gen))
        objects[num] = (gen, obj)

    # Root object number and raw /ID, taken from the original trailer bytes.
    root_num = int(re.search(rb"/Root\s+(\d+)\s+\d+\s+R", data).group(1))
    idm = re.search(rb"/ID\s*\[(.*?)\]", data, re.S)
    id_raw = b"/ID [" + idm.group(1) + b"]" if idm else b""

    max_num = max(objects) if objects else 0
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for num in range(1, max_num + 1):
        if num not in objects:
            continue
        gen, obj = objects[num]
        offsets[num] = out.tell()
        out.write(f"{num} {gen} obj\n".encode("latin1"))
        obj.write_to_stream(out)
        out.write(b"\nendobj\n")
    xref_pos = out.tell()
    out.write(b"xref\n")
    out.write(f"0 {max_num + 1}\n".encode("latin1"))
    out.write(b"0000000000 65535 f \n")
    for num in range(1, max_num + 1):
        if num in offsets:
            out.write(f"{offsets[num]:010d} 00000 n \n".encode("latin1"))
        else:
            out.write(b"0000000000 65535 f \n")
    out.write(b"trailer\n")
    out.write(f"<< /Size {max_num + 1} /Root {root_num} 0 R ".encode("latin1"))
    out.write(id_raw)
    out.write(b" >>\n")
    out.write(b"startxref\n")
    out.write(f"{xref_pos}\n".encode("latin1"))
    out.write(b"%%EOF\n")
    with open(out_path, "wb") as f:
        f.write(out.getvalue())
    return "ok filekey=" + filekey.hex()

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python ravedecrypt.py input.pdf output.pdf")
        sys.exit(2)
    print(decrypt_pdf(sys.argv[1], sys.argv[2]))
