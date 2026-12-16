#!/usr/bin/env python3
"""Tiny example agent adapter: reads JSON on stdin, prints JSON on stdout.

Replace the canned reply with a call to your own agent.
"""

import json
import sys

payload = json.load(sys.stdin)
message = payload["message"]
print(json.dumps({
    "reply": f"أهلًا فيك، استلمت رسالتك: {message} هل تريد أن أكمل معك؟"
}, ensure_ascii=False))
