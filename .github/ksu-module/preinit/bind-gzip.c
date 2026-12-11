typedef unsigned long ulong;
typedef long slong;
static inline slong sc0(slong n){register slong x8 __asm__("x8")=n;register slong x0 __asm__("x0");__asm__ volatile("svc 0":"=r"(x0):"r"(x8):"memory");return x0;}
static inline slong sc1(slong n,slong a){register slong x0 __asm__("x0")=a;register slong x8 __asm__("x8")=n;__asm__ volatile("svc 0":"+r"(x0):"r"(x8):"memory");return x0;}
static inline slong sc2(slong n,slong a,slong b){register slong x0 __asm__("x0")=a;register slong x1 __asm__("x1")=b;register slong x8 __asm__("x8")=n;__asm__ volatile("svc 0":"+r"(x0):"r"(x1),"r"(x8):"memory");return x0;}
static inline slong sc3(slong n,slong a,slong b,slong c){register slong x0 __asm__("x0")=a;register slong x1 __asm__("x1")=b;register slong x2 __asm__("x2")=c;register slong x8 __asm__("x8")=n;__asm__ volatile("svc 0":"+r"(x0):"r"(x1),"r"(x2),"r"(x8):"memory");return x0;}
static inline slong sc4(slong n,slong a,slong b,slong c,slong d){register slong x0 __asm__("x0")=a;register slong x1 __asm__("x1")=b;register slong x2 __asm__("x2")=c;register slong x3 __asm__("x3")=d;register slong x8 __asm__("x8")=n;__asm__ volatile("svc 0":"+r"(x0):"r"(x1),"r"(x2),"r"(x3),"r"(x8):"memory");return x0;}
static inline slong sc5(slong n,slong a,slong b,slong c,slong d,slong e){register slong x0 __asm__("x0")=a;register slong x1 __asm__("x1")=b;register slong x2 __asm__("x2")=c;register slong x3 __asm__("x3")=d;register slong x4 __asm__("x4")=e;register slong x8 __asm__("x8")=n;__asm__ volatile("svc 0":"+r"(x0):"r"(x1),"r"(x2),"r"(x3),"r"(x4),"r"(x8):"memory");return x0;}
static ulong slen(const char*s){ulong n=0;while(s[n])n++;return n;}
static void msg(const char*s){sc3(64,2,(slong)s,slen(s));}
static int trace_enabled;
static void trace(const char*s){if(!trace_enabled)return;slong f=sc4(56,-100,(slong)"/metadata/airdrop/ksu-wondertap/preinit-trace.log",1|64|512|1024,0600);if(f>=0){sc3(64,f,(slong)s,slen(s));sc1(57,f);}}
static int gunzip(const char*src,const char*dst){slong p=sc5(220,17,0,0,0,0);if(p<0)return 1;if(p==0){slong f=sc4(56,-100,(slong)dst,1|64|512,0600);if(f<0||sc3(24,f,1,0)<0)sc1(93,111);if(f!=1)sc1(57,f);char*const a[]={"/system/bin/gzip","-dc",(char*)src,0};char*const e[]={"PATH=/system/bin",0};sc3(221,(slong)a[0],(slong)a,(slong)e);sc1(93,112);}slong st=0;if(sc4(260,p,(slong)&st,0,0)<0)return 1;return st?1:0;}
static void cleanup(char**t,int n){for(int i=0;i<n;i++)sc3(35,-100,(slong)t[i],0);}
int main(int argc,char**argv){if(argc!=7&&argc!=8){msg("bind-gzip: expected 3 source/target pairs\n");return 2;}trace_enabled=argc==8;trace("helper-start\n");char*t[]={"/metadata/airdrop/ksu-wondertap/module-0.ko","/metadata/airdrop/ksu-wondertap/module-1.ko","/metadata/airdrop/ksu-wondertap/module-2.ko"};for(int i=0;i<3;i++)if(gunzip(argv[1+i*2],t[i])){trace("decompress-failed\n");cleanup(t,i+1);msg("bind-gzip: decompression failed\n");return 1;}trace("decompress-ok\n");int done=0;for(int i=0;i<3;i++){if(sc5(40,(slong)t[i],(slong)argv[2+i*2],0,4096,0)<0){trace("bind-failed\n");for(int j=done-1;j>=0;j--)sc2(39,(slong)argv[2+j*2],2);cleanup(t,3);msg("bind-gzip: bind mount failed\n");return 1;}done++;trace(i==0?"bound-cfg80211\n":i==1?"bound-mac80211\n":"bound-wlan\n");}trace("all-bound\n");msg("bind-gzip: all three WLAN paths bound\n");return 0;}
__asm__(".global _start\n_start:\n ldr x0,[sp]\n add x1,sp,#8\n bl main\n mov x8,#93\n svc #0\n");

