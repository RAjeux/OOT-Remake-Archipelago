/* Linked into the Windows port at build time. Only the resolved, enabled RomFS
   marker can opt a game into its room. All Zelda calls stay on Link's thread. */
#ifdef _WIN32
#include <wchar.h>
#include <wincrypt.h>
#include "ootrr_ap_digest.h"
static int (*ap_next16)(int);
static void (*ap_applied16)(int);
static int (*ap_note16)(char *,int);
static void (*ap_opened16)(uint32_t *,int,int);
static int (*ap_death16)(int);
static int (*ap_connection_info16)(char *,int);
static int (*ap_connect16)(char *,char *,int,int);
static int (*ap_disconnect16)(void);
static int (*ap_restore16)(uint8_t *,int);
static void (*ap_restore_deferred16)(int);
static int (*ap_receipt_replay16)(int,int);
static uint32_t ap_cursor16, ap_flags16[4096];
static int ap_flag_count16;
static int ap_event_mode16;
static uint64_t ap_delivery_actor16;
static uint64_t ap_delivery_epoch16;
static uint64_t ap_delivery_mgr16, ap_delivery_core16, ap_delivery_life16;
static int ap_delivery_ready16;
/* The quiet shop job is a native subevent, so events+104 does not report it.
   Link may keep moving, but DeathLink and another AP grant must wait for its
   explicit result. Only Link's thread owns this latch. */
static int ap_shop_tracking_pending16;
static char ap_profile16[4096];

/* Quick receipt queue. -1 = no compatible room, 0 = idle. The UI can only
   publish an exclusive history boundary. It never reads or writes a save.
   AP_Next is synchronized, non-consuming and zero outside synced history. */
static int ap_quick_limit16=-1;

static int ap_receive_all16(void) {
    if (__atomic_load_n(&ap_quick_limit16,__ATOMIC_ACQUIRE)!=0 ||
        !ap_next16 || !ap_next16(0)) return 0;
    int lo=1,hi=0x7fffffff;
    while (lo<hi) {
        int mid=lo+(hi-lo)/2;
        if (ap_next16(mid)) lo=mid+1;
        else hi=mid;
    }
    int idle=0;
    if (!ap_next16(lo-1) ||
        !__atomic_compare_exchange_n(&ap_quick_limit16,&idle,lo,0,__ATOMIC_RELEASE,__ATOMIC_RELAXED)) return 0;
    hos_log("OOTRR-AP receive all requested");
    return 1;
}

/* The renderer's Options tab discovers this narrow host entry point without
   changing Triforce's rendering ABI. Connection work stays in the verified
   network DLL; no menu call touches guest state or restarts the save worker. */
__declspec(dllexport) int ootrr_ap_menu16(int action,const char *server,const char *password,
                                       int password_mode,int automatic,char *out,int cap) {
    if (out && cap>0) out[0]=0;
    if (!ap_connection_info16 || !ap_connect16 || !ap_disconnect16) return 0;
    if (action==0) return ap_connection_info16(out,cap);
    if (action==3) return ap_receive_all16();
    if (action==4) {
        int limit=__atomic_load_n(&ap_quick_limit16,__ATOMIC_ACQUIRE);
        return limit<0 ? 0 : limit ? 2 : 1;
    }
    int result;
    if (action==1) {
        if (!server || !password) return -2;
        result=ap_connect16((char*)server,(char*)password,password_mode,automatic);
    } else if (action==2) {
        result=ap_disconnect16();
    } else {
        return -2;
    }
    if (out && cap>0) ap_connection_info16(out,cap);
    return result;
}

/* Only the packaged AP DLL may run. Keep the verified file open without
   sharing writes/deletes until the Windows loader has mapped the same file. */
static HANDLE ap_verify16(const wchar_t *path) {
    HANDLE file=CreateFileW(path,GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,NULL);
    if (file==INVALID_HANDLE_VALUE) return file;
    HCRYPTPROV prov=0; HCRYPTHASH hash=0;
    BYTE block[32768],digest[32]; DWORD n=0,size=sizeof digest;
    LARGE_INTEGER length;
    int ok=GetFileSizeEx(file,&length) && length.QuadPart>0 && length.QuadPart<=32*1024*1024
           && CryptAcquireContextW(&prov,NULL,NULL,PROV_RSA_AES,CRYPT_VERIFYCONTEXT)
           && CryptCreateHash(prov,CALG_SHA_256,0,0,&hash);
    while(ok) {
        if(!ReadFile(file,block,sizeof block,&n,NULL)){ok=0;break;}
        if(!n) break;
        ok=CryptHashData(hash,block,n,0)!=0;
    }
    if(ok) ok=CryptGetHashParam(hash,HP_HASHVAL,digest,&size,0) && size==32 && !memcmp(digest,ap_dll_sha16,32);
    if(hash) CryptDestroyHash(hash);
    if(prov) CryptReleaseContext(prov,0);
    if(!ok){CloseHandle(file);return INVALID_HANDLE_VALUE;}
    return file;
}

/* The generator emits only placements whose alternatives are already in the
   map and differ solely in Gyaml. Reject an entire malformed file, including
   a valid prefix followed by an invalid or truncated line. Nothing here is
   published until the verified room has started and all rows are valid. */
enum { AP_ENEMY_LIMIT=512, AP_ENEMY_NAMES=8 };
typedef struct {
    uint64_t hash;
    const char *names[AP_ENEMY_NAMES];
    unsigned count, next;
} ApEnemy16;
static ApEnemy16 ap_enemies16[AP_ENEMY_LIMIT];
static unsigned ap_enemy_count16;

