#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "puff.h"
int preinit_setjmp(int env[1]) { (void)env; return 0; }
__attribute__((noreturn)) void preinit_longjmp(int env[1], int value) { (void)env; (void)value; exit(2); }
static unsigned int little32(const unsigned char *p) {
    return (unsigned int)p[0] | ((unsigned int)p[1] << 8) |
           ((unsigned int)p[2] << 16) | ((unsigned int)p[3] << 24);
}
static unsigned char *load_file(const char *path, unsigned long *size) {
    FILE *f = fopen(path, "rb");
    if (!f || fseek(f, 0, SEEK_END) || (*size = (unsigned long)ftell(f)) == 0 ||
        fseek(f, 0, SEEK_SET)) return NULL;
    unsigned char *data = malloc(*size);
    if (!data || fread(data, 1, *size, f) != *size) return NULL;
    fclose(f);
    return data;
}
int main(int argc, char **argv) {
    if (argc != 3) return 2;
    unsigned long gz_size = 0, expected_size = 0;
    unsigned char *gz = load_file(argv[1], &gz_size);
    unsigned char *expected = load_file(argv[2], &expected_size);
    if (!gz || !expected || gz_size < 18 || gz[0] != 0x1f || gz[1] != 0x8b ||
        gz[2] != 8 || gz[3] != 0 || little32(gz + gz_size - 4) != expected_size)
        return 3;
    unsigned long out_size = expected_size, in_size = gz_size - 18;
    unsigned char *out = malloc(out_size);
    if (!out) return 4;
    int result = puff(out, &out_size, gz + 10, &in_size);
    if (result || out_size != expected_size || in_size != gz_size - 18 ||
        memcmp(out, expected, expected_size)) return 5;
    puts("puff gzip payload matches the packaged WLAN module");
    free(out); free(expected); free(gz);
    return 0;
}

