#include <stdio.h>
int add(int a, int b) { return a + b; }
int main(void) {
    int result = add(7, 35);
    printf("%d\n", result);
    return 0;
}
