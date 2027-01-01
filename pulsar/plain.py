"""What a problem in Settings > Debugging means in everyday words, and what usually fixes it.

The list keeps the exact words a program gave, for whoever has to find the cause. These go above them.
"""
from __future__ import annotations

import re

ROOM = ("This PC's disk is full", "Pulsar can't save anything until there's room. Settings, Updates and help, Space shows what Pulsar itself uses.")
RELOAD = "Close the page and open it again. If it keeps happening, copy the report."

# (kinds it goes for, "" for all; what to look for in the exact words; what it means; what to do)
KNOWN = [
    ("page sound", r"QuotaExceeded|quota", "This device has no room left for Pulsar", "Remove some songs saved on it, or free up space on the device."),
    ("", r"disk is full|No space left|Errno 28\b|WinError (?:112|39)\b|not enough space", *ROOM),
    ("", r"malformed|file is not a database|disk image", "Your library file is damaged", "In Settings, Updates and help, bring back the newest backup. Your music files aren't touched."),
    ("", r"database is locked", "Something else was holding on to your library", "If it keeps happening, see whether a backup or cloud program is copying Pulsar's folder while it runs."),
    ("", r"readonly database|unable to open database|Permission ?(?:Error|denied)|Errno 13\b|WinError (?:5|32)\b|Read-only file system", "Pulsar wasn't allowed to change one of its files",
     "An antivirus or a cloud folder often does this. Keep Pulsar's data folder out of both."),
    ("health", r"sign in", "YouTube wants to know you're not a bot", "Sign in to YouTube in Settings, Apps and devices, and songs play again."),
    ("health", r"aren't starting", "Songs from YouTube aren't starting", "YouTube probably changed something. Press Update YouTube helpers in Settings, Updates and help, then restart Pulsar."),
    ("", r"/api/stream/.*answered 5\d\d", "A song couldn't be fetched from where it comes from", "Play it again. If every song does this, press Test YouTube in Settings, Updates and help."),
    ("", r"CERTIFICATE_VERIFY|certificate (?:verify|has expired|is not yet valid)", "A secure connection didn't check out", "This PC's clock may be wrong, or a program is looking into your connections. Set the clock first."),
    ("", r"getaddrinfo|Name or service|name resolution|NameResolution|ConnectError|ConnectTimeout|ReadTimeout|All connection attempts|Network is unreachable|No route to host|Connection (?:refused|reset|aborted)|RemoteProtocolError|WinError 100\d\d|timed out",
     "Pulsar couldn't get through to a website", "See whether this PC's internet works. If other sites open, the one Pulsar wanted may be down for a while."),
    ("network", r"went offline", "This device lost its internet", "It goes on by itself once the Wi-Fi or mobile data is back."),
    ("network", r"Lost the live updates|No answer to", "This device couldn't reach your PC for a moment", "Is the PC on and awake, and is this device on the same Wi-Fi? Away from home it needs the secure link."),
    ("freeze", "", "A window of Pulsar stood still", "If it happens often, set Motion to Off in Customize, and close other heavy programs or tabs."),
    ("stall", "", "All of Pulsar stood still for a moment", "Now and then is fine, like when the PC wakes up. If it's often, copy the report."),
    ("crash", r"web engine", "The part of Windows that draws Pulsar's window crashed", "Pulsar brings the window back by itself. If it's often, update your graphics driver and Microsoft Edge."),
    ("crash", r"stopped answering", "Pulsar's window stopped answering", RELOAD),
    ("crash", r"it crashed", "Pulsar crashed last time", "If this is new since an update, go back a version in Settings, Updates and help. Copy the report either way."),
    ("crash", "", "Pulsar was cut off last time", "The PC went off or Pulsar was ended in Task Manager. If neither is true, copy the report."),
    ("guard", "", "A website was kept away from Pulsar", "Nothing to do. If it's an address of your own, add it to allowed_hosts in pulsar.toml."),
    ("checkup", "", "A check-up found something that doesn't work", "Open Check this device: each red line says what to do."),
    ("sound", r"gave up", "A song stopped on this device", "Pulsar goes on with the next one. If it's always the same song, pick another version of it."),
    ("sound", r"ran dry|stopped arriving", "The music had to wait for the connection", "A weak Wi-Fi does this. Data saver in Settings makes songs smaller."),
    ("file", "", "A part of the page didn't load", RELOAD),
    ("page", r"needing more memory", "A window of Pulsar keeps getting bigger", "Reload it once. Copy the report, so the cause can be found."),
    ("page", "", "Something on the page broke", RELOAD),
    ("answer request", "", "Pulsar couldn't do something that was asked", "Try it once more. If it fails again, copy the report."),
    ("error", "", "Something inside Pulsar broke", "The rest keeps working. If you notice something, restart Pulsar and copy the report."),
]


def explain(kind: str, what: str, data: dict | None = None) -> dict | None:
    """-> {"plain", "fix"}, or None when the line speaks for itself."""
    stack = ((data or {}).get("stack") or "").strip()
    said = f"{what}\n{stack.splitlines()[-1] if stack else ''}"
    page = re.match(r"The [\w-]+ page didn't open(?=: )", what) if kind == "page" else None
    if page and re.search(r"Not Found|doesn't exist", what):
        return {"plain": page[0], "fix": "What it was going to show isn't there anymore, or the link was wrong."}
    for kinds, looks, plain, fix in KNOWN:
        if (not kinds or kind in kinds.split()) and re.search(looks, said, re.I | re.S):
            return {"plain": page[0] if page and fix == RELOAD else plain, "fix": fix}
    return None
