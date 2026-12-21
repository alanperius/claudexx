#include <ctype.h>
#include <errno.h>
#include <libproc.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/proc.h>
#include <sys/proc_info.h>
#include <sys/sysctl.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

struct child {
    pid_t pid;
    bool reaped;
};

// Mirror the ABI used by upstream Codex for its macOS process identifier.
struct unique_info {
    uint8_t executable_uuid[16];
    uint64_t unique_id;
    uint64_t parent_unique_id;
    uint64_t reserved[3];
};

_Static_assert(sizeof(struct unique_info) == 56 && offsetof(struct unique_info, unique_id) == 16,
               "unexpected macOS unique-info layout");

struct identity {
    char boot_uuid[37];
    uint64_t unique_id;
    uint64_t seconds;
    uint64_t microseconds;
};

static bool valid_uuid(const char *text, size_t size) {
    if (size != 37 || text[36] != '\0') return false;
    for (size_t i = 0; i < 36; ++i) {
        if (i == 8 || i == 13 || i == 18 || i == 23) {
            if (text[i] != '-') return false;
        } else if (!isxdigit((unsigned char)text[i])) {
            return false;
        }
    }
    return true;
}

static bool matches_identity(const struct identity *first, const struct identity *second) {
    return memcmp(first->boot_uuid, second->boot_uuid, sizeof(first->boot_uuid)) == 0 &&
           first->unique_id == second->unique_id && first->seconds == second->seconds &&
           first->microseconds == second->microseconds;
}

static const char *error_class(int error) {
    switch (error) {
        case EPERM: return "eperm";
        case ESRCH: return "esrch";
        case EACCES: return "eacces";
        case EINVAL: return "einval";
        case 0: return "zero-without-errno";
        default: return "other";
    }
}

static const char *read_boot_uuid(struct identity *identity) {
    size_t size = sizeof(identity->boot_uuid);
    errno = 0;
    if (sysctlbyname("kern.bootsessionuuid", identity->boot_uuid, &size, NULL, 0) != 0) {
        return error_class(errno);
    }
    if (!valid_uuid(identity->boot_uuid, size)) return "unexpected-result";
    return NULL;
}

static const char *read_unique_id(const struct child *child, uint64_t *unique_id) {
    struct unique_info info = {0};
    errno = 0;
    int bytes = proc_pidinfo(child->pid, 17, 1, &info, (int)sizeof(info));
    int error = bytes == 0 ? errno : 0;
    if (bytes == 0) return error_class(error);
    if (bytes != (int)sizeof(info)) return "unexpected-size";
    if (info.unique_id == 0) return "unexpected-result";
    *unique_id = info.unique_id;
    return NULL;
}

static const char *classify(const struct proc_bsdinfo *info, int count, int error,
                            pid_t child, pid_t parent, uid_t owner, time_t earliest, time_t latest) {
    if (count == 0) return error_class(error);
    if (count != (int)sizeof(*info)) return "unexpected-size";
    if (info->pbi_pid != (uint32_t)child || info->pbi_ppid != (uint32_t)parent ||
            info->pbi_uid != owner || info->pbi_ruid != owner) return "unexpected-identity";
    if (info->pbi_status == SZOMB) return "zombie";
    if (earliest <= 0 || latest < earliest || info->pbi_start_tvsec < (uint64_t)earliest ||
            info->pbi_start_tvsec > (uint64_t)latest || info->pbi_start_tvusec >= 1000000) {
        return "unexpected-timestamp";
    }
    return "verified";
}

static int child_status(struct child *child, int options) {
    if (child->reaped) return 1;
    int status;
    pid_t waited;
    do {
        waited = waitpid(child->pid, &status, options);
    } while (waited < 0 && errno == EINTR);
    if (waited == 0) return 0;
    if (waited != child->pid) return -1;
    child->reaped = true;
    return 1;
}

static bool terminate(struct child *child) {
    int state = child_status(child, WNOHANG);
    if (state < 0) return false;
    if (state == 1) return true;
    if (kill(child->pid, SIGKILL) < 0 && errno != ESRCH) return false;
    return child_status(child, 0) == 1;
}

static const char *read_bsdinfo(const struct child *child, struct proc_bsdinfo *info, time_t earliest) {
    errno = 0;
    int bytes = proc_pidinfo(child->pid, PROC_PIDTBSDINFO, 1, info, (int)sizeof(*info));
    int failure = bytes == 0 ? errno : 0;
    struct timeval after;
    if (gettimeofday(&after, NULL) < 0) return "clock-error";
    const char *result = classify(info, bytes, failure, child->pid, getpid(), getuid(), earliest, after.tv_sec);
    return strcmp(result, "verified") == 0 ? NULL : result;
}

static const char *query(struct child *child, struct identity *identity, time_t earliest, const char **stage) {
    if (child_status(child, WNOHANG) != 0) {
        *stage = "child";
        return "inactive";
    }
    *stage = "boot";
    const char *result = read_boot_uuid(identity);
    if (result != NULL) return result;
    *stage = "unique";
    result = read_unique_id(child, &identity->unique_id);
    if (result != NULL) return result;
    *stage = "bsdinfo";
    struct proc_bsdinfo info = {0};
    result = read_bsdinfo(child, &info, earliest);
    if (result != NULL) return result;
    *stage = "unique-recheck";
    uint64_t verified = 0;
    result = read_unique_id(child, &verified);
    if (result != NULL) return result;
    if (verified != identity->unique_id) return "identity-changed";
    identity->seconds = info.pbi_start_tvsec;
    identity->microseconds = info.pbi_start_tvusec;
    return NULL;
}

static const char *observe(struct child *child, time_t earliest, const char **stage) {
    struct identity first = {0};
    const char *result = query(child, &first, earliest, stage);
    if (child_status(child, WNOHANG) != 0) {
        *stage = "child";
        return "inactive";
    }
    if (result != NULL) return result;
    struct identity second = {0};
    result = query(child, &second, earliest, stage);
    if (child_status(child, WNOHANG) != 0) {
        *stage = "child";
        return "inactive";
    }
    if (result != NULL) return result;
    *stage = "identity";
    return matches_identity(&first, &second) ? "verified" : "identity-changed";
}

int main(int argc, char **argv) {
    if (argc != 2 || (strcmp(argv[1], "active") != 0 && strcmp(argv[1], "ended") != 0) ||
            getuid() == 0 || getuid() != geteuid()) return 2;

    char program[] = "/bin/sleep";
    char duration[] = "15";
    char *args[] = {program, duration, NULL};
    struct timeval before;
    if (gettimeofday(&before, NULL) < 0) return 1;
    struct child child = {0};
    if (posix_spawn(&child.pid, program, NULL, NULL, args, environ) != 0) return 1;
    if (strcmp(argv[1], "ended") == 0) {
        if (!terminate(&child) || !child.reaped) return 1;
        puts("child=ended-before-query query=not-attempted stage=none cleanup=reaped");
    } else {
        const char *stage = NULL;
        const char *result = observe(&child, before.tv_sec, &stage);
        if (!terminate(&child) || !child.reaped) return 1;
        printf("child=own query=%s stage=%s cleanup=reaped\n", result, stage);
    }
    return 0;
}
