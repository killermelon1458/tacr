#include <assert.h>
#include <stdint.h>
#include <stdio.h>

static uint32_t be32(const uint8_t bytes[4])
{
    return ((uint32_t)bytes[0] << 24) | ((uint32_t)bytes[1] << 16) |
           ((uint32_t)bytes[2] << 8) | bytes[3];
}

int main(void)
{
    const uint8_t payload_bytes[] = {0xff, 0xff, 0xff, 0xdf};
    const uint64_t budget = UINT32_MAX;
    const uint64_t chunk = budget - 36;
    const uint64_t n = (budget - 40) / 32;
    const uint64_t length = n * chunk;
    assert((uint64_t)be32(payload_bytes) + 32 == budget);
    assert((uint64_t)UINT32_MAX + 32 > budget);
    assert(92 + 4 * n <= budget && 40 + 32 * n <= budget);
    assert(40 + 32 * (n + 1) > budget);
    assert((length - 1) / chunk + 1 == n);
    assert(length / chunk + 1 == n + 1);
    assert(length == UINT64_C(576460738747433034));

    const uint64_t generic_length = UINT64_MAX;
    const uint64_t generic_chunk = UINT64_C(4294967297);
    const uint64_t count = generic_length / generic_chunk +
                           (generic_length % generic_chunk != 0);
    assert(count == UINT32_MAX);
    assert((count - 1) * generic_chunk < generic_length);
    puts("C: endian conversion, envelope overflow, V1 max+1 rejection and full unsigned generic layout");
}
