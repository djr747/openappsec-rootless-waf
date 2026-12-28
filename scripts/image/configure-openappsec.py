#!/usr/bin/env python3
"""Configure the real open-appsec exporter and local agent settings in the image seed."""
import json
import sys
from pathlib import Path

seed = Path(sys.argv[1])
exporter = seed / "cp-nano-prometheus-conf.json"
config = json.loads(exporter.read_text())
config["connection"]["Nano service API Allow Get From External IP"] = [{"value": False}]
exporter.write_text(json.dumps(config, indent=2) + "\n")

# Keep the native exporter diagnostic file useful when an end-to-end scrape
# fails; this is local component logging, not an external metrics label.
debug_path = seed / "cp-nano-prometheus-debug-conf.json"
debug = json.loads(debug_path.read_text())
debug_entries = debug.get("Debug")
if debug_entries is None:
    debug_entries = []
if not isinstance(debug_entries, list):
    raise ValueError("Debug must be a list")
for debug_entry in debug_entries:
    if not isinstance(debug_entry, dict):
        raise ValueError("Debug entries must be objects")
    streams = debug_entry.get("Streams")
    if streams is None:
        streams = []
    if not isinstance(streams, list):
        raise ValueError("Debug Streams must be a list")
    for stream in streams:
        if not isinstance(stream, dict):
            raise ValueError("Debug stream entries must be objects")
        stream["D_PROMETHEUS"] = "Trace"
debug_path.write_text(json.dumps(debug, indent=2) + "\n")

settings_path = seed / "settings.json"
settings = json.loads(settings_path.read_text())
# The native exporter only exposes a narrow default subset; the management
# listener filters the loopback-only upstream to specific, unlabelled metrics.
settings.setdefault("agentSettings", []).extend(
    [
        {"key": "prometheus", "id": "waf-enable-prometheus", "value": "true"},
        {"key": "enable_all_metrics", "id": "waf-enable-all-metrics", "value": "true"},
        {"key": "agent.inspectionMode.nginxModule", "id": "waf-inspection-mode", "value": "1"},
    ]
)
settings_path.write_text(json.dumps(settings, indent=2) + "\n")
