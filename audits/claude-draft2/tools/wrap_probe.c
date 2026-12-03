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
/* 0afdc1f WIRE §4 step 3 order, literally: P shape -> n; B,C scalar; L<=2^61-1; count compare;
 * ordinary = actual frame size <= B; recovery n <= (B-64)/32.  Returns reason code (0 = accept). */
static int spec_0afdc1f(uint64_t L, uint32_t C, uint32_t B, uint32_t P) {
    if (P < 80 || (P - 80) % 4) return 1;                 /* manifest_length */
    uint64_t n = (P - 80) / 4;
    if (B < 112 || C < 1 || C > B - 36) return 2;          /* chunk_size / budget scalar */
    if (L > (1ULL << 61) - 1) return 3;                    /* object_length */
    if (L / C + (L % C != 0) != n) return 1;               /* manifest_length */
    if ((uint64_t)32 + P > B) return 4;                    /* ordinary_budget */
    if (n > (uint64_t)(B - 64) / 32) return 5;             /* recovery_budget */
    return 0;
}
int main(void) {
    struct { uint64_t L; uint32_t C, B, P; const char *what; } t[] = {
        {1ULL << 62, 1, 4096, 80, "L=2^62 C=1 P=80 (N wraps 4N,32N to 0)"},
        {(1ULL << 59), 1, 4096, 80 + 4 * 0, "L=2^59 C=1 (32N wraps, 4N does not)"},
        {27, 9, 1024, 92, "valid 3-chunk"},
        {0, 1, 112, 80, "valid empty at B=112"},
        {1ULL << 61, 1, 4096, 80, "fixture sha_length_boundary L=2^61"},
        {21, 9, 192, 92, "manifest fixture (valid)"},
        {4294967259ULL * 134217725ULL, 4294967259U, 4294967295U, 80 + 4 * 134217725U, "wire-ceiling layout (valid)"},
    };
    for (unsigned i = 0; i < sizeof t / sizeof t[0]; i++)
        printf("%-42s naive=%d checked=%d spec_0afdc1f_reason=%d\n", t[i].what, naive(t[i].L, t[i].C, t[i].B, t[i].P),
               checked(t[i].L, t[i].C, t[i].B, t[i].P), spec_0afdc1f(t[i].L, t[i].C, t[i].B, t[i].P));
    return 0;
}
