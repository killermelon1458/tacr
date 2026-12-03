/* X6 cross-language probe: proposed Draft 2 MANIFEST validation in C uint64_t.
 * naive(): derive N=ceil(L/C) then check P==80+4N, 112+4N<=B, 64+32N<=B (wrapping u64),
 *          omitting the "redundant" L<=2^61-1 check.
 * checked(): derive N from P (bounded), compare with ceil(L/C) without multiplying N. */
#include <stdint.h>
#include <stdio.h>
static int naive(uint64_t L, uint32_t C, uint32_t B, uint32_t P) {
    uint64_t N = L / C + (L % C != 0);
    return (uint64_t)P == 80 + 4 * N && 112 + 4 * N <= B && 64 + 32 * N <= B && C <= B - 36;
}
static int checked(uint64_t L, uint32_t C, uint32_t B, uint32_t P) {
    if (C == 0 || B < 112 || P < 80 || (P - 80) % 4) return 0;
    uint64_t n = (P - 80) / 4;                       /* <= 2^30 */
    if (L / C + (L % C != 0) != n) return 0;
    return C <= B - 36 && 112 + 4 * n <= B && 64 + 32 * n <= B;
}
int main(void) {
    struct { uint64_t L; uint32_t C, B, P; const char *what; } t[] = {
        {1ULL << 62, 1, 4096, 80, "L=2^62 C=1 P=80 (N wraps 4N,32N to 0)"},
        {(1ULL << 59), 1, 4096, 80 + 4 * 0, "L=2^59 C=1 (32N wraps, 4N does not)"},
        {27, 9, 1024, 92, "valid 3-chunk"},
        {0, 1, 112, 80, "valid empty at B=112"},
    };
    for (unsigned i = 0; i < sizeof t / sizeof t[0]; i++)
        printf("%-42s naive=%d checked=%d\n", t[i].what, naive(t[i].L, t[i].C, t[i].B, t[i].P),
               checked(t[i].L, t[i].C, t[i].B, t[i].P));
    return 0;
}
