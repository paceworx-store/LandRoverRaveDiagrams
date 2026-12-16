"""Batch-decrypt a whole RAVE disc tree into a parallel output folder.

Walks SRC recursively. Every RAVE (CSML:MultiUser) PDF is decrypted into the
mirrored path under OUT; every other file is copied as-is, so the folder tree
stays intact and the manual's relative cross-file links keep working. If a
single PDF fails to decrypt, the original is copied instead so nothing is lost,
and the failure is recorded in OUT/_decrypt_log.txt.

Usage:
    python batch.py <SRC_folder> <OUT_folder>

Example:
    python batch.py "D:\\Rave (RR '02 _ RR P38 _ Defender)" "C:\\Users\\me\\Desktop\\PDFs_decrypted"
"""
import os, sys, shutil, time, importlib.util, logging, warnings
logging.disable(logging.CRITICAL)
warnings.filterwarnings("ignore")

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("rd", os.path.join(HERE, "ravedecrypt.py"))
rd = importlib.util.module_from_spec(spec); spec.loader.exec_module(rd)

def run(src_root, out_root):
    os.makedirs(out_root, exist_ok=True)
    log_path = os.path.join(out_root, "_decrypt_log.txt")
    files = []
    for dirpath, _, names in os.walk(src_root):
        for n in names:
            files.append(os.path.join(dirpath, n))
    total = len(files)
    dec = cop = fail = 0
    failures = []
    t0 = time.time()
    with open(log_path, "w", encoding="utf-8") as log:
        log.write(f"RAVE decrypt log — {total} files\n\n")
        for i, src in enumerate(files, 1):
            rel = os.path.relpath(src, src_root)
            dst = os.path.join(out_root, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            try:
                is_pdf = src.lower().endswith(".pdf")
                data = open(src, "rb").read() if is_pdf else b""
                if is_pdf and rd.is_rave(data):
                    res = rd.decrypt_pdf(src, dst)
                    if res.startswith("ok"):
                        dec += 1
                    else:
                        shutil.copy2(src, dst); cop += 1
                else:
                    shutil.copy2(src, dst); cop += 1
            except Exception as e:
                fail += 1
                failures.append(rel)
                log.write(f"FAIL: {rel}\n    {e}\n"); log.flush()
                try:
                    if not os.path.exists(dst): shutil.copy2(src, dst)
                except Exception:
                    pass
            if i % 50 == 0 or i == total:
                el = time.time() - t0
                print(f"[{i}/{total}] decrypted={dec} copied={cop} failed={fail}  ({el:.0f}s)", flush=True)
        log.write(f"\nDONE decrypted={dec} copied={cop} failed={fail}\n")
    print(f"COMPLETE decrypted={dec} copied={cop} failed={fail}")
    if failures:
        print("Failures (also in log):")
        for f in failures[:40]:
            print("  ", f)

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: python batch.py <SRC_folder> <OUT_folder>")
        sys.exit(2)
    run(sys.argv[1], sys.argv[2])
