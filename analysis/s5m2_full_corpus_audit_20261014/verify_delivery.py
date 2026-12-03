"""Delivery manifest for local tools/reports/evidence, excluding private root mappings."""
import argparse
import hashlib
import json
from pathlib import Path
HERE=Path(__file__).resolve().parent
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def selected(root=HERE):
    files = [p for p in root.rglob("*") if p.is_file() and p.name not in
            {"local_roots.json","delivery_manifest.json"} and "__pycache__" not in p.parts
            and not any(part.startswith("results_dev") for part in p.relative_to(root).parts)]
    # Path ordering differs between Windows and POSIX. Publish one explicit order.
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())

def verify(root=HERE):
    rows=json.loads((root/"delivery_manifest.json").read_text(encoding="utf-8"))["files"]
    paths=[r["path"] for r in rows]
    if len(paths)!=len(set(paths)):
        raise ValueError("Duplicate delivery path")
    actual={f.relative_to(root).as_posix() for f in selected(root)}
    if set(paths)!=actual:
        raise ValueError("Delivery file set differs")
    for r in rows:
        path=(root/r["path"]).resolve()
        if not path.is_relative_to(root.resolve()) or path.stat().st_size!=r["bytes"] or digest(path)!=r["sha256"]:
            raise ValueError("Delivery hash mismatch: "+r["path"])
    return len(rows)

def main():
    p=argparse.ArgumentParser();p.add_argument("--write-manifest",action="store_true");a=p.parse_args()
    target=HERE/"delivery_manifest.json"
    if a.write_manifest:
        rows=[]
        for f in selected():
            if f.suffix not in {".json",".md",".py",".log"} and f.name!=".gitignore":
                raise ValueError("Unexpected publication file: "+f.name)
            rows.append({"path":f.relative_to(HERE).as_posix(),"bytes":f.stat().st_size,"sha256":digest(f)})
        with target.open("x",encoding="utf-8",newline="\n") as h:json.dump({"schema_version":1,"files":rows},h,ensure_ascii=False,indent=2);h.write("\n")
    print(json.dumps({"delivery_files_verified":verify(),"all_exact":True}))
if __name__=="__main__":main()
