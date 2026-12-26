"""Exercise the actual optional Triforce selector against bounded synthetic memory."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from test_lifecycle_patch import lift

ROOT = Path(__file__).resolve().parents[1]
bridge = (ROOT / "native/ootrr_archipelago.inc").read_text(encoding="utf-8")
helper = bridge[bridge.index("enum { AP_ENEMY_LIMIT="):bridge.index("static void ap_boot_error16(")]
adapter = (ROOT / "native/ootrr_ap_hookshot.inc").read_text(encoding="utf-8")
hash_function = adapter[adapter.index("static uint32_t oot_murmur3("):adapter.index("/* the index a (hash, index)")]
assert 'ap_enemy_load16(marker);' in bridge
header = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { uint64_t x[32]; } Ctx;
enum { PRE=32, MGR=320, REQUEST=640, TABLE=1024, ROW=216, NAME=20, KEYS=2048, IDS=3072 };
static unsigned char ram[4096];
static unsigned reads, logs;
static void hos_log(const char *msg,...) { assert(strstr(msg,"OOTRR-AP")); logs++; }
static unsigned char *guest(uint64_t a, size_t n) {
    assert(a && n<=sizeof ram && a<=sizeof ram-n);
    reads++;
    return ram+a;
}
#define A64_PTR(a) guest(a,32)
static uint64_t recomp_load64(Ctx *c,uint64_t a) {
    uint64_t v; (void)c; memcpy(&v,guest(a,8),8); return v;
}
static uint32_t recomp_load32(Ctx *c,uint64_t a) {
    uint32_t v; (void)c; memcpy(&v,guest(a,4),4); return v;
}
static void put(uint64_t a,uint64_t v) { memcpy(guest(a,8),&v,8); }
static int success, sync_request;
static uint64_t resolved;
static void f_802dbd90(Ctx *c) { resolved=c->x[8]; }
static void f_8121f9a0(Ctx *c) { c->x[0]=success; }
static void f_80392a70(Ctx *c) { c->x[0]=success; }
'''
# Keep the two paths and error exits of the real request. No game code needed.
request, count = lift.patch_enemies(b'''#include "a64.h"
void f_810bf110(Ctx *c) {
    goto L_810bf1a8;
L_810bf1a8:;
    c->x[22]=recomp_load64(c,c->x[19] + 88);
    c->x[8]=recomp_load64(c,c->x[20] + 0);
if (c->x[8] == 0) { goto L_810bf2c8; }
    f_802dbd90(c);
L_810bf2c8:;
    if (!sync_request) goto L_810bf33c;
    f_8121f9a0(c);
    if (!c->x[0]) goto L_810bf36c;
L_810bf31c:;
    return;
L_810bf33c:;
    f_80392a70(c);
    if (c->x[0]) goto L_810bf31c;
L_810bf36c:;
    return;
}
''')
assert count == 1
checks = r'''
static void check_file(const char *data,size_t size,unsigned want) {
    FILE *f=fopen("room/enemies-v1.txt","wb");
    assert(f && fwrite(data,1,size,f)==size && fclose(f)==0);
    ap_enemy_load16("room/room-v1.txt");
    assert(ap_enemy_count16==want);
}
static void check_spawn(uint64_t hash,int sync,int accepted,uint64_t override,uint64_t expected) {
    put(PRE+0x88,hash);
    put(REQUEST,override);
    unsigned char before[sizeof ram];
    memcpy(before,ram,sizeof ram);
    Ctx c={0};
    c.x[19]=PRE; c.x[20]=REQUEST; c.x[21]=MGR;
    success=accepted;
    sync_request=sync;
    resolved=0;
    f_810bf110(&c);
    assert(resolved==expected && c.x[0]==(uint64_t)accepted);
    assert(!memcmp(before,ram,sizeof ram));
}
int main(void) {
    ap_enemy_load16("room/room-v1.txt");
    assert(!logs && !ap_enemy_count16);
    unsigned t=9;
    assert(!ootrr_ap_enemy_name16(NULL,1,1,1,&t,"") && !t && !reads);
    const char *invalid[]={
        "", "0 Enemy_TorchSlug Enemy_LikeLike\n", "01 Enemy_TorchSlug Enemy_LikeLike\n",
        "18446744073709551616 Enemy_TorchSlug Enemy_LikeLike\n", "1 Enemy_TorchSlug\n",
        "1 Enemy_TorchSlug Enemy_TorchSlug\n", "1 Enemy_TorchSlug Enemy_Keese\n",
        "1 Enemy_TorchSlug Enemy_DungeonBoss\n", "1 Enemy_TorchSlug ../Enemy_ReDead\n",
        "1 Enemy_TorchSlug Enemy_ReDead", "1 Enemy_TorchSlug  Enemy_ReDead\n",
        "1 Enemy_ReDead Enemy_TorchSlug\n1 Enemy_Gibdo Enemy_ReDead\n",
        "1 Enemy_ReDead Enemy_TorchSlug\n2 Enemy_Gibdo Enemy_ReDead\nbroken\n",
        ("1 Enemy_Wolfos Enemy_Floormaster Enemy_Dodongo Enemy_LikeLike Enemy_ReDead "
         "Enemy_BabyDodongo Enemy_TorchSlug Enemy_Dekubaba Enemy_Gibdo\n")
    };
    for (unsigned i=0;i<sizeof invalid/sizeof invalid[0];i++)
        check_file(invalid[i],strlen(invalid[i]),0);
    const char nul[]="1 Enemy_ReDead Enemy_TorchSlug\0ignored\n";
    check_file(nul,sizeof nul-1,0);
    char large[32768];
    int bytes=0;
    for (int i=1;i<=513;i++) bytes+=sprintf(large+bytes,"%d Enemy_Gibdo Enemy_ReDead\n",i);
    check_file(large,(size_t)bytes,0);
    memset(large,'A',sizeof large);
    check_file(large,sizeof large,0);
    const char valid[]="18446744073709551615 Enemy_ReDead Enemy_TorchSlug Enemy_LikeLike\n"
                       "2 Enemy_ReDead Enemy_LikeLike\n"
                       "1 Enemy_Keese Enemy_Keese_Fire Enemy_Keese_Ice\n"
                       "3 Enemy_Wolfos Enemy_Floormaster Enemy_Dodongo Enemy_LikeLike Enemy_ReDead "
                       "Enemy_BabyDodongo Enemy_TorchSlug Enemy_Stalfos_Weak\n";
    check_file(valid,sizeof valid-1,4);
    put(PRE+88,TABLE);
    put(MGR+160,3);
    put(MGR+168,TABLE);
    strcpy((char *)ram+TABLE+NAME,"Enemy_ReDead");
    strcpy((char *)ram+TABLE+ROW+NAME,"Enemy_TorchSlug");
    strcpy((char *)ram+TABLE+2*ROW+NAME,"Enemy_LikeLike");
    put(MGR+0x68,KEYS);
    put(MGR+0x70,IDS);
    put(MGR+0x7c,5);
    for (uint16_t i=0;i<3;i++) {
        uint32_t hash=oot_murmur3((char *)ram+TABLE+i*ROW+NAME);
        unsigned slot=hash%5;
        while (recomp_load32(NULL,KEYS+4*slot)) slot=(slot+1)%5;
        memcpy(ram+KEYS+slot*4,&hash,4);
        memcpy(ram+IDS+slot*2,&i,2);
        ram[TABLE+i*ROW+0x54]=1;
    }
    check_spawn(1,1,1,0,0); /* registered hash but wrong current actor */
    check_spawn(99,1,1,0,0);
    check_spawn(UINT64_MAX,1,0,0,0);
    check_spawn(UINT64_MAX,0,1,0,0); /* first accepted creation */
    check_spawn(UINT64_MAX,0,1,777,777); /* game's override wins */
    check_spawn(2,1,1,0,0);
    check_spawn(UINT64_MAX,1,0,0,TABLE+ROW+NAME);
    check_spawn(UINT64_MAX,0,0,0,TABLE+ROW+NAME);
    put(MGR+160,1);
    check_spawn(UINT64_MAX,1,1,0,0); /* absent ActorInfo */
    put(MGR+160,65536);
    check_spawn(UINT64_MAX,1,1,0,0);
    put(MGR+160,3);
    ram[TABLE+ROW+0x54]=0;
    check_spawn(UINT64_MAX,1,1,0,0); /* type not available */
    ram[TABLE+ROW+0x54]=1;
    put(MGR+0x7c,0);
    check_spawn(UINT64_MAX,1,1,0,0); /* index not published */
    put(MGR+0x7c,5);
    put(PRE+88,TABLE+1);
    check_spawn(UINT64_MAX,1,1,0,0); /* misaligned ActorInfo */
    put(PRE+88,TABLE);
    check_spawn(UINT64_MAX,0,1,0,TABLE+ROW+NAME);
    check_spawn(2,1,1,0,TABLE+2*ROW+NAME);
    check_spawn(UINT64_MAX,1,1,0,TABLE+2*ROW+NAME);
    check_spawn(UINT64_MAX,1,1,0,0); /* wraps to the seeded enemy */
    check_spawn(UINT64_MAX,1,1,0,TABLE+ROW+NAME);
    return 0;
}
'''

with tempfile.TemporaryDirectory() as folder:
    home = Path(folder)
    (home / "room").mkdir()
    (home / "a64.h").write_text(header, encoding="utf-8")
    fixture = home / "selector.c"
    fixture.write_text(request.decode() + hash_function + helper + checks, encoding="utf-8")
    executable = home / ("selector.exe" if os.name == "nt" else "selector")
    compiler = os.environ.get("CC") or shutil.which("gcc") or "clang"
    subprocess.run([compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", str(fixture),
                    "-o", str(executable)], check=True)
    subprocess.run([str(executable)], cwd=home, check=True)
print("PASS native enemy selector, sidecar validation, independent accepted requests and retries.")
