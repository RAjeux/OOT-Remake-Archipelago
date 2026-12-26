"""Install the passive Bool observer and the optional enemy creation selector.

Validate the complete lift before replacing any file. The actor selector
uses the native optional override only when the game left its name empty.
"""
from pathlib import Path
import os
import re
import tempfile

MARKER = "OOTRR-AP native lifecycle Bool hook 1"
DECLARATION = "extern void ootrr_ap_gamedata_bool16(uint64_t, uint32_t, uint32_t, const char *);"
CALL = ('    ootrr_ap_gamedata_bool16(c->x[0], (uint32_t)c->x[2], (uint32_t)c->x[1], '
        '"' + MARKER + '");')
# 0.8.3 uses the plain argument; 0.8.4's lift annotates the same native ABI.
ENTRY = re.compile(r"(?m)^void f_806a2b20\(Ctx \*(?:__restrict A64_NOESC )?c\) \{\r?\n")
ENEMY_ENTRY = re.compile(r"(?m)^void f_810bf110\(Ctx \*(?:__restrict A64_NOESC )?c\) \{\r?\n")
ENEMY_MARKER = "OOTRR-AP native enemy respawn hook 1"
ENEMY_SELECT = "extern uint64_t ootrr_ap_enemy_name16(Ctx *, uint64_t, uint64_t, uint64_t, unsigned *, const char *);"
ENEMY_COMMIT = "extern void ootrr_ap_enemy_created16(unsigned);"
ENEMY_DONE = "    if (ap_enemy_ticket16) ootrr_ap_enemy_created16(ap_enemy_ticket16);"


def patch_source(raw):
    text = raw.decode("utf-8")
    matches = list(ENTRY.finditer(text))
    if not matches:
        if MARKER in text or CALL in text:
            raise ValueError("The AP lifecycle observer is outside its native function.")
        return raw, 0
    if len(matches) != 1:
        raise ValueError("The native Bool-write implementation is ambiguous.")
    newline = "\r\n" if "\r\n" in text else "\n"
    at = matches[0].end()
    if MARKER in text:
        if (text.count(MARKER) != 1 or text.count(DECLARATION) != 1
                or not text[at:].startswith(CALL + newline)):
            raise ValueError("The AP lifecycle observer has an unknown layout.")
        return raw, 1
    if text.count('#include "a64.h"') != 1 or DECLARATION in text:
        raise ValueError("The lifted Bool-write source has no unique native header.")
    text = text[:at] + CALL + newline + text[at:]
    text = text.replace('#include "a64.h"', '#include "a64.h"' + newline + DECLARATION, 1)
    return text.encode("utf-8"), 1


def patch_enemies(raw):
    """Target only OOT 1.1.1's PreActor creation request, after its busy guard."""
    if b"f_810bf110(" not in raw and b"ootrr_ap_enemy_" not in raw and ENEMY_MARKER.encode() not in raw:
        return raw, 0
    text = raw.decode("utf-8")
    matches = list(ENEMY_ENTRY.finditer(text))
    patched = "ootrr_ap_enemy_" in text or ENEMY_MARKER in text or "ap_enemy_ticket16" in text
    if not matches and not patched:
        return raw, 0  # Cross-chunk forward declarations.
    if len(matches) != 1 or text.count('#include "a64.h"') != 1:
        raise ValueError("The AP enemy selector requires a unique native creation request.")
    start = matches[0].end()
    end = text.find("\n}", start)
    if end == -1:
        raise ValueError("Incomplete native creation request.")
    body = text[start:end]
    nl = "\r\n" if text[start-2:start] == "\r\n" else "\n"
    # Some releases keep the most frequent guest registers in C locals.
    def reg(n):
        return f"x{n}_" if f"x{n}_ = c->x[{n}]" in body else f"c->x[{n}]"
    read = f"    {reg(8)}=recomp_load64(c,{reg(20)} + 0);"
    skip = f"if ({reg(8)} == 0) {{ goto L_810bf2c8; }}"
    done = "L_810bf31c:;"
    declare = ENEMY_SELECT + nl + ENEMY_COMMIT
    choose = ('    unsigned ap_enemy_ticket16=0;' + nl +
              f'    if (!{reg(8)}) {reg(8)}=ootrr_ap_enemy_name16(c,{reg(19)},{reg(21)},{reg(22)},'
              f'&ap_enemy_ticket16,"{ENEMY_MARKER}");')
    if patched:
        if (text.count(declare) != 1 or text.count(ENEMY_MARKER) != 1
                or text.count("ootrr_ap_enemy_") != 4 or text.count("ap_enemy_ticket16") != 4
                or body.count(read + nl + choose + nl + skip) != 1
                or body.count(done + nl + ENEMY_DONE) != 1):
            raise ValueError("The AP enemy selector has an unknown layout.")
    # Verify both allocation paths converge on the same accepted-request
    # label. Failed lookups, occupied slots and failed allocations bypass it.
    anchors = ("L_810bf1a8:;", f"{reg(22)}=recomp_load64(c,{reg(19)} + 88);",
               read, skip, "f_802dbd90(c);", "L_810bf2c8:;", "f_8121f9a0(c);",
               done, "f_80392a70(c);", "goto L_810bf31c;", "L_810bf36c:;")
    if (any(body.count(a) != 1 for a in anchors)
            or list(anchors) != sorted(anchors, key=body.index)
            or (not patched and read + nl + skip not in body)):
        raise ValueError("The native creation request has an unsupported layout.")
    if patched:
        return raw, 1
    body = body.replace(read, read + nl + choose, 1).replace(done, done + nl + ENEMY_DONE, 1)
    text = text[:start] + body + text[end:]
    text = text.replace('#include "a64.h"', '#include "a64.h"' + nl + declare, 1)
    return text.encode("utf-8"), 1


def apply(gen, *, required=False):
    outputs, found, enemies = [], 0, 0
    for path in sorted(Path(gen).glob("code_*.c")):
        before = path.read_bytes()
        after, count = patch_source(before)
        found += count
        after, count = patch_enemies(after)
        enemies += count
        if after != before:
            outputs.append((path, after))
    if found > 1 or (required and found != 1):
        raise ValueError("The AP lifecycle observer requires exactly one native Bool-write function.")
    if enemies > 1 or (required and enemies != 1):
        raise ValueError("The AP enemy selector requires exactly one native creation request.")
    for path, raw in outputs:
        descriptor, temporary = tempfile.mkstemp(prefix=path.name + ".ap-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(raw)
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    return found
