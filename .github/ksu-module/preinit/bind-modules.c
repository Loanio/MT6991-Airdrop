typedef long slong;
static inline slong sc2(slong n,slong a,slong b){register slong x0 __asm__("x0")=a;register slong x1 __asm__("x1")=b;register slong x8 __asm__("x8")=n;__asm__ volatile("svc 0":"+r"(x0):"r"(x1),"r"(x8):"memory");return x0;}
static inline slong sc3(slong n,slong a,slong b,slong c){register slong x0 __asm__("x0")=a;register slong x1 __asm__("x1")=b;register slong x2 __asm__("x2")=c;register slong x8 __asm__("x8")=n;__asm__ volatile("svc 0":"+r"(x0):"r"(x1),"r"(x2),"r"(x8):"memory");return x0;}
static inline slong sc5(slong n,slong a,slong b,slong c,slong d,slong e){register slong x0 __asm__("x0")=a;register slong x1 __asm__("x1")=b;register slong x2 __asm__("x2")=c;register slong x3 __asm__("x3")=d;register slong x4 __asm__("x4")=e;register slong x8 __asm__("x8")=n;__asm__ volatile("svc 0":"+r"(x0):"r"(x1),"r"(x2),"r"(x3),"r"(x4),"r"(x8):"memory");return x0;}
static unsigned long slen(const char*s){unsigned long n=0;while(s[n])n++;return n;}
static void msg(const char*s){sc3(64,2,(slong)s,slen(s));}
static void logline(const char*s){slong f=sc5(56,-100,(slong)"/metadata/airdrop/ksu-wondertap/preinit-trace.log",1|64|1024,0600,0);if(f>=0){sc3(64,f,(slong)s,slen(s));sc2(57,f,0);}}
int main(int argc,char**argv){if(argc!=7){msg("bind-modules: expected 3 source/target pairs\n");return 2;}logline("raw-helper-start\n");int done=0;for(int i=0;i<3;i++){slong r=sc5(40,(slong)argv[1+i*2],(slong)argv[2+i*2],0,4096,0);if(r<0){logline(i==0?"bind-cfg80211-failed\n":i==1?"bind-mac80211-failed\n":"bind-wlan-failed\n");for(int j=done-1;j>=0;j--)sc2(39,(slong)argv[2+j*2],2);msg("bind-modules: bind mount failed\n");return 1;}done++;logline(i==0?"bound-cfg80211\n":i==1?"bound-mac80211\n":"bound-wlan\n");}logline("all-bound\n");msg("bind-modules: all three WLAN paths bound\n");return 0;}
__asm__(".global _start\n_start:\n ldr x0,[sp]\n add x1,sp,#8\n bl main\n mov x8,#93\n svc #0\n");

