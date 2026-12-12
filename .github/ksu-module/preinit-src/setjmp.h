typedef int jmp_buf[1];
int preinit_setjmp(jmp_buf env);
__attribute__((noreturn)) void preinit_longjmp(jmp_buf env, int value);
#define setjmp(env) preinit_setjmp(env)
#define longjmp(env, value) preinit_longjmp((env), (value))