static int ap_enemy_order16(const void *a,const void *b) {
    uint64_t l=((const ApEnemy16 *)a)->hash, r=((const ApEnemy16 *)b)->hash;
    return (l>r)-(l<r);
}

static int ap_enemy_line16(char *line,ApEnemy16 *row) {
    /* No arbitrary actor paths. Restrict changes to ordinary enemies with
       compatible movement. The generator also checks room-specific limits. */
    static const struct { const char *name; int group; } allowed[]={
        {"Enemy_Wolfos",1},{"Enemy_Floormaster",1},{"Enemy_Dodongo",1},
        {"Enemy_LikeLike",1},{"Enemy_ReDead",1},{"Enemy_BabyDodongo",1},
        {"Enemy_TorchSlug",1},{"Enemy_Dekubaba",1},{"Enemy_Gibdo",1},{"Enemy_Stalfos_Weak",1},
        {"Enemy_Keese",2},{"Enemy_Keese_Ice",2},{"Enemy_Keese_Fire",2},
        {"Enemy_Bubble_Green",3},{"Enemy_Bubble_Red",3},
        {"Enemy_Shabom_AlwaysRespawn",4},{"Enemy_Biri",4},
    };
    if (*line<'1' || *line>'9') return 0;
    uint64_t hash=0;
    while (*line>='0' && *line<='9') {
        unsigned digit=(unsigned)(*line++-'0');
        if (hash>(UINT64_MAX-digit)/10) return 0;
        hash=hash*10+digit;
    }
    if (*line++!=' ') return 0;
    *row=(ApEnemy16){.hash=hash};
    int group=0;
    for (;;) {
        if (row->count==AP_ENEMY_NAMES) return 0;
        char *end=strchr(line,' ');
        if (end) *end=0;
        unsigned i=0;
        for (;i<sizeof allowed/sizeof allowed[0];i++) if (!strcmp(line,allowed[i].name)) break;
        if (i==sizeof allowed/sizeof allowed[0] || (group && group!=allowed[i].group)) return 0;
        group=allowed[i].group;
        for (unsigned j=0;j<row->count;j++) if (row->names[j]==allowed[i].name) return 0;
        row->names[row->count++]=allowed[i].name;
        if (!end) break;
        line=end+1;
    }
    return row->count>=2;
}

static unsigned ap_enemy_read16(FILE *f) {
    char line[288];
    unsigned size=0,count=0;
    for (int ch;(ch=fgetc(f))!=EOF;) {
        if (ch=='\n') {
            line[size]=0;
            if (count==AP_ENEMY_LIMIT || !ap_enemy_line16(line,&ap_enemies16[count])) return 0;
            ++count;
            size=0;
        } else {
            if (ch<32 || ch>126 || size==sizeof line-1) return 0;
            line[size++]=(char)ch;
        }
    }
    if (ferror(f) || size || !count) return 0;
    qsort(ap_enemies16,count,sizeof *ap_enemies16,ap_enemy_order16);
    for (unsigned i=1;i<count;i++) if (ap_enemies16[i-1].hash==ap_enemies16[i].hash) return 0;
    return count;
}

static void ap_enemy_load16(const char *marker) {
    const char file[]="enemies-v1.txt";
    char path[1024];
    size_t n=strlen(marker),tail=sizeof "room-v1.txt"-1;
    if (n<tail || n-tail>sizeof path-sizeof file) return;
    size_t dir=n-tail;
    memcpy(path,marker,dir);
    memcpy(path+dir,file,sizeof file);
    FILE *f=fopen(path,"rb");
    if (!f) return;
    unsigned count=ap_enemy_read16(f);
    fclose(f);
    if (count) {
        __atomic_store_n(&ap_enemy_count16,count,__ATOMIC_RELEASE);
        hos_log("OOTRR-AP enabled enemy rotation for %u placements",count);
    } else hos_log("OOTRR-AP rejected invalid enemies-v1.txt");
}

/* OOT 1.1.1 TurnToActor resolves an optional replacement name before either
   synchronous or queued creation. Return only an existing guest ActorInfo
   name. Neither the PreActor nor the shared request or BYML is edited.
   The engine owns this request on the current worker. No guest calls here. */
