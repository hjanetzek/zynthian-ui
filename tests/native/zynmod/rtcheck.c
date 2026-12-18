/* An allocation counter for RT-safety tests (LD_PRELOAD): counts malloc/calloc/realloc/free and the
 * aligned allocators called on a thread while it is marked (rtcheck_probe(1) .. rtcheck_probe(0), the
 * hook zynmod's callback calls through zynmod_set_rt_probe). glibc only (__libc_* allocators). */
#define _GNU_SOURCE
#include <stdatomic.h>
#include <stddef.h>

extern void* __libc_malloc(size_t);
extern void* __libc_calloc(size_t, size_t);
extern void* __libc_realloc(void*, size_t);
extern void* __libc_memalign(size_t, size_t);
extern void __libc_free(void*);

static __thread int in_rt __attribute__((tls_model("initial-exec")));
static _Atomic unsigned long rt_allocs, rt_frees, probes;

void* malloc(size_t n) {
    if (in_rt)
        rt_allocs++;
    return __libc_malloc(n);
}

void* calloc(size_t a, size_t b) {
    if (in_rt)
        rt_allocs++;
    return __libc_calloc(a, b);
}

void* realloc(void* p, size_t n) {
    if (in_rt)
        rt_allocs++;
    return __libc_realloc(p, n);
}

void* memalign(size_t align, size_t n) {
    if (in_rt)
        rt_allocs++;
    return __libc_memalign(align, n);
}

void* aligned_alloc(size_t align, size_t n) {
    if (in_rt)
        rt_allocs++;
    return __libc_memalign(align, n);
}

int posix_memalign(void** out, size_t align, size_t n) {
    if (in_rt)
        rt_allocs++;
    *out = __libc_memalign(align, n);
    return *out ? 0 : 12;
}

void free(void* p) {
    if (in_rt && p)
        rt_frees++;
    __libc_free(p);
}

void rtcheck_probe(int entering) {
    in_rt = entering;
    if (entering)
        probes++;
}

unsigned long rtcheck_allocs(void) { return rt_allocs; }
unsigned long rtcheck_frees(void) { return rt_frees; }
unsigned long rtcheck_probes(void) { return probes; }
