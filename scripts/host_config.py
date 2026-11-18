"""Print the Claude Desktop entry for a Sovereign HQ MCP server, with this computer's paths."""

import json
import shutil
import sys
from pathlib import Path

name = sys.argv[1] if len(sys.argv) > 1 else "status"
uv = shutil.which("uv")
if uv is None:
    sys.exit("uv was not found on your PATH. Open a new terminal and try again.")
project = Path(__file__).resolve().parents[1]
entry = {
    "mcpServers": {
        f"sovereign-hq-{name}": {
            "command": uv,
            "args": ["--directory", str(project), "run", "sovereign-hq", "mcp", "serve", name],
        }
    }
}
print(json.dumps(entry, indent=2))