uint64_t ootrr_ap_enemy_name16(Ctx *c,uint64_t pre,uint64_t manager,uint64_t original,
                               unsigned *ticket,const char *build_mark) {
    (void)build_mark;
    *ticket=0;
    unsigned count=__atomic_load_n(&ap_enemy_count16,__ATOMIC_ACQUIRE);
    if (!count || !pre || !manager || !original) return 0;
    ApEnemy16 key={.hash=recomp_load64(c,pre+0x88)};
    ApEnemy16 *row=bsearch(&key,ap_enemies16,count,sizeof *ap_enemies16,ap_enemy_order16);
    if (!row) return 0;
    enum { stride=0xd8, name=0x14 };
    unsigned kinds=(unsigned)recomp_load32(c,manager+0xa0);
    uint64_t base=recomp_load64(c,manager+0xa8);
    if (!base || !kinds || kinds>32767 || base>UINT64_MAX-kinds*stride ||
        original<base || original-base>=kinds*stride || (original-base)%stride ||
        memcmp(A64_PTR(original+name),row->names[0],strlen(row->names[0])+1)) return 0;
    unsigned choice=__atomic_load_n(&row->next,__ATOMIC_RELAXED);
    unsigned index=(unsigned)(row-ap_enemies16);
    if (!choice) {
        *ticket=index+1;
        return 0; /* The first appearance keeps the seeded placement. */
    }
    /* Mirror the read-only fast path in f_802dbd90. The ActorInfo array
       includes unused capacity. Only consult published indices and require
       an exact match, so an unavailable type cannot trigger registration. */
    uint64_t keys=recomp_load64(c,manager+0x68),indices=recomp_load64(c,manager+0x70);
    uint32_t slots=(uint32_t)recomp_load32(c,manager+0x7c);
    uint32_t hash=oot_murmur3(row->names[choice]);
    if (!hash || !keys || !indices || !slots || slots>(1u<<20)) return 0;
    for (uint32_t i=0,slot=hash%slots;i<slots;i++,slot=slot+1==slots?0:slot+1) {
        uint32_t current=(uint32_t)recomp_load32(c,keys+slot*4ULL);
        if (!current) return 0;
        if (current!=hash) continue;
        uint16_t id;
        memcpy(&id,A64_PTR(indices+slot*2ULL),sizeof id);
        if (id>=kinds) return 0;
        uint64_t actor=base+id*stride;
        if (!*(const uint8_t *)A64_PTR(actor+0x54) ||
            memcmp(A64_PTR(actor+name),row->names[choice],strlen(row->names[choice])+1)) return 0;
        *ticket=choice*AP_ENEMY_LIMIT+index+1;
        return actor+name;
    }
    return 0;
}

/* Only successfully accepted requests advance a placement. A failed
   allocation retries the same target. Other placements never consume it. */
void ootrr_ap_enemy_created16(unsigned ticket) {
    if (!ticket) return;
    unsigned index=(ticket-1)%AP_ENEMY_LIMIT,choice=(ticket-1)/AP_ENEMY_LIMIT;
    if (index>=__atomic_load_n(&ap_enemy_count16,__ATOMIC_ACQUIRE)) return;
    ApEnemy16 *row=&ap_enemies16[index];
    if (choice>=row->count) return;
    unsigned next=(choice+1)%row->count;
    __atomic_compare_exchange_n(&row->next,&choice,next,0,__ATOMIC_RELAXED,__ATOMIC_RELAXED);
}

static void ap_boot_error16(void) {
    extern const char *hos_desired_language(void);
    const char *language=hos_desired_language();
    const int french=language && (!strcmp(language,"fr") || !strcmp(language,"fr-CA"));
    hos_log("OOTRR-AP native ABI 1: activation failed. See archipelago-jeu.log or run the mod configuration again.");
    MessageBoxW(NULL,french
        ? L"Le mod Archipelago est actif, mais sa salle ou son module est indisponible. Ferme l'ancien client et relance la configuration du mod."
        : L"The Archipelago mod is active, but its room or module is unavailable. Close any previous client and run the mod configuration again.",
        L"Archipelago",MB_OK|MB_ICONERROR);
}

static int ap_start_client16(int (*start)(char*,char*),void (*set_language)(char*),char *root,char *token) {
    if (!start || !set_language) return 0;
    /* This is the same cached language used by nn::oe and the game's Mals.
       HOS_LANGUAGE overrides language.txt; unsupported codes fall back to English. */
    extern const char *hos_desired_language(void);
    set_language((char*)hos_desired_language());
    return start(root,token);
}

