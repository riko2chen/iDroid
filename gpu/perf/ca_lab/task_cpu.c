// SPDX-License-Identifier: GPL-3.0-or-later
// Private run-as helper. Sample only our two identified guest processes.
// schedstat deltas are accounting updates, not an exact scheduler trace.
#include <dirent.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static int64_t now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

struct sample {
    int pid, tid, fd, wchan;
    uint64_t run, wait;
    int64_t last_active;
};
static struct sample threads[512];
static size_t count;

static void scan(int pid) {
    char path[128];
    snprintf(path, sizeof path, "/proc/%d/task", pid);
    DIR *dir = opendir(path);
    if (!dir) exit(2);
    for (struct dirent *e; (e = readdir(dir));) {
        int tid = atoi(e->d_name);
        if (!tid) continue;
        size_t i = 0;
        while (i < count && (threads[i].tid != tid || threads[i].pid != pid)) ++i;
        if (i < count) continue;
        if (count == sizeof threads/sizeof *threads) exit(3);
        snprintf(path, sizeof path, "%d/schedstat", tid);
        int fd = openat(dirfd(dir), path, O_RDONLY);
        if (fd < 0) continue;
        snprintf(path, sizeof path, "%d/wchan", tid);
        int w = openat(dirfd(dir), path, O_RDONLY);
        threads[count++] = (struct sample){pid, tid, fd, w, 0, 0, 0};
    }
    closedir(dir);
}

int main(int argc, char **argv) {
    if (argc != 3 || atoi(argv[1]) <= 1 || atoi(argv[2]) <= 1) return 2;
    int64_t start = now(), scan_at = 0;
    setvbuf(stdout, NULL, _IOFBF, 65536);
    while (now() - start < 30000000000LL) {
        if (now() >= scan_at) {
            scan(atoi(argv[1]));
            scan(atoi(argv[2]));
            if (!count) return 3;
            scan_at = now() + 250000000;
        }
        int64_t before = now();
        for (size_t i = count; i > 0; --i) {
            struct sample *s = &threads[i-1];
            char buf[128], reason[80] = "-";
            ssize_t n = pread(s->fd, buf, sizeof buf - 1, 0);
            if (n <= 0) {
                close(s->fd);
                if (s->wchan >= 0) close(s->wchan);
                *s = threads[--count];
                continue;
            }
            buf[n] = 0;
            char *end;
            uint64_t run = strtoull(buf, &end, 10);
            uint64_t wait = strtoull(end, NULL, 10);
            if (s->run != run || s->wait != wait) s->last_active = before;
            s->run = run;
            s->wait = wait;
            if (s->tid != s->pid && before - s->last_active > 350000000) continue;
            if (s->wchan >= 0 && (n = pread(s->wchan, reason, sizeof reason - 1, 0)) > 0) reason[n] = 0;
            printf("%" PRId64 " %d %d %" PRIu64 " %" PRIu64 " %s\n",
                   now(), s->pid, s->tid, run, wait, reason);
        }
        printf("scan %" PRId64 " %" PRId64 "\n", before, now());
        struct timespec delay = {0, 5000000};
        nanosleep(&delay, NULL);
    }
    return ferror(stdout) ? 4 : 0;
}
