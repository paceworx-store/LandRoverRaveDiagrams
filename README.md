# rave-pdf-decrypt

Remove the defunct DRM from **Land Rover RAVE** workshop-manual PDFs so they
open in any modern PDF viewer — no password, no 20-year-old Acrobat, with the
navigation menu and cross-document links still working.

RAVE ("Rover After-sales Vehicle Enquiry") was Land Rover's electronic
workshop-manual system, shipped on CD around 2001–2003. The CDs bundle an old
**Acrobat 4** build plus a `RAVE.exe` launcher, and the manual PDFs are locked
with a custom Acrobat security handler. On a modern OS (Windows 11, current
macOS) that old Acrobat won't run, so the manuals you legally own become
unreadable. This tool decrypts them back to plain PDFs.

> **Legality / intent.** This is an interoperability tool for people who own a
> RAVE disc and want to keep reading their own manuals after the original
> software stopped working. The scheme it breaks is a dead 2003-era
> expiry/DRM layer, not a copyright-licensing mechanism. Don't use it to
> redistribute Land Rover's copyrighted manuals. Do what's lawful where you live.

---

## How the protection works

The PDFs declare a custom security handler instead of standard Adobe encryption:

```
/Filter /CSML:MultiUser   /V 1   (RC4)
```

That handler lives in `Acrobat4/Reader/plug_ins/Expire.api` on the disc.
`RAVE.exe` runs as a DDE server and hands Acrobat an *obfuscated* password; the
plugin de-obfuscates it, derives the real file key, and opens the document.
Because the handler is custom, ordinary PDF tools (qpdf, pikepdf, Acrobat DC…)
can't open the files even if you know the password — they don't know how the
key is built.

Reverse-engineering `Expire.api` and `RAVE.exe` recovered the whole scheme:

1. **The DDE password payload** served by `RAVE.exe` is
   `[length byte][payload][path-checksum byte]`. Strip the checksum byte, then
   RC4-decrypt the payload with the key embedded in the plugin,
   `a7 f1 d9 2a 82`. Out come the two passwords (below).

2. **File key** (per document — depends on the file's `/ID`):

   ```
   userpad = pad("stR1Ctly;")                                 # Adobe 32-byte password padding
   filekey = MD5( userpad + /O + /P1(LE int32) + /E1 + /M1 + /ID[0] )[:5]
   ```

   The trick that defeats standard tools: the key folds in the handler's own
   `/E1` ("20030301") and `/M1` ("Expired") entries from the `/Encrypt`
   dictionary, on top of the usual `/O`, `/P1` and `/ID`.

3. **Per-object key & content** — textbook Adobe RC4 from there:

   ```
   objkey  = MD5( filekey + objnum(LE 3 bytes) + gen(LE 2 bytes) )[:10]
   plaintext = RC4( objkey, stored_bytes )                    # every string and stream
   ```

   Then drop the `/Encrypt` entry and write a clean, unencrypted PDF.

### The default passwords

These are **constant across every RAVE disc** — recovered from the DDE payload
as described above, in case you want to verify the scheme yourself:

| Role  | Password     |
|-------|--------------|
| User  | `stR1Ctly;`  |
| Owner | `balLR00m;`  |

(Yes — "Strictly" / "Ballroom". Someone at Land Rover liked the film.)

Note: you can't just type these into Acrobat. The password alone isn't enough —
the file key also mixes in `/E1` and `/M1`, which is exactly why this tool
reimplements the derivation rather than relying on a standard "remove password"
feature.

---

## Navigation (menu & links)

RAVE's navigation is built from PDF `/Launch` actions with **relative** paths —
the front-end menu (`rave-lr.pdf`) and the contents bookmarks in
`pdf/library/libl*.pdf` launch sibling PDFs. Individual manual pages generally
have no links of their own.

By default this tool rewrites each `/Launch` into a standard **`/GoToR`**
remote-goto (keeping the relative `/F` path, adding `/D [0 /Fit]`). Modern
desktop viewers follow `/GoToR` links without the old "launch an external
application" security prompt.

For links to work you must **keep the folder tree intact** — the output
mirrors the disc layout so the relative paths still resolve. Set
`CONVERT_LAUNCH_TO_GOTOR = False` in `ravedecrypt.py` to leave the actions as
the original `/Launch`.

**Viewer note:** browser PDF viewers (Edge, Chrome) block local cross-file
links for security, so the menu won't jump. Use a real desktop reader —
**Adobe Acrobat Reader DC, Foxit, SumatraPDF, or PDF-XChange** — and open the
decrypted `rave-lr.pdf` (or your disc's top-level menu PDF) as the entry point.

---

## Install

Requires **Python 3.9+** and [`pypdf`](https://pypi.org/project/pypdf/):

```bash
pip install -r requirements.txt
```

> On Windows, the `python` on your PATH may be the Microsoft Store stub. Use
> your real interpreter (e.g.
> `C:\Users\<you>\AppData\Local\Programs\Python\Python313\python.exe`) if
> `python` does nothing.

## Usage

**One file:**

```bash
python ravedecrypt.py "input.pdf" "output.pdf"
```

**A whole disc** (decrypts PDFs, copies everything else, mirrors the tree):

```bash
python batch.py "D:\Rave (RR '02 _ RR P38 _ Defender)" "C:\Users\me\Desktop\PDFs_decrypted"
```

The batch runner:

- walks the source folder recursively;
- decrypts every CSML:MultiUser PDF into the mirrored output path;
- copies non-encrypted files (images, non-RAVE PDFs, etc.) as-is;
- falls back to copying the original if any single file fails, so nothing is lost;
- writes a summary and any failures to `<OUT>\_decrypt_log.txt`.

Originals are never modified — output goes to a separate parallel folder.

---

## Files

| File             | What it does                                                        |
|------------------|---------------------------------------------------------------------|
| `ravedecrypt.py` | The decryptor — key derivation, RC4, `/Launch`→`/GoToR`, PDF writer. |
| `batch.py`       | Walks a disc tree and decrypts/copies into a parallel folder.        |
| `requirements.txt` | `pypdf`.                                                           |

## Implementation notes / gotchas

If you're adapting the code, these cost real time to work out:

- **Iterate every object via `reader.xref`**, not `range(1, /Size)` — some files
  have objects numbered beyond `/Size` from incremental updates.
- **Read dict values with `raw_get`** and never resolve `IndirectObject`s during
  the walk — `/Parent` back-references form cycles that otherwise blow the
  recursion limit.
- A **top-level indirect object that is a bare string** must be *replaced* by its
  decrypted value (you can't mutate a string in place) — capture the return of
  the decrypt call for every object.
- The output is serialized by hand (classic `xref` table + trailer, no
  `/Encrypt`) to preserve original object numbers and dodge indirect-reference
  cycles that trip up high-level "clone document" helpers.

---

*Reverse-engineered and tested against UK / non-NAS RAVE discs. Provided as-is,
for lawful personal interoperability.*