static int ap_boot16(void) {
    extern int hos_mods_romfs(const char *, char *, size_t);
    char marker[1024],token[80];
    if (!hos_mods_romfs("Archipelago/room-v1.txt",marker,sizeof marker)) return 1;
    FILE *f=fopen(marker,"rb");
    if (!f) return 0;
    size_t n=fread(token,1,sizeof(token)-1,f); fclose(f);
    while (n && (token[n-1]=='\r'||token[n-1]=='\n')) --n;
    token[n]=0;
    if (n!=64||strspn(token,"0123456789abcdef")!=64) return 0;
    wchar_t base[1024],dll[1600],room[1400],physical[1400];
    if (!MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,marker,-1,physical,1400)) return 0;
    DWORD full=GetFullPathNameW(physical,1600,dll,NULL);
    if (!full || full>=1600) return 0;
    for (DWORD i=0;i<full;i++) if(dll[i]==L'/') dll[i]=L'\\';
    const wchar_t suffix[]=L"\\romfs\\Archipelago\\room-v1.txt";
    size_t tail=wcslen(suffix);
    if(full<=tail || _wcsicmp(dll+full-tail,suffix)) return 0;
    wcscpy(dll+full-tail,L"\\archipelago.dll");
    DWORD got=GetEnvironmentVariableW(L"LOCALAPPDATA",base,1024);
    if (!got||got>=1024) return 0;
    wchar_t wt[65];
    for (int i=0;i<=64;i++) wt[i]=(unsigned char)token[i];
    swprintf(room,1400,L"%ls\\OOTRR-Archipelago\\%ls",base,wt);
    char utf8[4000];
    if (!WideCharToMultiByte(CP_UTF8,0,room,-1,utf8,sizeof utf8,NULL,NULL)) return 0;
    HANDLE verified=ap_verify16(dll);
    if (verified==INVALID_HANDLE_VALUE) {
        hos_log("OOTRR-AP native ABI 1: archipelago.dll is missing or incompatible in the active mod");
        return 0;
    }
    HMODULE lib=LoadLibraryExW(dll,NULL,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_SYSTEM32);
    CloseHandle(verified);
    if (!lib) { hos_log("OOTRR-AP native ABI 1: module missing, Windows error %lu",(unsigned long)GetLastError()); return 0; }
    void (*set_language)(char*)=(void(*)(char*))GetProcAddress(lib,"AP_SetLanguage");
    int (*start)(char*,char*)=(int(*)(char*,char*))GetProcAddress(lib,"AP_Start");
    int (*flags)(uint32_t*,int)=(int(*)(uint32_t*,int))GetProcAddress(lib,"AP_Flags");
    uint32_t (*cursor)(void)=(uint32_t(*)(void))GetProcAddress(lib,"AP_Cursor");
    ap_applied16=(void(*)(int))GetProcAddress(lib,"AP_Applied");
    ap_next16=(int(*)(int))GetProcAddress(lib,"AP_Next");
    ap_note16=(int(*)(char*,int))GetProcAddress(lib,"AP_Note");
    ap_opened16=(void(*)(uint32_t*,int,int))GetProcAddress(lib,"AP_Opened");
    ap_death16=(int(*)(int))GetProcAddress(lib,"AP_DeathLink");
    ap_connection_info16=(int(*)(char*,int))GetProcAddress(lib,"AP_ConnectionInfo");
    ap_connect16=(int(*)(char*,char*,int,int))GetProcAddress(lib,"AP_Connect");
    ap_disconnect16=(int(*)(void))GetProcAddress(lib,"AP_Disconnect");
    ap_restore16=(int(*)(uint8_t*,int))GetProcAddress(lib,"AP_Restore");
    ap_restore_deferred16=(void(*)(int))GetProcAddress(lib,"AP_RestoreDeferred");
    ap_receipt_replay16=(int(*)(int,int))GetProcAddress(lib,"AP_ReceiptReplay");
    int (*event_delivery)(void)=(int(*)(void))GetProcAddress(lib,"AP_EventDelivery");
    if (!flags||!cursor||!ap_next16||!ap_applied16||!ap_note16||!ap_opened16||!ap_death16||!event_delivery||
        !ap_connection_info16||!ap_connect16||!ap_disconnect16||!ap_restore16||!ap_restore_deferred16) return 0;
    if (!ap_start_client16(start,set_language,utf8,token)) return 0;
    snprintf(ap_profile16,sizeof ap_profile16,"%s\\user",utf8);
    hos_user_dir=ap_profile16;
    ap_flag_count16=flags(ap_flags16,4096);ap_cursor16=cursor();
    ap_event_mode16=event_delivery();
    ap_enemy_load16(marker);
    /* Only dispatch new entries if the exact mod that started the client
       installed them. Older rooms and other enabled mods cannot opt in. */
    const char quick_file[]="quick-receipts-v1.txt";
    size_t dir=strlen(marker)-strlen("room-v1.txt");
    if (ap_event_mode16 && dir+sizeof quick_file<=sizeof marker) {
        memcpy(marker+dir,quick_file,sizeof quick_file);
        f=fopen(marker,"rb");
        if (f) {
            char bound[65];
            size_t bytes=fread(bound,1,sizeof bound,f);
            fclose(f);
            if (bytes==64 && !memcmp(bound,token,64)) {
                __atomic_store_n(&ap_quick_limit16,0,__ATOMIC_RELEASE);
                hos_log("OOTRR-AP quick receipts v1");
            }
        }
    }
    hos_log("OOTRR-AP native ABI 1: mod active, Archipelago profile loaded");
    return 1;
}

#include "ootrr_ap_items.inc"
/* Request the seed's registered receipt event on Link's thread. The vanilla
   pouch/event actions own all item effects (including upgrades, bottles, magic
   and dungeon credit); the flow commits ReceivedIndex after its grant. */
static int ap_lifecycle_blocked16(void);

static int ap_request_item16(Ctx *c,uint64_t actor,const char *name) {
    if (!ap_delivery_ready16 || actor!=ap_delivery_actor16 || ap_lifecycle_blocked16()) return 0;
    const uint64_t events=oot_singleton(c,OOT_EVENTMGR_SLOT);
    A64Fn make_arg=a64_lookup(0x80d99f10ULL),request=a64_lookup(0x80d9a820ULL);
    A64Fn set_link=a64_lookup(0x802dc440ULL),release_link=a64_lookup(0x8022b6f0ULL);
    if (!actor || !name || !events || !make_arg || !request || !set_link || !release_link) return 0;
    if (recomp_load64(c,events+104)) return 0;
    if (teleport.requested_at && hos_now_ns()-teleport.requested_at<8000000000LL) return 0;
    const Ctx saved=*c;
    const uint64_t arg=(c->x[31]-OOT_EVENT_ARG_SIZE-0x100)&~0xfULL;
    c->x[31]=arg;c->x[0]=arg;make_arg(c);
    const uint64_t buf=recomp_load64(c,arg+6800);
    const uint32_t cap=recomp_load32(c,arg+6808);
    const int ok=buf && strlen(name)+1<=cap;
    uint64_t result=0;
    if (ok) {
        memcpy(A64_PTR(buf),name,strlen(name)+1);
        c->x[31]=arg;c->x[0]=arg+0x1950;c->x[1]=actor;c->x[2]=0;set_link(c);
        if (!ap_lifecycle_blocked16()) {
            c->x[31]=arg;c->x[0]=events;c->x[1]=arg;request(c);result=c->x[0];
        }
    }
    for (unsigned i=0;i<2;i++) {
        const uint64_t link=arg+(i?0x1950:0x1968);
        recomp_store64(c,link,0x84994b20ULL);
        c->x[31]=arg;c->x[0]=link;release_link(c);
    }
    *c=saved;
    if (result) {
        if (ap_death16) ap_death16(2); /* hold a death arriving before the event becomes visible */
        hos_log("OOTRR-AP receipt: event %s accepted",name);
    }
    return ok && result!=0;
}

