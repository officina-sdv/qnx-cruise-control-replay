// SPDX-License-Identifier: Apache-2.0
// Trivial program for the first QNX run: prints the system name and architecture.
#include <stdio.h>
#include <sys/utsname.h>

int main(void) {
    struct utsname u;
    if (uname(&u) != 0) {
        perror("uname");
        return 1;
    }
    printf("hello from %s %s on %s\n", u.sysname, u.release, u.machine);
    return 0;
}
