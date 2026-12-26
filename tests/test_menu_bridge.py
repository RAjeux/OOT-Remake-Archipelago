"""Compile the real Options-menu bridge and check its bounded DLL dispatch."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
source = (ROOT / "native/ootrr_archipelago.inc").read_text(encoding="utf-8")
bridge = source[source.index("/* Quick receipt queue"):
                source.index("/* Only the packaged AP DLL")]
marker_check = source[source.index("    const char quick_file[]="):
                      source.index('    hos_log("OOTRR-AP native ABI 1: mod active')]
header = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#ifndef _WIN32
#define __declspec(x)
#endif
static int (*ap_connection_info16)(char *,int);
static int (*ap_connect16)(char *,char *,int,int);
static int (*ap_disconnect16)(void);
static int (*ap_next16)(int);
static int length, probes, drop_after, requests;
static int next_item(int index) {
    assert(index>=0);
    ++probes;
    if(drop_after && probes>drop_after)return 0;
    return index<length ? 2000 : 0;
}
static void hos_log(const char *format,...) { (void)format; ++requests; }
static int reads, connects, disconnects, answer=1;
static int info(char *out,int cap) {
    ++reads;
    const char text[]="{\"state\":\"connected\",\"has_password\":true}";
    if (!out || cap<(int)sizeof text) return 0;
    memcpy(out,text,sizeof text);
    return sizeof text-1;
}
static int connect_now(char *server,char *password,int mode,int automatic) {
    assert(!strcmp(server,"127.0.0.1:38281"));
    assert(!strcmp(password,"private test password"));
    assert(mode==1 && automatic==0);
    ++connects;
    return answer;
}
static int disconnect_now(void) { ++disconnects; return 1; }
'''
checks = r'''
static void check_marker(int ap_event_mode16, int size, int match) {
    char marker[1024]="room-v1.txt",token[65];
    memset(token,'a',64);
    token[64]=0;
    FILE *f;
    if(size>=0) {
        f=fopen("quick-receipts-v1.txt","wb");
        assert(f);
        for(int i=0;i<size;i++) assert(fputc(match?'a':'b',f)!=EOF);
        assert(fclose(f)==0);
    }
''' + marker_check + r'''
}
int main(void) {
    char out[256]="stale state";
    assert(ootrr_ap_menu16(0,0,0,0,0,out,sizeof out)==0 && !out[0]);
    assert(!reads && !connects && !disconnects);
    ap_connection_info16=info;
    ap_connect16=connect_now;
    ap_disconnect16=disconnect_now;
    assert(ootrr_ap_menu16(0,0,0,0,0,out,sizeof out)>0);
    assert(reads==1 && !connects && !disconnects);
    assert(!strstr(out,"private test password"));
    for (answer=1;answer>=-4;--answer) {
        assert(ootrr_ap_menu16(1,"127.0.0.1:38281","private test password",1,0,out,sizeof out)==answer);
        assert(out[0] && !strstr(out,"private test password"));
    }
    assert(connects==6 && !disconnects);
    assert(ootrr_ap_menu16(2,0,0,0,0,out,sizeof out)==1 && disconnects==1);
    assert(ootrr_ap_menu16(8,0,0,0,0,out,sizeof out)==-2 && !out[0]);
    assert(ootrr_ap_menu16(1,0,"",0,0,out,sizeof out)==-2);
    assert(ootrr_ap_menu16(1,"",0,0,0,out,sizeof out)==-2);
    assert(connects==6 && disconnects==1);
    assert(ootrr_ap_menu16(0,0,0,0,0,0,0)==0);
    char short_buffer[3]={'x','x','x'};
    assert(ootrr_ap_menu16(0,0,0,0,0,short_buffer,2)==0);
    assert(short_buffer[0]==0 && short_buffer[2]=='x');
    /* The menu only submits a history boundary. No credentials, disconnection
       or game state can be involved, including when called on the title screen. */
    const int prior_reads=reads;
    #define STATE() ootrr_ap_menu16(4,0,0,0,0,0,0)
    #define RECEIVE() ootrr_ap_menu16(3,0,0,0,0,0,0)
    assert(!STATE() && !RECEIVE()); /* old/unsupported mod */
    check_marker(1,-1,0); assert(!STATE()); /* missing marker */
    check_marker(1,63,1); assert(!STATE());
    check_marker(1,65,1); assert(!STATE());
    check_marker(1,64,0); assert(!STATE()); /* different room */
    check_marker(0,64,1); assert(!STATE()); /* historical delivery mode */
    check_marker(1,64,1); assert(STATE()==1);
    requests=0;
    assert(STATE()==1 && !RECEIVE()); /* no network API */
    ap_next16=next_item;
    assert(!RECEIVE() && STATE()==1 && probes==1 && !requests);
    probes=0; length=325; drop_after=1; /* disconnect before confirmation */
    assert(!RECEIVE() && STATE()==1 && !requests);
    drop_after=0;
    const int lengths[]={1,2,3,262,1024,32769,0x7fffffff};
    for (int i=0;i<7;i++) {
        probes=0; length=lengths[i];
        assert(RECEIVE()==1 && STATE()==2 && ap_quick_limit16==length);
        assert(requests==i+1 && probes<=33);
        const int checked=probes;
        length=4444; /* later receipts do not expand the active batch */
        assert(!RECEIVE() && STATE()==2 && ap_quick_limit16==lengths[i]);
        assert(probes==checked && requests==i+1);
        ap_quick_limit16=0; /* actual completion is covered by test_link */
    }
    assert(reads==prior_reads && connects==6 && disconnects==1);
    return 0;
}
'''
folder = ROOT / "build/tests"
folder.mkdir(parents=True, exist_ok=True)
c_file = folder / "check_menu_bridge.c"
c_file.write_text(header + bridge + checks, encoding="utf-8")
executable = folder / ("check_menu_bridge.exe" if os.name == "nt" else "check_menu_bridge")
compiler = os.environ.get("CC") or shutil.which("gcc") or "clang"
subprocess.run([compiler, "-std=c11", "-Wall", "-Werror", str(c_file), "-o", str(executable)], check=True)
with tempfile.TemporaryDirectory() as isolated:
    subprocess.run([str(executable.resolve())], check=True, cwd=isolated)
print("PASS Options bridge: inactive mod, connect/disconnect, errors, no password disclosure, bounded one-shot history snapshots.")