static void ap_invalidate_delivery16(void) {
    ap_delivery_ready16=0;
    ap_shop_tracking_pending16=0;
    if (ap_delivery_actor16) {
        ap_delivery_actor16=0;
        ap_delivery_mgr16=ap_delivery_core16=ap_delivery_life16=0;
        ap_delivery_epoch16++;
    }
}

/* A native inventory pause stops Link's update entirely. Observe the game's
   own Bool writes, without reading guest objects or starting events from that
   other worker. Serialize its notification with the player's lifecycle check.
   Loading invalidates a held death even when every guest address is reused. */
static SRWLOCK ap_lifecycle_lock16 = SRWLOCK_INIT;
static uint64_t ap_lifecycle_mgr16;
static uint64_t ap_lifecycle_generation16,ap_lifecycle_observed16;
static int ap_lifecycle_active16,ap_lifecycle_paused16,ap_lifecycle_loading16,ap_lifecycle_dirty16;

/* A pause can begin after the player gate but before this frame's request.
   Read only host intent here, never guest memory on the setter's worker.
   Unlock before any native event call, which can itself write a Bool. */
static int ap_lifecycle_blocked16(void) {
    AcquireSRWLockExclusive(&ap_lifecycle_lock16);
    const int blocked=ap_lifecycle_dirty16 || ap_lifecycle_paused16 || ap_lifecycle_loading16 ||
        !ap_lifecycle_active16 || ap_lifecycle_generation16!=ap_lifecycle_observed16;
    ReleaseSRWLockExclusive(&ap_lifecycle_lock16);
    return blocked;
}

void ootrr_ap_gamedata_bool16(uint64_t mgr,uint32_t key,uint32_t value,const char *build_mark) {
    (void)build_mark; /* The lifted call's marker proves the observer was linked. */
    if (key!=0x604aebe1u && key!=0xef2b60c2u && key!=0x04d31e64u) return;
    void (*report_goal)(uint32_t *,int,int)=0;
    AcquireSRWLockExclusive(&ap_lifecycle_lock16);
    /* A nonzero manager is published under this lock only after boot and a
       successful player check. Do not read API pointers during boot here. */
    if (mgr && mgr==ap_lifecycle_mgr16) {
        if (key==0x04d31e64u) {
            /* Defeat_Ganon.EndingProcess sets this exact unsaved Bool after
               the ending/credits and before GameOverPause returns to title.
               Link need not update again, so capture the native game-clear
               transition even while delivery is paused or loading. This is
               observation only: no guest state is read or changed here. */
            if (value==1) report_goal=ap_opened16;
        } else if (key==0xef2b60c2u) {
            ap_lifecycle_dirty16=1;
            if (value && !ap_lifecycle_loading16) {
                ap_lifecycle_generation16++;
                ap_lifecycle_active16=0;
                ap_lifecycle_paused16=0;
                ap_death16(-1);
            }
            ap_lifecycle_loading16=value!=0;
        } else if (ap_lifecycle_active16 && !ap_lifecycle_loading16) {
            ap_lifecycle_dirty16=1;
            ap_lifecycle_paused16=value!=0;
            if (value) ap_death16(2);
        }
    }
    ReleaseSRWLockExclusive(&ap_lifecycle_lock16);
    if (report_goal) {
        /* AP_Opened requires a non-null array even with no location checks.
           Its journal/network work must run outside the lifecycle lock. */
        uint32_t unused=0;
        /* This retained marker lets updated launchers reject older hosts even
           when the DLL digest and installed-file timestamps are unchanged. */
        hos_log("OOTRR-AP native game-clear hook 1: ending observed");
        report_goal(&unused,0,1);
    }
}

/* OOT 1.1.1's SelectorEventQueryCheckPlayerState (0x807672d0 /
   0x80233970) reads this native action controller. ActionVerb's own enum table
   identifies Wait=0x28, Fishing=0x34, Swim=0x54 and Crawl=0xea. The swim
   check at 0x80233dbc uses the same fallback verb. Swimming permits a
   DeathLink, but cannot start an item animation or recovery event.
   Unknown and transitional actions stay on hold.
   QueryNaviIsWaitPlayerStateDrawnFishingRod (0x82a95c90) also checks bit 10
   at Player+0xa38; keep the whole fishing session intact even between casts. */
