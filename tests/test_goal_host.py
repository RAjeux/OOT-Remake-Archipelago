"""Exercise the real ending Bool observer without a game or guest-memory API."""
import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
source = (ROOT/'native/ootrr_archipelago.inc').read_text(encoding='utf-8')
observer = source[source.index('static SRWLOCK ap_lifecycle_lock16'):
                  source.index("/* OOT 1.1.1's SelectorEventQueryCheckPlayerState")]

header = r'''
#include <stdint.h>
#include <stddef.h>
#include <assert.h>
#include <string.h>

typedef struct { int held; } SRWLOCK;
#define SRWLOCK_INIT {0}
static int lock_depth, deaths, goals, logs;
static void AcquireSRWLockExclusive(SRWLOCK *lock) {
    assert(!lock->held && !lock_depth);
    lock->held=lock_depth=1;
}
static void ReleaseSRWLockExclusive(SRWLOCK *lock) {
    assert(lock->held && lock_depth);
    lock->held=lock_depth=0;
}
static int death_api(int state) { (void)state; deaths++; return 0; }
static int (*ap_death16)(int)=death_api;
static void hos_log(const char *message) {
    assert(!lock_depth);
    assert(!strcmp(message,"OOTRR-AP native game-clear hook 1: ending observed"));
    logs++;
}
static void opened_api(uint32_t *flags,int count,int goal) {
    /* A DLL call may take its own locks. Never invoke it under the observer's
       host SRW lock, or require a Link update/guest-memory read to finish. */
    assert(!lock_depth);
    assert(flags != NULL && count==0 && goal==1);
    assert(logs==goals+1);
    goals++;
}
static void (*ap_opened16)(uint32_t *,int,int)=opened_api;
'''

checks = r'''
static void baseline(int active,int paused,int loading,int dirty) {
    ap_lifecycle_mgr16=123;
    ap_lifecycle_generation16=77;
    ap_lifecycle_observed16=76;
    ap_lifecycle_active16=active;
    ap_lifecycle_paused16=paused;
    ap_lifecycle_loading16=loading;
    ap_lifecycle_dirty16=dirty;
}
static void unchanged(int active,int paused,int loading,int dirty) {
    assert(ap_lifecycle_mgr16==123);
    assert(ap_lifecycle_generation16==77 && ap_lifecycle_observed16==76);
    assert(ap_lifecycle_active16==active && ap_lifecycle_paused16==paused);
    assert(ap_lifecycle_loading16==loading && ap_lifecycle_dirty16==dirty);
    assert(!lock_depth && !deaths);
}
int main(void) {
    const uint32_t ending=0x04d31e64u; /* SequenceToTitleFromGameClear */
    assert(ap_opened16==opened_api);
    /* A boot write must not promote an unrelated or unbound game to goal. */
    assert(!ap_lifecycle_mgr16);
    ootrr_ap_gamedata_bool16(0,ending,1,"fixture");
    ootrr_ap_gamedata_bool16(123,ending,1,"fixture");
    assert(!goals && !deaths && !ap_lifecycle_mgr16);

    baseline(0,1,1,1);
    ootrr_ap_gamedata_bool16(0,ending,1,"fixture");
    ootrr_ap_gamedata_bool16(456,ending,1,"fixture");
    ootrr_ap_gamedata_bool16(123,ending,0,"fixture");
    ootrr_ap_gamedata_bool16(123,ending,2,"fixture");
    ootrr_ap_gamedata_bool16(123,0x11223344u,1,"fixture");
    assert(!goals);
    unchanged(0,1,1,1);

    /* The credits/title transition can happen without any fresh Link callback,
       while both pause and loading latches still block item/death delivery. */
    assert(ap_lifecycle_blocked16());
    ootrr_ap_gamedata_bool16(123,ending,1,"fixture");
    assert(goals==1 && ap_lifecycle_blocked16());
    unchanged(0,1,1,1);

    for (int active=0;active<=1;active++)
    for (int paused=0;paused<=1;paused++)
    for (int loading=0;loading<=1;loading++)
    for (int dirty=0;dirty<=1;dirty++) {
        baseline(active,paused,loading,dirty);
        const int before=goals;
        ootrr_ap_gamedata_bool16(123,ending,1,"fixture");
        assert(goals==before+1);
        unchanged(active,paused,loading,dirty);
    }
    /* Partially initialized/disabled callback pointers fail closed. */
    ap_opened16=NULL;
    const int before=goals;
    ootrr_ap_gamedata_bool16(123,ending,1,"fixture");
    assert(goals==before);
    unchanged(1,1,1,1);
    return 0;
}
'''

home = ROOT/'build/tests/goal-host'
home.mkdir(parents=True, exist_ok=True)
fixture = home/'observer.c'
fixture.write_text(header+observer+checks, encoding='utf-8')
executable = home/('observer.exe' if os.name == 'nt' else 'observer')
compiler = os.environ.get('CC') or shutil.which('gcc') or 'clang'
subprocess.run([compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', str(fixture),
                '-o', str(executable)], check=True)
subprocess.run([str(executable)], check=True)
print('PASS native ending observer: authenticated manager, paused/loading/no Link, '
      'strict true value, callback outside host lock, non-null zero-check pointer '
      'and unchanged lifecycle gates; no guest-memory API linked.')
