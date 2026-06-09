#include <stdio.h>

// In-place recursive quicksort (Lomuto partition) on a small int array.
void quicksort(int *a, int lo, int hi) {
    if (lo >= hi) return;
    int pivot = a[hi];
    int i = lo - 1;
    for (int j = lo; j < hi; j++) {
        if (a[j] < pivot) {
            i++;
            int t = a[i]; a[i] = a[j]; a[j] = t;   // swap a[i], a[j]
        }
    }
    int t = a[i + 1]; a[i + 1] = a[hi]; a[hi] = t;  // place pivot
    int p = i + 1;
    quicksort(a, lo, p - 1);
    quicksort(a, p + 1, hi);
}

int main(void) {
    int a[8] = {9, 3, 7, 1, 8, 2, 5, 4};
    int n = 8;
    quicksort(a, 0, n - 1);
    for (int k = 0; k < n; k++)
        printf("%d\n", a[k]);     // expect 1..8 in order
    return 0;
}
