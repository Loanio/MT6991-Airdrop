typedef unsigned long ulong;
typedef long slong;

static inline slong syscall5(slong nr, slong a0, slong a1, slong a2, slong a3, slong a4) {
  register slong x0 __asm__("x0") = a0;
  register slong x1 __asm__("x1") = a1;
  register slong x2 __asm__("x2") = a2;
  register slong x3 __asm__("x3") = a3;
  register slong x4 __asm__("x4") = a4;
  register slong x8 __asm__("x8") = nr;
  __asm__ volatile("svc 0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x8) : "memory");
  return x0;
}

static inline slong syscall3(slong nr, slong a0, slong a1, slong a2) {
  register slong x0 __asm__("x0") = a0;
  register slong x1 __asm__("x1") = a1;
  register slong x2 __asm__("x2") = a2;
  register slong x8 __asm__("x8") = nr;
  __asm__ volatile("svc 0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x8) : "memory");
  return x0;
}

static void message(const char *s, ulong n) {
  syscall3(64, 2, (slong)s, n);
}

int main(int argc, char **argv) {
  if (argc != 7) {
    message("bindmods: expected 3 source/target pairs\n", sizeof("bindmods: expected 3 source/target pairs\n") - 1);
    return 2;
  }
  int done = 0;
  for (int i = 1; i < argc; i += 2) {
    slong r = syscall5(40, (slong)argv[i], (slong)argv[i + 1], 0, 4096, 0);
    if (r < 0) {
      message("bindmods: bind mount failed\n", sizeof("bindmods: bind mount failed\n") - 1);
      for (int j = done - 1; j >= 0; --j)
        syscall3(39, (slong)argv[2 + j * 2], 2, 0);
      return 1;
    }
    ++done;
  }
  message("bindmods: all three WLAN paths bound\n", sizeof("bindmods: all three WLAN paths bound\n") - 1);
  return 0;
}

__asm__(
  ".global _start\n"
  "_start:\n"
  "  ldr x0, [sp]\n"
  "  add x1, sp, #8\n"
  "  bl main\n"
  "  mov x8, #93\n"
  "  svc #0\n"
);
