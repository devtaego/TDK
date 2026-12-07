"""Apply a connected-tool receipt to the matching local ECOS manifest."""
import argparse
import json
from pathlib import Path
import re

from collect_indicators import digest


def record(run):
    manifest_path = run / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    batch = json.loads((run / "service-batch.json").read_text(encoding="utf-8"))
    if digest(batch) != manifest["batch_sha256"]:
        raise ValueError("Local service batch changed.")
    wrapped = json.loads((run / "supabase-result.json").read_text(encoding="utf-8"))
    if wrapped.get("isError"):
        raise ValueError("Service operation failed.")
    envelope = json.loads(wrapped["content"][0]["text"])
    text = envelope["result"]
    match = re.search(r"<untrusted-data-[^>]+>\s*(\[.*\])\s*</untrusted-data-[^>]+>", text, re.S)
    if not match:
        raise ValueError("Unrecognized service receipt.")
    receipt = json.loads(match[1])[0]["sync_ecos_observations"]
    if receipt["run_id"] != manifest["run_id"] or receipt["observations"] != manifest["service_observations"] or receipt["service_start"] != manifest["service_start"] or receipt["service_end"] != manifest["requested_end"]:
        raise ValueError("Service receipt does not match local run.")
    manifest.update(supabase_applied=True, service_receipt=receipt)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    record(parser.parse_args().run)
