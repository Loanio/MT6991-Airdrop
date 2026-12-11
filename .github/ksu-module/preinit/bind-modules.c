typedef long slong;
static inline slong sc2(slong n,slong a,slong b){register slong x0 __asm__("x0")=a;register slong x1 __asm__("x1")=b;register slong x8 __asm__("x8")=n;__asm__ volatile("svc 0":"+r"(x0):"r"(x1),"r"(x8):"memory");return x0;}
static inline slong sc3(slong n,slong a,slong b,slong c){register slong x0 __asm__("x0")=a;register slong x1 __asm__("x1")=b;register slong x2 __asm__("x2")=c;register slong x8 __asm__("x8")=n;__asm__ volatile("svc 0":"+r"(x0):"r"(x1),"r"(x2),"r"(x8):"memory");return x0;}
static inline slong sc5(slong n,slong a,slong b,slong c,slong d,slong e){register slong x0 __asm__("x0")=a;register slong x1 __asm__("x1")=b;register slong x2 __asm__("x2")=c;register slong x3 __asm__("x3")=d;register slong x4 __asm__("x4")=e;register slong x8 __asm__("x8")=n;__asm__ volatile("svc 0":"+r"(x0):"r"(x1),"r"(x2),"r"(x3),"r"(x4),"r"(x8):"memory");return x0;}
static unsigned long slen(const char*s){unsigned long n=0;while(s[n])n++;return n;}
static void msg(const char*s){sc3(64,2,(slong)s,slen(s));}
static void logline(const char*s){slong f=sc5(56,-100,(slong)"/metadata/airdrop/ksu-wondertap/preinit-trace.log",1|64|1024,0600,0);if(f>=0){sc3(64,f,(slong)s,slen(s));sc2(57,f,0);}}
static void logerr(const char*label,slong err){char b[80];unsigned long i=0;while(label[i]&&i<40){b[i]=label[i];i++;}b[i++]='=';unsigned long n=(unsigned long)(-err);char d[20];unsigned long j=0;do{d[j++]='0'+n%10;n/=10;}while(n&&j<19);while(j)b[i++]=d[--j];b[i++]='\n';b[i]=0;logline(b);}
int main(int argc,char**argv){if(argc!=1){msg("bind-modules: no arguments expected\n");return 2;}logline("overlay-helper-start\n");static char opts[]="lowerdir=/vendor_dlkm/lib/modules,upperdir=/metadata/airdrop/ksu-wondertap/upper,workdir=/metadata/airdrop/ksu-wondertap/work";slong r=sc5(40,(slong)"overlay",(slong)"/vendor_dlkm/lib/modules",(slong)"overlay",0,(slong)opts);if(r<0){logerr("overlay-errno",r);msg("bind-modules: overlay mount failed\n");return 1;}logline("overlay-mounted\n");msg("bind-modules: overlay mounted\n");return 0;}
__asm__(".global _start\n_start:\n ldr x0,[sp]\n add x1,sp,#8\n bl main\n mov x8,#93\n svc #0\n");

