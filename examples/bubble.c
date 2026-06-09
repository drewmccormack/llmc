int main(void) {
    int a[6] = {5, 2, 9, 1, 5, 6};
    int n = 6;
    for (int i = 0; i < n - 1; i++) {
        for (int j = 0; j < n - 1 - i; j++) {
            if (a[j] > a[j + 1]) {
                int tmp = a[j];
                a[j]     = a[j + 1];
                a[j + 1] = tmp;
            }
        }
    }
    int sorted = 1;
    for (int k = 0; k < n - 1; k++) {
        if (a[k] > a[k + 1]) sorted = 0;
    }
    return sorted;
}
