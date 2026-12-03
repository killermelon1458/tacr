/* Cross-language check: generic chunk math in C uint64_t with checked arithmetic.
   Reads "L C i" triples on stdin, prints N offset length or an error. Also shows
   the naive (L+C-1)/C overflow the spec warns about. */
#include <stdio.h>
#include <stdint.h>
#include <inttypes.h>
int main(void){
  uint64_t L,C,i;
  while (scanf("%" SCNu64 " %" SCNu64 " %" SCNu64,&L,&C,&i)==3){
    if(C==0){puts("ERR C=0");continue;}
    uint64_t N=L/C+(L%C?1:0);
    uint64_t naive=(L+C-1)/C;            /* wraps for large L */
    uint64_t off; if(__builtin_mul_overflow(i,C,&off)||i>=N){printf("N=%" PRIu64 " ERR index\n",N);continue;}
    uint64_t rem=L-off, len=rem<C?rem:C;
    uint64_t end; int ovf=__builtin_add_overflow(off,len,&end);
    printf("N=%" PRIu64 " naiveN=%" PRIu64 "%s off=%" PRIu64 " len=%" PRIu64 " end_ovf=%d\n",N,naive,naive!=N?" (NAIVE WRONG)":"",off,len,ovf);
  }
  return 0;
}