enum ApControl16 { AP_HELD16, AP_SWIMMING16, AP_FREE16 };
static enum ApControl16 ap_control16(Ctx *c,uint64_t components,uint64_t core) {
    int paused=0;
    if (!oot_gamedata_bool(c,0x604aebe1u,&paused) || paused) return AP_HELD16; /* Sequence_IsPause */
    if (recomp_load32(c,core+0xa38)&0x400u) return AP_HELD16;
    const uint64_t controller=recomp_load64(c,components+0x188);
    const uint64_t action=controller?recomp_load64(c,controller+0x1c0):0;
    if (!action) return AP_HELD16;
    uint32_t verb=recomp_load32(c,action+0x28);
    if (verb==0x11au) verb=recomp_load32(c,action+0x4c);
    switch (verb) {
    case 0x01: /* Walk */
    case 0x02: /* WalkBackwards */
    case 0x03: /* Strafe */
    case 0x04: /* Run */
    case 0x15: /* TurnAround */
    case 0x16: /* Turn */
    case 0x28: /* Wait */
    case 0x41: /* LockOnWait */
    case 0x42: /* LockOnMove */
    case 0xd1: /* Idle */
        return AP_FREE16;
    case 0x54: { /* Swim includes surfacing, damage and climbing out. */
        /* Player.action.swim uses the player's main-action status, cleared
           by OneShotPlayerResetMainActionStatus (0x8292d1bc). Only accept
           ExecutePlayerSwimWait (0x82830dac), SwimMove (0x8282f6d0)
           and controlled SwimDive (0x8282e620). WaterDive is a separate
           entry verb. A forced sink is a different status (0x100000).
           A missing or transitional state holds the death until control
           returns, even if the outer verb still reads Swim. */
        if (recomp_load64(c,components+0x358)!=core) return AP_HELD16;
        const uint32_t swim=recomp_load32(c,core+0xe4c)&0x007f8000u;
        return swim==0x10000u || swim==0x20000u || swim==0x80000u ? AP_SWIMMING16 : AP_HELD16;
    }
    default:
        return AP_HELD16;
    }
}

/* Link's life object is separate from the saved PlayerStatus.Life value. The
   supported port identifies this core actor in hos_oot_lift_player too. Only
   this gameplay thread may touch it; title/loading/death also gate item grants. */
static int ap_player_inner16(Ctx *c,uint64_t actor,uint64_t components,int64_t now) {
    (void)now;
    if (!ap_cursor16 || !ap_death16) { ap_invalidate_delivery16(); return 0; }
    uint64_t mgr=oot_singleton(c,OOT_GAMEDATA_SLOT);
    int loading=0;
    if (ap_lifecycle_loading16 || !actor || !components || !mgr || !oot_gd_int(c,mgr,ap_cursor16) ||
        oot_pouch_count(c,oot_item_names[0])<0 ||
        (oot_gamedata_bool(c,0xef2b60c2u,&loading)&&loading)) {
        ap_invalidate_delivery16();
        ap_death16(-1);
        return 0;
    }
    uint64_t movement=recomp_load64(c,components+800);
    uint64_t core=movement>=0x1d50 ? movement-0x1d50 : 0;
    if (!core || !hos_oot_is_player(c,core)) { ap_invalidate_delivery16(); ap_death16(-1); return 0; }
    uint64_t life=recomp_load64(c,core+7184);
    uint64_t type=life?recomp_load64(c,life):0;
    if (type!=0x84b83438ULL && type!=0x84b6c400ULL) { ap_invalidate_delivery16(); ap_death16(-1); return 0; }
    if (ap_delivery_actor16 && (ap_delivery_actor16!=actor || ap_delivery_mgr16!=mgr ||
            ap_delivery_core16!=core || ap_delivery_life16!=life)) {
        ap_invalidate_delivery16();
        ap_death16(-1); /* another context must not inherit a held death or report the old life's death */
    }
    int current=(int32_t)recomp_load32(c,life+8);
    if (current<=0) { ap_invalidate_delivery16(); ap_death16(1); return 0; }
    const uint64_t events=oot_singleton(c,OOT_EVENTMGR_SLOT);
    const int busy=ap_lifecycle_paused16 || ap_lifecycle_loading16 || ap_shop_tracking_pending16 ||
        !events || recomp_load64(c,events+104);
    const enum ApControl16 control=busy ? AP_HELD16 : ap_control16(c,components,core);
    ap_delivery_ready16=control==AP_FREE16;
    const int death_state=control==AP_HELD16 ? 2 : 0;
    if (ap_death16(death_state)) {
        ap_invalidate_delivery16();
        __atomic_store_n((uint32_t*)A64_PTR(life+8),0,__ATOMIC_SEQ_CST);
        A64_MARK(life+8,4);
        oot_gd_set(c,mgr,0x31ab5580u,0,0); /* PlayerStatus.Life, never MaxLife */
        ap_death16(1); /* acknowledge the received death without bouncing it back */
        hos_log("OOTRR-AP DeathLink: Link's life %d -> 0%s",current,
                control==AP_SWIMMING16 ? " (OOTRR-AP native swimming hook 1)" : "");
        return 0;
    }
    ap_delivery_actor16=actor;
    ap_delivery_mgr16=mgr;ap_delivery_core16=core;ap_delivery_life16=life;
    return 1;
}

static int ap_player16(Ctx *c,uint64_t actor,uint64_t components,int64_t now) {
    AcquireSRWLockExclusive(&ap_lifecycle_lock16);
    ap_lifecycle_dirty16=0; /* Only a fresh player/native-state read rearms delivery. */
    const uint64_t mgr=oot_singleton(c,OOT_GAMEDATA_SLOT);
    if (ap_lifecycle_mgr16 && mgr!=ap_lifecycle_mgr16) {
        ap_lifecycle_active16=ap_lifecycle_paused16=ap_lifecycle_loading16=0;
    }
    if (ap_lifecycle_observed16!=ap_lifecycle_generation16) {
        ap_invalidate_delivery16();
        if (ap_death16) ap_death16(-1);
        ap_lifecycle_observed16=ap_lifecycle_generation16;
    }
    const int result=ap_player_inner16(c,actor,components,now);
    ap_lifecycle_active16=result!=0;
    if (result) ap_lifecycle_mgr16=ap_delivery_mgr16;
    else ap_lifecycle_paused16=0;
    ReleaseSRWLockExclusive(&ap_lifecycle_lock16);
    return result;
}

