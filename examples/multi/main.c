// main.c — uses functions defined in math.c (separate translation unit).
#include <stdio.h>

int square(int x);          // declared here, defined in math.c
int add(int a, int b);

int main(void) {
    int r = add(square(3), square(4));   // 9 + 16 = 25
    printf("%d\n", r);                    // expect: 25
    return 0;
}
