/* Adapt the vendor's popen-based helpers to the native, allowlisted launcher.
 * No shell is invoked. The vendor binaries and their IPC remain intact. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

struct command {
    FILE *stream;
    pid_t pid;
    struct command *next;
};

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static struct command *commands;

static int wait_command(pid_t pid)
{
    int status;
    while (waitpid(pid, &status, 0) < 0) {
        if (errno != EINTR) return -1;
    }
    return status;
}

FILE *popen(const char *command, const char *type)
{
    if (!command || !type || (strcmp(type, "r") != 0 && strcmp(type, "re") != 0)) {
        errno = EINVAL;
        return NULL;
    }
    struct command *entry = calloc(1, sizeof(*entry));
    if (!entry) return NULL;
    int pipes[2];
    if (pipe2(pipes, O_CLOEXEC) < 0) {
        free(entry);
        return NULL;
    }
    FILE *stream = fdopen(pipes[0], "r");
    if (!stream) {
        int saved = errno;
        close(pipes[0]);
        close(pipes[1]);
        free(entry);
        errno = saved;
        return NULL;
    }
    posix_spawn_file_actions_t files;
    int code = posix_spawn_file_actions_init(&files);
    if (code == 0) {
        if (pipes[0] != STDOUT_FILENO)
            code = posix_spawn_file_actions_addclose(&files, pipes[0]);
        if (code == 0)
            code = posix_spawn_file_actions_adddup2(&files, pipes[1], STDOUT_FILENO);
        if (code == 0 && pipes[1] != STDOUT_FILENO)
            code = posix_spawn_file_actions_addclose(&files, pipes[1]);
        char *argv[] = {"/usr/local/bin/waf-runtime", "vendor-command", (char *)command, NULL};
        if (code == 0) code = posix_spawn(&entry->pid, argv[0], &files, NULL, argv, environ);
        posix_spawn_file_actions_destroy(&files);
    }
    close(pipes[1]);
    if (code != 0) {
        fclose(stream);
        free(entry);
        errno = code;
        return NULL;
    }
    entry->stream = stream;
    pthread_mutex_lock(&lock);
    entry->next = commands;
    commands = entry;
    pthread_mutex_unlock(&lock);
    return stream;
}

int pclose(FILE *stream)
{
    pthread_mutex_lock(&lock);
    struct command **slot = &commands;
    while (*slot && (*slot)->stream != stream) slot = &(*slot)->next;
    struct command *entry = *slot;
    if (entry) *slot = entry->next;
    pthread_mutex_unlock(&lock);
    if (!entry) {
        int (*native_close)(FILE *) = dlsym(RTLD_NEXT, "pclose");
        if (native_close) return native_close(stream);
        errno = EINVAL;
        return -1;
    }
    fclose(stream);
    int result = wait_command(entry->pid);
    free(entry);
    return result;
}