static void ap_tick16(Ctx *c,int64_t now) {
    static int64_t next, next_notice;
    if (!ap_cursor16 || now<next || ap_lifecycle_blocked16()) return;
    next=now+300000000;
    if (now>=next_notice) {
        char text[62];
        if(ap_note16(text,sizeof text)) {
            extern void hos_save_share_say(int row,const char *text);
            hos_save_share_say(HOS_SHARE_NOTICE,text);
            next_notice=now+4000000000LL;
        }
    }
    uint64_t mgr=oot_singleton(c,OOT_GAMEDATA_SLOT);
    uint64_t entry=mgr?oot_gd_int(c,mgr,ap_cursor16):0;
    if (!entry) return;
    int loading=0;
    if (oot_gamedata_bool(c,0xef2b60c2u,&loading)&&loading) return;
    /* Older local shelves could consume native stock without their AP flag.
       The room-bound quiet event reconciles tracking/stock and, when prepared,
       the skipped-story rewards. Its native flow owns all effects.
       Observe its completion before reporting checks or scheduling recovery;
       an accepted but not yet started event must not be requested twice. */
    static uint64_t shop_tracking_mgr,shop_tracking_epoch;
    static int shop_tracking_state;
    if (shop_tracking_mgr!=mgr || shop_tracking_epoch!=ap_delivery_epoch16) {
        shop_tracking_state=0;
        ap_shop_tracking_pending16=0;
        shop_tracking_mgr=mgr;shop_tracking_epoch=ap_delivery_epoch16;
    }
    const uint64_t shop_tracking=ap_event_mode16
        ? oot_gd_int(c,mgr,oot_murmur3("Archipelago.ShopTrackingResult")) : 0;
    if (shop_tracking && shop_tracking_state!=3) {
        const int status=(int32_t)recomp_load32(c,shop_tracking+0x1c);
        if (shop_tracking_state==2) {
            /* Poll before the ready-player gate below. Blocking this poll on
               our own latch would deadlock an accepted background job. */
            if (status!=1) return;
            shop_tracking_state=3;
            ap_shop_tracking_pending16=0;
        } else {
            if (!ap_delivery_ready16) return;
            const char *tracking_event="OOTRR_APShopTracking";
            const uint64_t opening_mask=oot_gd_int(c,mgr,oot_murmur3("Archipelago.OpeningReconciliationMask"));
            if (opening_mask) {
                const uint32_t selected=recomp_load32(c,opening_mask+0x1c);
                if (!selected || (selected&~3u)) return;
                /* Append-only AP source IDs, in opening_rewards.LOCATIONS
                   order: HC Zeldas Letter, then Song from Impa. Only selected
                   skipped checks belong to this unsaved capability mask.
                   Their progressive grants need a main event's native FIFO
                   barriers. Completed intro checks keep the zone job quiet. */
                static const char *const opening_flags[2]={
                    "Archipelago.Source.7311765","Archipelago.Source.7312175"};
                for (unsigned i=0;i<2;i++) {
                    int complete=0;
                    if ((selected&(1u<<i)) &&
                            (!oot_gamedata_bool(c,oot_murmur3(opening_flags[i]),&complete) || !complete)) {
                        tracking_event="OOTRR_APShopTrackingOpening";
                        break;
                    }
                }
            }
            if (status) {
                if (!shop_tracking_state && oot_gd_set(c,mgr,
                        oot_murmur3("Archipelago.ShopTrackingResult"),0,0)) shop_tracking_state=1;
                return;
            }
            if (ap_request_item16(c,ap_delivery_actor16,tracking_event)) {
                shop_tracking_state=2;
                ap_shop_tracking_pending16=1;
            }
            return;
        }
    }
    uint32_t opened[4096]; uint8_t states[4096]; int count=0,snapshot_valid=1;
    for(int i=0;i<ap_flag_count16;i++) {
        const char state=oot_flag_state(c,1,ap_flags16[i]);
        states[i]=(state=='0'||state=='1')?(uint8_t)state:255;
        if(states[i]==255) snapshot_valid=0;
        if(state=='1') opened[count++]=ap_flags16[i];
    }
    uint64_t final_boss=oot_gd_int(c,mgr,0x641e0375u);
    int won=final_boss && (int32_t)recomp_load32(c,final_boss+0x1c)>0;
    if(count || won) ap_opened16(opened,count,won);
    int index=(int)recomp_load32(c,entry+0x1c);
    if (index<0) return;
    int quick_end=__atomic_load_n(&ap_quick_limit16,__ATOMIC_ACQUIRE);
    if (quick_end>0 && index>=quick_end) {
        __atomic_store_n(&ap_quick_limit16,0,__ATOMIC_RELEASE);
        hos_log("OOTRR-AP receive all finished");
    }
    const int quick=index<quick_end;
    /* Poll the real cursor at most once per 33 ms while catching up. Never
       infer a commit from elapsed time or bypass the safe-player gate. */
    if (quick && ap_delivery_ready16) next=now+33000000LL;
    static int restore_pending,restore_clearing;
    static uint64_t restore_mgr,restore_epoch;
    const uint32_t restore_key=ap_event_mode16 && ap_restore16 && ap_restore_deferred16
        ? oot_murmur3("Archipelago.RestoreResult") : 0;
    if (restore_mgr!=mgr || restore_epoch!=ap_delivery_epoch16) {
        restore_pending=restore_clearing=0;
        restore_mgr=mgr;restore_epoch=ap_delivery_epoch16;
    }
    if (restore_pending) {
        const uint64_t result=restore_key?oot_gd_int(c,mgr,restore_key):0;
        if (!result) return;
        const int status=(int32_t)recomp_load32(c,result+0x1c);
        if (status==restore_pending) {
            /* The native flow has committed all effects and location flags.
               Its result never changes ReceivedIndex or sends an AP item. */
            restore_pending=0;
        } else if (status==-restore_pending) {
            ap_restore_deferred16(restore_pending);
            restore_pending=0;
        } else {
            /* Accepted does not mean started. Even a long idle-looking queue
               cannot justify another request without a result/context change. */
            return;
        }
    }
    static int pending=-1,pending_quick;
    static uint64_t pending_mgr,pending_epoch;
    static int64_t pending_at;
    if (pending>=0 && pending_mgr==mgr) {
        if (index==pending+1) {
            /* AP_Applied queues a four-second notice, not an inventory or
               network acknowledgement. A backlog needs one final notice. */
            if (!pending_quick) ap_applied16(pending);
            else {
                hos_log("OOTRR-AP quick receipt committed: %d",pending);
                if (index==quick_end) {
                    extern const char *hos_desired_language(void);
                    extern void hos_save_share_say(int row,const char *text);
                    const char *language=hos_desired_language();
                    int french=language && (!strcmp(language,"fr") || !strcmp(language,"fr-CA"));
                    hos_save_share_say(HOS_SHARE_NOTICE,french ?
                        "Objets en attente reçus." : "Pending items received.");
                    next_notice=now+4000000000LL;
                }
            }
        }
        if (index==pending) {
            /* An accepted event may still be queued while the event manager
               looks idle. Time alone never proves that its grant failed.
               Only a changed gameplay context permits re-requesting an
               uncommitted receipt; the saved cursor remains authoritative. */
            if (ap_event_mode16 && pending_epoch==ap_delivery_epoch16) return;
            if (!ap_event_mode16 && now-pending_at<5000000000LL) return;
        }
    }
    pending=-1;
    pending_quick=0;
    /* Reporting checks and observing a committed receipt are safe while Link
       is busy. Starting another grant (including quiet/legacy restoration) is
       not; leave its index and network queue untouched until normal control. */
    if (!ap_delivery_ready16) return;
    int item=ap_next16(index);
    if (!item) {
        if (quick) return; /* Keep the same boundary across a reconnect. */
        /* Network receipts have priority, including bottles/upgrades that can
           unblock a local refill. Old profiles have no registered whitelist. */
        if (!restore_key || !ap_delivery_actor16) return;
        const uint64_t events=oot_singleton(c,OOT_EVENTMGR_SLOT);
        if (!events || recomp_load64(c,events+104)) return;
        const int location=ap_restore16(states,ap_flag_count16);
        if (location<=0) return;
        const uint64_t result=oot_gd_int(c,mgr,restore_key);
        if (!result) return;
        const int status=(int32_t)recomp_load32(c,result+0x1c);
        if (status) {
            if (!restore_clearing && oot_gd_set(c,mgr,restore_key,0,0)) restore_clearing=1;
            return;
        }
        /* A queued clear is not a visible clear: observe zero before reusing
           an old +/-location result. A fresh zero can be cleared and used now. */
        if (!restore_clearing && !oot_gd_set(c,mgr,restore_key,0,0)) return;
        restore_clearing=0;
        char event[64];
        snprintf(event,sizeof event,"OOTRR_APRestore_%d",location);
        if (ap_request_item16(c,ap_delivery_actor16,event)) restore_pending=location;
        return;
    }
    if (ap_event_mode16) {
        const char *event=ap_eventname16(item);
        char replay[64];
        if (event && snapshot_valid && ap_receipt_replay16 && ap_receipt_replay16(index,item)) {
            snprintf(replay,sizeof replay,"OOTRR_APTradeReplay_%d",item);
            event=replay;
        } else if (event && quick) {
            snprintf(replay,sizeof replay,index+1==quick_end ? "OOTRR_APLast_%d" : "OOTRR_APQuiet_%d",item);
            event=replay;
        }
        if (event && ap_request_item16(c,ap_delivery_actor16,event)) {
            pending=index;pending_mgr=mgr;pending_epoch=ap_delivery_epoch16;pending_at=now;
            pending_quick=quick;
        }
        return;
    }
    if (item==AP_RUPEE_ID) {
        const uint32_t key=0xa77921d7u;
        uint64_t money=oot_gd_int(c,mgr,key);
        if (!money) return;
        int current=(int)recomp_load32(c,money+0x1c),capacity=0;
        oot_capacity(c,mgr,"Rupee",&capacity);
        if(capacity<=0) capacity=99;
        if(current<0) return;
        if(current<capacity && !oot_gd_set(c,mgr,key,current+(capacity-current<5?capacity-current:5),0)) return;
    } else {
        const char *name=ap_item_name16(item);
        if (!name) return;
        int previous=oot_item_get(c,name);
        if (previous<0 || (previous==0 && !oot_item_give(c,name,1))) return;
    }
    /* Both values go through the same GameData update queue and save. A rollback
       also restores the index, so ReceivedItems replay can deliver it again. */
    if (oot_gd_set(c,mgr,ap_cursor16,(uint32_t)(index+1),0)) {
        pending=index;pending_mgr=mgr;pending_at=now;
    }
}
#else
#define ap_boot16() 1
#define ap_player16(c,actor,components,now) 1
#define ap_tick16(c,now) ((void)0)
#endif
