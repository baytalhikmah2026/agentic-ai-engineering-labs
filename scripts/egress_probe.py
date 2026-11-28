"""Try to reach each URL given on the command line and say whether it worked.

Runs inside a container on the sealed network: the model server should answer, the internet not.
"""

import sys
import urllib.request

for url in sys.argv[1:]:
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            print(f"REACHED  {url} (HTTP {response.status})")
    except OSError as error:  # no route, no name, refused or timed out: the data stays home
        print(f"BLOCKED  {url} ({error.__class__.__name__}: {error})")
